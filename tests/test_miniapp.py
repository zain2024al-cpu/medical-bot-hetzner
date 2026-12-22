"""📝 Mini App (بطاقة التقرير) — التحقق، النماذج، والحفظ عبر save_report_to_database نفسها."""
import asyncio
import json
import time
from datetime import date, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from telegram.ext import ApplicationHandlerStop

import db.session as dbs
from db.models import Base, Patient, Report, TranslatorDirectory, User
from miniapp import auth, forms
from miniapp.forms import FormError

TOKEN = "123456:TEST-TOKEN"
UID = 501


# ── التحقق من توقيع تيليجرام ──────────────────────────────────────────────────
def _init(uid=UID, when=None, token=TOKEN):
    return auth.sign_for_tests({"auth_date": str(int(when or time.time())),
                                "user": json.dumps({"id": uid, "first_name": "T"}),
                                "query_id": "AAA"}, token)


def test_init_data_signature():
    assert auth.validate_init_data(_init(), TOKEN)["id"] == UID
    with pytest.raises(auth.AuthError):
        auth.validate_init_data(_init(token="999:OTHER"), TOKEN)        # توقيع بتوكن آخر
    with pytest.raises(auth.AuthError):
        auth.validate_init_data(_init().replace("501", "777"), TOKEN)   # تلاعب بالمعرّف
    with pytest.raises(auth.AuthError):
        auth.validate_init_data(_init(when=time.time() - 3 * 86400), TOKEN)  # منتهي
    with pytest.raises(auth.AuthError):
        auth.validate_init_data("", TOKEN)


# ── النماذج ⇒ مفاتيح report_tmp كما تكتبها مسارات المحادثة ─────────────────────
def test_new_consult_mapping():
    out = forms.build_action_fields("new_consult", {
        "complaint": "ألم", "diagnosis": "التهاب", "decision": "دواء",
        "followup": {"date": "2026-12-30", "time": "10:30"}, "followup_reason": "متابعة"})
    assert out["current_flow"] == "new_consult" and out["medical_action"] == "استشارة جديدة"
    assert out["tests"] == "لا يوجد"
    assert out["followup_date"] == date(2026, 12, 30) and out["followup_time"] == "10:30"
    assert out["followup_reason"] == "متابعة"
    # موعد العودة وسببه إلزاميان (كمسار المحادثة)، والسبب ≥ 3 أحرف
    base = {"complaint": "a", "diagnosis": "b", "decision": "c"}
    with pytest.raises(FormError) as e:
        forms.build_action_fields("periodic_followup", dict(base, followup_reason="مراجعة"))
    assert "موعد العودة" in str(e.value)
    with pytest.raises(FormError) as e:
        forms.build_action_fields("periodic_followup", dict(base, followup={"date": "2027-01-01"}))
    assert "سبب العودة" in str(e.value)
    with pytest.raises(FormError):
        forms.build_action_fields("new_consult", dict(base, followup={"date": "2027-01-01"},
                                                      followup_reason="ab"))
    with pytest.raises(FormError) as e:
        forms.build_action_fields("new_consult", {"complaint": "a"})
    assert "التشخيص" in str(e.value)


def test_reschedule_and_booking_mapping():
    out = forms.build_action_fields("appointment_reschedule", {
        "cause": "doctor", "cause_details": "سافر", "followup": {"date": "2026-12-28", "time": ""},
        "followup_reason": "متابعة الحالة"})
    assert out["app_reschedule_return_reason"] == "متابعة الحالة"
    assert out["app_reschedule_reason"] == "الطبيب غير موجود — سافر"
    assert out["app_reschedule_return_date"] == date(2026, 12, 28) and out["followup_time"] == ""
    with pytest.raises(FormError):
        forms.build_action_fields("appointment_reschedule", {"cause": "hacked", "followup_reason": "abc",
                                                             "followup": {"date": "2026-12-28"}})
    with pytest.raises(FormError):          # الموعد الجديد إجباري
        forms.build_action_fields("appointment_reschedule", {"cause": "patient", "followup_reason": "abc"})
    out = forms.build_action_fields("appointment_booking", {
        "booking_reason": "فحوصات", "followup": {"date": "2027-01-02", "time": "09:00"}})
    assert out["medical_action"] == "حجز موعد" and out["current_flow"] == "appointment_reschedule"


def test_medical_report_gate():
    assert forms.build_gate_fields("appointment_reschedule", None) == ({}, False)
    with pytest.raises(FormError):
        forms.build_gate_fields("new_consult", None)
    with pytest.raises(FormError):
        forms.build_gate_fields("new_consult", {"choice": "no", "reason": " "})
    g, wait = forms.build_gate_fields("new_consult", {"choice": "pending", "count": "3"})
    assert g["_medical_report_pending"] and g["_pending_exam_count"] == 3 and not wait
    g, wait = forms.build_gate_fields("new_consult", {"choice": "yes"})
    assert wait and g["_medical_attachments"] == []


# ── من النموذج حتى قاعدة البيانات والمجموعة ──────────────────────────────────
@pytest.fixture
def env(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    SL = sessionmaker(bind=eng)
    monkeypatch.setattr(dbs, "SessionLocal", SL)
    import bot.shared_auth as sa
    import bot.handlers.user.user_reports_add_new_system.flows.shared as sh
    monkeypatch.setattr(sa, "SessionLocal", SL)
    monkeypatch.setattr(sh, "SessionLocal", SL)
    with SL() as s:
        s.add(Patient(id=1, full_name="محمد أحمد علي"))
        s.add(Patient(id=2, full_name="مسافر", archived_at=datetime.utcnow()))
        s.add(User(id=10, tg_user_id=UID, full_name="Edress", is_approved=True))
        s.add(TranslatorDirectory(translator_id=UID, name="ادريس"))
        s.commit()
    sent = []
    async def fake_broadcast(bot, data):
        sent.append(data)
        return {}
    monkeypatch.setattr("services.broadcast_service.broadcast_new_report", fake_broadcast)
    monkeypatch.setenv("MINIAPP_URL", "https://example.test")
    monkeypatch.setenv("MINIAPP_TESTERS", str(UID))
    return SimpleNamespace(SL=SL, sent=sent)


class FakeBot:
    def __init__(self):
        self.msgs = []

    async def send_message(self, chat_id, text, **kw):
        self.msgs.append((chat_id, text, kw))
        return SimpleNamespace(message_id=len(self.msgs))


def _payload(**over):
    p = {"patient": {"id": 1}, "hospital": "Apollo Chennai", "department": "جراحة العظام",
         "doctor": "Dr. Kumar", "action": "new_consult",
         "values": {"complaint": "ألم الركبة", "diagnosis": "خشونة", "decision": "علاج طبيعي",
                    "followup": {"date": "2027-01-05", "time": "11:00"},
                    "followup_reason": "مراجعة النتائج"},
         "gate": {"choice": "pending", "count": "2"}, "translator": ""}
    p.update(over)
    return p


def test_submit_saves_and_broadcasts_via_existing_save(env):
    from miniapp.submit import submit
    bot = FakeBot()
    app = SimpleNamespace(bot=bot, user_data={UID: {}})
    r = asyncio.run(submit(app, UID, _payload()))
    assert r["ok"] and r["report_id"]
    with env.SL() as s:
        rep = s.get(Report, r["report_id"])
        assert rep.patient_name == "محمد أحمد علي" and rep.patient_id == 1
        assert rep.hospital_name == "Apollo Chennai" and rep.doctor_name == "Dr. Kumar"
        assert rep.medical_action == "استشارة جديدة"
        assert "خشونة" in rep.doctor_decision and rep.complaint_text == "ألم الركبة"
        assert rep.translator_name == "ادريس" and rep.submitted_by_user_id == UID
        assert rep.followup_reason == "مراجعة النتائج"
    assert len(env.sent) == 1 and env.sent[0]["patient_name"] == "محمد أحمد علي"
    assert any("تم حفظ التقرير" in m[1] for m in bot.msgs if m[0] == UID)


def test_submit_rejects_hidden_or_unknown_patient(env):
    from miniapp.submit import submit
    app = SimpleNamespace(bot=FakeBot(), user_data={UID: {}})
    for pid in (2, 99, "x"):
        with pytest.raises(FormError):
            asyncio.run(submit(app, UID, _payload(patient={"id": pid})))
    with pytest.raises(FormError):
        asyncio.run(submit(app, UID, _payload(doctor="")))
    assert not env.sent


def test_attachments_collected_in_chat_then_published(env):
    from miniapp import handlers
    from miniapp.submit import DRAFT_KEY, submit
    bot = FakeBot()
    ud = {}
    app = SimpleNamespace(bot=bot, user_data={UID: ud})
    r = asyncio.run(submit(app, UID, _payload(gate={"choice": "yes"})))
    assert r["awaiting_files"] and DRAFT_KEY in ud and not env.sent
    assert "أرسل الآن صور" in bot.msgs[-1][1]

    replies = []
    async def reply_text(text, **kw):
        replies.append(text)
    msg = SimpleNamespace(photo=[SimpleNamespace(file_id="small"), SimpleNamespace(file_id="BIG")],
                          document=None, video=None, reply_text=reply_text)
    ctx = SimpleNamespace(user_data=ud, bot=bot)
    with pytest.raises(ApplicationHandlerStop):
        asyncio.run(handlers.on_media(SimpleNamespace(message=msg), ctx))
    assert ud[DRAFT_KEY]["tmp"]["_medical_attachments"] == [{"type": "photo", "file_id": "BIG"}]

    async def noop(*a, **k):
        pass
    q = SimpleNamespace(answer=noop, edit_message_text=noop)
    with pytest.raises(ApplicationHandlerStop):
        asyncio.run(handlers.on_done(SimpleNamespace(callback_query=q, effective_user=SimpleNamespace(id=UID)), ctx))
    assert DRAFT_KEY not in ud
    assert env.sent and env.sent[0]["medical_attachments"] == [{"type": "photo", "file_id": "BIG"}]


def test_media_without_draft_passes_through(env):
    from miniapp import handlers
    msg = SimpleNamespace(photo=[SimpleNamespace(file_id="a")], document=None, video=None)
    assert asyncio.run(handlers.on_media(SimpleNamespace(message=msg),
                                         SimpleNamespace(user_data={}))) is None


# ── الخادم: لا شيء بلا initData موقَّع لمختبِر معتمد ───────────────────────────
def test_server_auth_and_bootstrap(env, monkeypatch):
    from aiohttp.test_utils import TestClient, TestServer
    from miniapp import server
    monkeypatch.setattr(server, "_bot_token", lambda: TOKEN)
    monkeypatch.setattr("miniapp.data.hospitals", lambda uid: ["Apollo Chennai", "MIOT"])

    async def run():
        client = TestClient(TestServer(server.build_app(SimpleNamespace())))
        await client.start_server()
        try:
            r = await client.get("/api/bootstrap")
            assert r.status == 401
            r = await client.get("/api/bootstrap", headers={"X-Telegram-Init-Data": _init(uid=777)})
            assert r.status == 403                                  # ليس مترجماً معتمداً
            r = await client.get("/api/bootstrap", headers={"X-Telegram-Init-Data": _init()})
            assert r.status == 200
            body = await r.json()
            assert [p["name"] for p in body["patients"]] == ["محمد أحمد علي"]   # المسافر مخفي
            assert body["me"] == "ادريس" and body["hospitals"] == ["Apollo Chennai", "MIOT"]
            assert any(d["main"] and d["subs"] for d in body["departments"])
            assert {a["key"] for a in body["schema"]["actions"]} >= {"new_consult", "appointment_reschedule"}
            r = await client.get("/")
            assert r.status == 200 and "telegram-web-app.js" in await r.text()
        finally:
            await client.close()
    asyncio.run(run())


def test_keyboard_button_only_for_testers(monkeypatch):
    from bot.keyboards import user_main_kb
    texts = lambda kb: [getattr(b, "text", b) for row in kb.keyboard for b in row]
    monkeypatch.delenv("MINIAPP_URL", raising=False)
    assert "📝 تقرير جديد (بطاقة)" not in texts(user_main_kb(UID))       # الخادم الحالي: لا أثر
    monkeypatch.setenv("MINIAPP_URL", "https://example.test")
    monkeypatch.setenv("MINIAPP_TESTERS", str(UID))
    assert texts(user_main_kb(UID))[0] == "📝 تقرير جديد (بطاقة)"
    assert "📝 تقرير جديد (بطاقة)" not in texts(user_main_kb(999))


# ── رفع ملفات التقرير الطبي من النموذج مباشرة ────────────────────────────────
class UploadBot(FakeBot):
    def __init__(self):
        super().__init__()
        self.deleted = []

    async def send_photo(self, chat_id, photo, **kw):
        return SimpleNamespace(message_id=7, photo=[SimpleNamespace(file_id="s"), SimpleNamespace(file_id="PH1")])

    async def send_document(self, chat_id, document, **kw):
        return SimpleNamespace(message_id=8, document=SimpleNamespace(file_id="DOC1"))

    async def delete_message(self, chat_id, message_id):
        self.deleted.append(message_id)


def test_upload_then_submit_attaches_files(env, monkeypatch):
    from aiohttp import FormData
    from aiohttp.test_utils import TestClient, TestServer
    from miniapp import server, submit as sm
    monkeypatch.setattr(server, "_bot_token", lambda: TOKEN)
    sm._uploads.clear()
    bot = UploadBot()
    tg_app = SimpleNamespace(bot=bot, user_data={UID: {}})

    async def run():
        client = TestClient(TestServer(server.build_app(tg_app)))
        await client.start_server()
        h = {"X-Telegram-Init-Data": _init()}
        try:
            fd = FormData(); fd.add_field("file", b"\xff\xd8jpeg", filename="r.jpg", content_type="image/jpeg")
            r = await client.post("/api/upload", data=fd, headers=h)
            assert r.status == 200 and (await r.json())["file"] == {"type": "photo", "file_id": "PH1"}
            fd = FormData(); fd.add_field("file", b"%PDF-1", filename="lab.pdf", content_type="application/pdf")
            r = await client.post("/api/upload", data=fd, headers=h)
            assert (await r.json())["file"] == {"type": "document", "file_id": "DOC1", "file_name": "lab.pdf"}
            assert bot.deleted == [7, 8]                       # لا أثر في محادثة المترجم
            fd = FormData(); fd.add_field("file", b"x", filename="r.jpg", content_type="image/jpeg")
            assert (await client.post("/api/upload", data=fd)).status == 401
        finally:
            await client.close()
    asyncio.run(run())

    # file_id غريب لم يرفعه هذا المستخدم يُتجاهَل
    r = asyncio.run(sm.submit(tg_app, UID, _payload(gate={"choice": "yes", "files": ["PH1", "FORGED", "DOC1"]})))
    assert r["ok"] and not r.get("awaiting_files")
    assert env.sent[0]["medical_attachments"] == [{"type": "photo", "file_id": "PH1"},
                                                  {"type": "document", "file_id": "DOC1", "file_name": "lab.pdf"}]
    with env.SL() as s:
        assert s.get(Report, r["report_id"]).has_paper_report == 1


def test_forged_file_ids_only_falls_back_to_chat(env):
    from miniapp import submit as sm
    sm._uploads.clear()
    app = SimpleNamespace(bot=FakeBot(), user_data={UID: {}})
    r = asyncio.run(sm.submit(app, UID, _payload(gate={"choice": "yes", "files": ["FORGED"]})))
    assert r["awaiting_files"] and not env.sent


def test_top_lists_endpoints_after_saved_report(env, monkeypatch):
    """قوائم «الأكثر معك» تقرأ أعمدة Report الفعلية (كان department_name غير موجود ⇒ 500)."""
    from aiohttp.test_utils import TestClient, TestServer
    from miniapp import server
    from miniapp import data as md
    from miniapp.submit import submit
    monkeypatch.setattr(server, "_bot_token", lambda: TOKEN)

    async def _docs(h, d):
        return ["Dr. Kumar"]
    monkeypatch.setattr(md, "doctors", _docs)

    async def run():
        res = await submit(SimpleNamespace(bot=FakeBot(), user_data={UID: {}}), UID, _payload())
        assert res["ok"]
        client = TestClient(TestServer(server.build_app(SimpleNamespace())))
        await client.start_server()
        h = {"X-Telegram-Init-Data": _init()}
        try:
            for hosp in ("", "Apollo Chennai"):
                r = await client.get("/api/departments_top", params={"hospital": hosp}, headers=h)
                assert r.status == 200 and (await r.json())["top"] == ["جراحة العظام"]
            r = await client.get("/api/doctors", headers=h, params={
                "hospital": "Apollo Chennai", "department": "جراحة العظام"})
            assert r.status == 200 and (await r.json())["top"] == ["Dr. Kumar"]
        finally:
            await client.close()
        assert md.top_patients(UID, {1}) == [1]
    asyncio.run(run())


def test_miniapp_url_follows_file(monkeypatch, tmp_path):
    from miniapp.handlers import miniapp_url
    f = tmp_path / "url.txt"
    monkeypatch.setenv("MINIAPP_URL", "https://fixed.example")
    monkeypatch.setenv("MINIAPP_URL_FILE", str(f))
    assert miniapp_url() == "https://fixed.example"          # الملف غير موجود بعد
    f.write_text("https://a.example/\n", encoding="utf-8")
    assert miniapp_url() == "https://a.example"
    f.write_text("https://b.example", encoding="utf-8")
    assert miniapp_url() == "https://b.example"


def test_typed_doctor_is_suggested_next_time(env):
    """طبيب جديد كُتب في البطاقة يظهر لنفس المستشفى والقسم، وفي قائمة كل الأطباء."""
    from miniapp import data as md
    from miniapp.submit import submit

    async def run():
        res = await submit(SimpleNamespace(bot=FakeBot(), user_data={UID: {}}), UID,
                           _payload(doctor="Dr. Brand New"))
        assert res["ok"]
        assert "Dr. Brand New" in await md.doctors("Apollo Chennai", "جراحة العظام")
        assert "Dr. Brand New" not in await md.doctors("MIOT", "جراحة العظام")
    asyncio.run(run())
    assert "Dr. Brand New" in md.all_doctors()


def test_unique_names_skips_placeholders():
    from miniapp.data import _unique
    assert _unique(["Dr. A", " dr.  a ", None, "لم يتم التحديد", "Dr. B"]) == ["Dr. A", "Dr. B"]


def test_card_page_is_not_gitignored():
    """`static/` في .gitignore كانت تستثني صفحة البطاقة ⇒ لن تصل للخادم عند النشر."""
    import pathlib
    import shutil
    import subprocess
    root = pathlib.Path(__file__).resolve().parents[1]
    if not shutil.which("git") or not (root / ".git").exists():
        pytest.skip("no git checkout")
    r = subprocess.run(["git", "ls-files", "miniapp/static/index.html"],
                       cwd=root, capture_output=True, text=True)
    assert r.stdout.strip() == "miniapp/static/index.html"
