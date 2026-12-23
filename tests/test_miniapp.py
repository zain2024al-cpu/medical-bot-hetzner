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


def test_medical_report_without_files_is_rejected(env):
    from miniapp import submit as sm
    sm._uploads.clear()
    app = SimpleNamespace(bot=FakeBot(), user_data={UID: {}})
    for files in (None, [], ["FORGED"]):
        with pytest.raises(FormError):
            asyncio.run(sm.submit(app, UID, _payload(gate={"choice": "yes", "files": files})))
    assert not env.sent
    with env.SL() as s:
        assert s.query(Report).count() == 0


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
    assert user_main_kb(UID).is_persistent and not user_main_kb(999).is_persistent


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

    # file_id غريب أو منتهٍ ⇒ رفض، لا نشر بمرفقات ناقصة
    with pytest.raises(FormError):
        asyncio.run(sm.submit(tg_app, UID, _payload(gate={"choice": "yes", "files": ["PH1", "FORGED"]})))
    assert not env.sent
    r = asyncio.run(sm.submit(tg_app, UID, _payload(gate={"choice": "yes", "files": ["PH1", "DOC1"]})))
    assert r["ok"]
    assert env.sent[0]["medical_attachments"] == [{"type": "photo", "file_id": "PH1"},
                                                  {"type": "document", "file_id": "DOC1", "file_name": "lab.pdf"}]
    with env.SL() as s:
        assert s.get(Report, r["report_id"]).has_paper_report == 1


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
    """طبيب جديد كُتب في البطاقة يظهر لنفس المستشفى والقسم فقط."""
    from miniapp import data as md
    from miniapp.submit import submit

    async def run():
        res = await submit(SimpleNamespace(bot=FakeBot(), user_data={UID: {}}), UID,
                           _payload(doctor="Dr. Brand New"))
        assert res["ok"]
        assert "Dr. Brand New" in await md.doctors("Apollo Chennai", "جراحة العظام")
        assert "Dr. Brand New" not in await md.doctors("MIOT", "جراحة العظام")
    asyncio.run(run())


def test_doctors_only_from_chosen_hospital_and_department(env, monkeypatch):
    from aiohttp.test_utils import TestClient, TestServer
    from db.models import Department, Doctor, Hospital
    from miniapp import data as md, server
    import bot.handlers.user.user_reports_add_new_system.doctor_handlers as dh
    monkeypatch.setattr(dh, "SessionLocal", env.SL)
    monkeypatch.setattr("config.settings.BOT_TOKEN", TOKEN)
    with env.SL() as s:
        s.add_all([Hospital(id=1, name="Sakra World Hospital, Bangalore"), Hospital(id=2, name="Rela Hospital, Chennai"),
                   Department(id=1, name="Orthopaedics"), Department(id=2, name="Cardiology"),
                   Doctor(full_name="Dr. Ortho Sakra", hospital_id=1, department_id=1),
                   Doctor(full_name="Dr. Cardio Sakra", hospital_id=1, department_id=2),
                   Doctor(full_name="Dr. Ortho Rela", hospital_id=2, department_id=1),
                   Doctor(full_name="Dr. Nowhere")])
        s.commit()
    get = lambda h, d: asyncio.run(md.doctors(h, d))
    assert get("Sakra World Hospital, Bangalore", "جراحة العظام") == ["Dr. Ortho Sakra"]
    assert get("Rela Hospital, Chennai", "جراحة العظام") == ["Dr. Ortho Rela"]
    assert get("Rela Hospital, Chennai", "أمراض القلب | Cardiology") == []

    async def boot():                                  # لا قائمة عامة تصل البطاقة
        async with TestClient(TestServer(server.build_app(SimpleNamespace()))) as c:
            r = await c.get("/api/bootstrap", headers={"X-Telegram-Init-Data": _init()})
            assert r.status == 200 and "Dr. " not in await r.text()
    asyncio.run(boot())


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


# ── بقية أنواع الإجراء: كل نوع من البطاقة حتى قاعدة البيانات ورسالة المجموعة ────
_FU = {"followup": {"date": "2027-01-05", "time": "11:00"}, "followup_reason": "سبب-العودة"}
_PENDING = {"choice": "pending", "count": "1"}

# (النوع، القيم، اسم الإجراء المحفوظ، أعمدة متوقعة، نصوص يجب أن تظهر في رسالة المجموعة)
ALL_TYPES = [
    ("anesthesia_consult", {"decision": "قرار-س", "notes": "ملاحظة-س", "tests": "فحص-س",
                            "has_followup": "yes", **_FU},
     "استشارة التخدير", {"notes": "ملاحظة-س", "medications": "فحص-س"},
     ["قرار-س", "ملاحظة-س", "فحص-س", "سبب-العودة", "2027"]),
    ("anesthesia_consult", {"decision": "قرار-س", "notes": "ملاحظة-س", "has_followup": "no"},
     "استشارة التخدير", {"followup_date": None, "followup_reason": "لا يوجد", "medications": "لا يوجد"},
     ["قرار-س", "ملاحظة-س"]),
    ("final_consult", {"diagnosis": "تشخيص-نهائي", "decision": "قرار-س", "recommendations": "توصية-س"},
     "استشارة أخيرة", {"followup_date": None, "treatment_plan": "توصية-س"},
     ["تشخيص-نهائي", "قرار-س", "توصية-س"]),
    ("surgery_consult", {"diagnosis": "تشخيص-س", "decision": "قرار-س", "operation_name_en": "Appendectomy",
                         "success_rate": "95%", "benefit_rate": "تحسن-كامل", "tests": "أشعة-س", **_FU},
     "استشارة مع قرار عملية", {"operation_name_en": "Appendectomy", "success_rate": "95%"},
     ["تشخيص-س", "Appendectomy", "95%", "تحسن-كامل", "أشعة-س", "سبب-العودة"]),
    ("admission", {"admission_reason": "سبب-رقود", **_FU},
     "ترقيد", {"admission_reason": "سبب-رقود", "room_number": "لم يتم التحديد", "notes": "لا يوجد"},
     ["سبب-رقود", "سبب-العودة"]),
    ("operation", {"operation_details": "تفاصيل-عملية", "operation_name_en": "Bypass", **_FU},
     "عملية", {"operation_details": "تفاصيل-عملية", "operation_name_en": "Bypass"},
     ["تفاصيل-عملية", "Bypass", "سبب-العودة"]),
    ("inpatient_followup", {"complaint": "حالة-يومية", "decision": "قرار-يومي", "room_number": "غرفة205", **_FU},
     "متابعة في الرقود", {"room_number": "غرفة205", "complaint_text": "حالة-يومية"},
     ["حالة-يومية", "قرار-يومي", "غرفة205", "سبب-العودة"]),
    ("discharge", {"discharge_type": "admission", "admission_summary": "ملخص-رقود", **_FU},
     "خروج من المستشفى", {"discharge_type": "admission", "admission_summary": "ملخص-رقود",
                          "operation_details": None}, ["ملخص-رقود", "سبب-العودة"]),
    ("discharge", {"discharge_type": "operation", "operation_details": "تفاصيل-عملية",
                   "operation_name_en": "Bypass", **_FU},
     "خروج من المستشفى", {"discharge_type": "operation", "operation_name_en": "Bypass"},
     ["تفاصيل-عملية", "Bypass"]),
    ("emergency", {"complaint": "شكوى-س", "diagnosis": "تشخيص-س", "decision": "قرار-س",
                   "status": "تم الترقيد", "admission_notes": "خطة-رقود", "admission_type": "الرقود",
                   "room_number": "غرفة7", **_FU},
     "طوارئ", {"case_status": "تم الترقيد", "admission_type": "الرقود", "room_number": "غرفة7"},
     ["شكوى-س", "تشخيص-س", "تم الترقيد", "خطة-رقود", "غرفة7"]),
    ("emergency", {"complaint": "شكوى-س", "diagnosis": "تشخيص-س", "decision": "قرار-س",
                   "status": "تم إجراء عملية", "operation_details": "تفاصيل-عملية", **_FU},
     "طوارئ", {"case_status": "تم إجراء عملية", "operation_details": "تفاصيل-عملية", "admission_type": None},
     ["تم إجراء عملية", "تفاصيل-عملية"]),
    ("radiology", {"radiology_type": "رنين-س", "followup": {"date": "2027-01-05"}},
     "أشعة وفحوصات", {"radiology_type": "رنين-س", "radiology_delivery_date": datetime(2027, 1, 5)},
     ["رنين-س", "2027"]),
    ("endoscopy", {"complaint_text": "شكوى-س", "endoscopy_type": "colonoscopy", "endoscopy_result": "نتيجة-س",
                   "procedures": ["other", "biopsy"], "procedures_other": "إجراء-آخر", **_FU},
     "المناظير", {"endoscopy_type": "Colonoscopy", "endoscopy_result": "نتيجة-س", "complaint_text": "شكوى-س"},
     ["شكوى-س", "Colonoscopy", "نتيجة-س", "Biopsy", "إجراء-آخر", "سبب-العودة"]),
    ("rehab", {"rehab_type": "physical_therapy", "therapy_details": "جلسة-س", **_FU},
     "علاج طبيعي", {"therapy_details": "جلسة-س"}, ["جلسة-س", "سبب-العودة"]),
    ("rehab", {"rehab_type": "device", "device_details": "جهاز-س", **_FU},
     "أجهزة تعويضية", {"device_details": "جهاز-س"}, ["جهاز-س", "سبب-العودة"]),
    ("dialysis", {"session": "12", "followup": {"date": "2027-01-05"}},
     "جلسات غسيل الكلى", {"treatment_plan_summary": "🩸 **جلسات غسيل الكلى**\n\nرقم الجلسة الحالية: 12",
                          "has_paper_report": None}, ["12"]),
    ("oncology", {"types": ["immuno"], "immuno_total": "6", "immuno_current": "3",
                  "delivery": "admission", "delivery_days": "2", "complaint": "شكوى-س", **_FU},
     "العلاج المناعي", {"complaint_text": "شكوى-س", "notes": "لا يوجد"},
     ["3 من 6", "رقود (2 أيام", "شكوى-س", "سبب-العودة"]),
    ("oncology", {"types": ["radiation"], "radiation_therapy_type": "IMRT", "radiation_total": "30",
                  "radiation_current": "5", "radiation_therapy_recommendations": "توصية-س", **_FU},
     "جلسة إشعاعي", {"radiation_therapy_type": "IMRT", "radiation_therapy_session_number": "5",
                     "radiation_therapy_remaining": "25", "radiation_therapy_completed": False},
     ["IMRT", "25", "توصية-س", "سبب-العودة"]),
]


def _submit(env, action, values, gate=_PENDING):
    from miniapp.submit import submit
    app = SimpleNamespace(bot=FakeBot(), user_data={UID: {}})
    r = asyncio.run(submit(app, UID, _payload(action=action, values=values, gate=gate)))
    assert r["ok"], r
    return r["report_id"]


@pytest.fixture
def plan_env(env, monkeypatch):
    import services.treatment_plan_service as tps
    monkeypatch.setattr(tps, "SessionLocal", env.SL)
    return env


def test_every_action_has_a_save_case():
    covered = {c[0] for c in ALL_TYPES} | {"new_consult", "periodic_followup",
                                           "appointment_reschedule", "appointment_booking"}
    assert covered == set(forms.ACTIONS)


@pytest.mark.parametrize("action,values,saved_as,columns,shown", ALL_TYPES,
                         ids=[f"{c[0]}-{i}" for i, c in enumerate(ALL_TYPES)])
def test_action_type_saves_and_shows_in_group(plan_env, action, values, saved_as, columns, shown):
    from services.broadcast_service import format_report_message
    rid = _submit(plan_env, action, values)
    with plan_env.SL() as s:
        rep = s.get(Report, rid)
        assert rep.medical_action == saved_as
        for col, want in columns.items():
            assert getattr(rep, col) == want, col
        if "followup_reason" in values:
            assert rep.followup_date == datetime(2027, 1, 5) and rep.followup_time == "11:00"
            assert rep.followup_reason == "سبب-العودة"
        assert forms.action_key_of(rep.medical_action) == action
    text = format_report_message(plan_env.sent[0]).replace("\\", "")
    for word in shown:
        assert word in text, f"{word} غير ظاهر في:\n{text}"


def test_anesthesia_return_date_is_optional_but_must_be_answered(edit_env):
    base = {"decision": "a", "notes": "b"}
    with pytest.raises(FormError) as e:                    # بلا إجابة
        forms.build_action_fields("anesthesia_consult", base)
    assert "تاريخ عودة" in str(e.value)
    with pytest.raises(FormError) as e:                    # نعم بلا تاريخ
        forms.build_action_fields("anesthesia_consult", dict(base, has_followup="yes"))
    assert "موعد العودة" in str(e.value) and "سبب العودة" in str(e.value)
    out = forms.build_action_fields("anesthesia_consult", dict(base, has_followup="no", **_FU))
    assert out["followup_date"] is None and out["followup_reason"] == "لا يوجد"   # تاريخ عالق يُهمَل
    # تعديل المنشور: من نعم إلى لا يمحو التاريخ والسبب من التقرير والمجموعة
    from services.broadcast_service import format_report_message
    rid = _submit(edit_env, "anesthesia_consult", dict(base, has_followup="yes", **_FU))
    assert _edit(edit_env, rid, values={"has_followup": "no"})["ok"]
    row = _row(edit_env, rid)
    assert row["followup_date"] is None and not row["followup_time"] and row["followup_reason"] == "لا يوجد"
    assert "العودة" not in format_report_message(edit_env.sent[-1])


def test_hidden_field_values_are_ignored():
    base = {"complaint": "a", "diagnosis": "b", "decision": "c", **_FU}
    # بُدّلت الحالة إلى «خروج» بعد تعبئة حقول الترقيد ⇒ لا تُحفظ ولا يُطلب رقم الغرفة
    out = forms.build_action_fields("emergency", dict(
        base, status="تم الخروج من الطوارئ", admission_notes="x", admission_type="الرقود", room_number="1"))
    assert not {"admission_notes", "admission_type", "room_number"} & set(out)
    with pytest.raises(FormError) as e:
        forms.build_action_fields("emergency", dict(base, status="تم الترقيد", admission_notes="x",
                                                    admission_type="الرقود"))
    assert "رقم الغرفة" in str(e.value)
    with pytest.raises(FormError):
        forms.build_action_fields("endoscopy", {"complaint_text": "a", "endoscopy_type": "both",
                                                "endoscopy_result": "r", "procedures": ["hack"], **_FU})


def _plan(env, key):
    from services.treatment_plan_service import get_active_plan
    return get_active_plan(1, key)


def test_oncology_plan_lifecycle(plan_env):
    """خطة جديدة ← جلسة تالية ← تمديد مع سبب ← خطة جديدة بعد الاكتمال."""
    from db.models import TreatmentPlan, TreatmentPlanChangeLog
    common = {"types": ["chemo"], "delivery": "outpatient", "complaint": "شكوى", **_FU}
    rid = _submit(plan_env, "oncology", {**common, "chemo_total": "4", "chemo_current": "1",
                                         "chemo_per_cycle": "3", "chemo_session_number": "2"})
    p = _plan(plan_env, "chemo")
    assert (p["total_sessions"], p["current_session"], p["cycle_has_sessions"]) == (4, 1, 3)
    with plan_env.SL() as s:
        assert s.get(Report, rid).chemo_session_number == 2

    _submit(plan_env, "oncology", {**common, "chemo_total": "4", "chemo_current": "٢"})   # أرقام عربية
    p2 = _plan(plan_env, "chemo")
    assert p2["id"] == p["id"] and p2["current_session"] == 2 and p2["cycle_has_sessions"] == 3
    with plan_env.SL() as s:
        assert s.query(TreatmentPlanChangeLog).count() == 0          # تقدّم عادي ليس تعديلاً

    rid = _submit(plan_env, "oncology", {**common, "chemo_total": "6", "chemo_current": "6",
                                         "chemo_reason": "قرار الطبيب"})
    p3 = _plan(plan_env, "chemo")
    assert p3["id"] == p["id"] and (p3["total_sessions"], p3["current_session"]) == (6, 6)
    with plan_env.SL() as s:
        assert s.query(TreatmentPlanChangeLog).count() == 1
        assert "من 4 إلى 6 — قرار الطبيب" in s.get(Report, rid).treatment_plan_summary

    _submit(plan_env, "oncology", {**common, "chemo_new": ["yes"], "chemo_total": "2",
                                   "chemo_current": "1", "chemo_per_cycle": "1"})
    p4 = _plan(plan_env, "chemo")
    assert p4["id"] != p["id"] and (p4["total_sessions"], p4["cycle_has_sessions"]) == (2, 0)
    with plan_env.SL() as s:
        assert s.get(TreatmentPlan, p["id"]).status == "completed"


def test_oncology_several_types_in_one_report(plan_env):
    from services.broadcast_service import format_report_message
    rid = _submit(plan_env, "oncology", {
        "types": ["radiation", "chemo"], "chemo_total": "6", "chemo_current": "2", "chemo_per_cycle": "1",
        "radiation_total": "30", "radiation_current": "10",
        "delivery": "admission", "delivery_days": "3", "complaint": "شكوى", **_FU})
    with plan_env.SL() as s:
        rep = s.get(Report, rid)
        assert rep.medical_action == "العلاج الكيماوي + جلسة إشعاعي"
        assert rep.radiation_therapy_type is None
    text = format_report_message(plan_env.sent[0]).replace("\\", "")
    for word in ("2 من 6", "10 من 30", "رقود (3 أيام"):
        assert word in text, text
    assert _plan(plan_env, "chemo")["current_session"] == 2
    assert _plan(plan_env, "radiation")["current_session"] == 10


def test_radiation_last_session_needs_no_return_date(plan_env):
    v = {"types": ["radiation"], "radiation_therapy_type": "IMRT", "radiation_total": "30"}
    rid = _submit(plan_env, "oncology", {**v, "radiation_current": "30",
                                         "radiation_therapy_final_notes": "ممتاز"})
    with plan_env.SL() as s:
        rep = s.get(Report, rid)
        assert rep.radiation_therapy_completed and rep.followup_date is None
        assert rep.followup_reason == "اكتمال العلاج الإشعاعي. ملاحظات: ممتاز"
    with pytest.raises(FormError):                         # قبل الاكتمال الموعد إلزامي
        forms.build_action_fields("oncology", {**v, "radiation_current": "29"})


def test_oncology_rejects_impossible_numbers():
    v = {"types": ["immuno"], "immuno_total": "4", "delivery": "outpatient", "complaint": "x", **_FU}
    for cur in ("5", "0", "abc", "-1", "9" * 9):
        with pytest.raises(FormError):
            forms.build_action_fields("oncology", {**v, "immuno_current": cur})
    with pytest.raises(FormError):
        forms.build_action_fields("oncology", {**_FU, "types": []})


def test_plans_endpoint_and_top_actions(plan_env, monkeypatch):
    from aiohttp.test_utils import TestClient, TestServer
    from miniapp import data as md, server
    monkeypatch.setattr(server, "_bot_token", lambda: TOKEN)
    _submit(plan_env, "oncology", {"types": ["targeted"], "targeted_total": "8", "targeted_current": "3",
                                   "delivery": "outpatient", "complaint": "x", **_FU})
    assert md.top_actions(UID) == ["oncology"]

    async def run():
        client = TestClient(TestServer(server.build_app(SimpleNamespace())))
        await client.start_server()
        h = {"X-Telegram-Init-Data": _init()}
        try:
            assert (await client.get("/api/plans?patient=1")).status == 401
            r = await client.get("/api/plans?patient=1", headers=h)
            assert (await r.json())["plans"] == {"targeted": {"total": 8, "last": 3, "per_cycle": None}}
            for bad in ("2", "abc", ""):                   # مسافر مخفي أو معرّف غير صالح
                r = await client.get("/api/plans", params={"patient": bad}, headers=h)
                assert (await r.json())["plans"] == {}
        finally:
            await client.close()
    asyncio.run(run())


def test_action_groups_are_contiguous():
    groups = [a["group"] for a in forms.public_schema()["actions"]]
    assert [g for i, g in enumerate(groups) if i == 0 or groups[i - 1] != g] == forms.GROUPS


# ── تعديل تقرير منشور من البطاقة نفسها ───────────────────────────────────────
class EditBot(FakeBot):
    def __init__(self):
        super().__init__()
        self.deleted = []

    async def delete_message(self, chat_id, message_id):
        self.deleted.append(message_id)


@pytest.fixture
def edit_env(plan_env, monkeypatch):
    import bot.handlers.user.user_reports_edit as ure
    monkeypatch.setattr(ure, "SessionLocal", plan_env.SL)
    monkeypatch.setattr("services.report_groups.resolve_report_card_group_id", lambda rid: -100)
    monkeypatch.setattr("bot.shared_auth.is_admin", lambda uid: False)
    return plan_env


def _row(env, rid):
    with env.SL() as s:
        r = s.get(Report, rid)
        return {c: getattr(r, c) for c in Report.__table__.columns.keys() if c != "updated_at"}


def _edit(env, rid, bot=None, **changes):
    """يفتح التقرير كما تفتحه البطاقة، يغيّر ما طُلب، ويحفظ."""
    from miniapp.edit import load
    from miniapp.submit import submit
    card = load(UID, rid)
    values = {**card["values"], **changes.pop("values", {})}
    p = {**card, "values": values, "edit_id": str(rid), "gate": None, **changes}
    return asyncio.run(submit(SimpleNamespace(bot=bot or EditBot(), user_data={}), UID, p))


_FIRST = [
    ("new_consult", {"complaint": "شكوى", "diagnosis": "تشخيص", "decision": "فقرة أولى\n\nفقرة ثانية",
                     "tests": "تحليل", **_FU}),
    ("periodic_followup", {"complaint": "شكوى", "diagnosis": "تشخيص", "decision": "قرار", **_FU}),
    ("appointment_reschedule", {"cause": "doctor", "cause_details": "سافر", **_FU}),
    ("appointment_booking", {"booking_reason": "فحوصات", "followup": {"date": "2027-01-05", "time": "10:15"}}),
    ("oncology", {"types": ["radiation", "chemo"], "chemo_total": "6", "chemo_current": "2",
                  "chemo_per_cycle": "3", "chemo_session_number": "2", "radiation_total": "30",
                  "radiation_current": "10", "delivery": "admission", "delivery_days": "3",
                  "complaint": "شكوى", **_FU}),
    ("oncology", {"types": ["radiation"], "radiation_therapy_type": "IMRT", "radiation_total": "30",
                  "radiation_current": "30", "radiation_therapy_final_notes": "ممتاز"}),
]


@pytest.mark.parametrize("action,values", _FIRST + [c[:2] for c in ALL_TYPES])
def test_open_and_save_unchanged_report_changes_nothing(edit_env, action, values):
    from miniapp.edit import load
    from services.broadcast_service import format_report_message
    rid = _submit(edit_env, action, values)
    before = _row(edit_env, rid)
    card = load(UID, rid)
    assert card["action"] == action and card["lenient"] == []
    for k, v in values.items():
        want = {"time": "", **v} if isinstance(v, dict) else sorted(v) if isinstance(v, list) else v
        got = card["values"][k]
        assert (sorted(got) if isinstance(got, list) else got) == want, k
    r = _edit(edit_env, rid)
    assert r["ok"] and r["edited"] and r["republished"], r
    assert _row(edit_env, rid) == before
    with edit_env.SL() as s:
        assert s.query(Report).count() == 1                      # عُدّل نفسه ولم يُنشأ آخر
    text = format_report_message(edit_env.sent[-1]).replace("\\", "")
    for v in values.values():
        if isinstance(v, str) and not v.isascii() and "decision" not in v and v not in ("doctor",):
            assert v.split("\n")[-1] in text, f"{v!r} غير ظاهر بعد إعادة النشر:\n{text}"


def test_edit_changes_fields_type_and_replaces_group_message(edit_env):
    rid = _submit(edit_env, "emergency", {"complaint": "شكوى", "diagnosis": "تشخيص", "decision": "قرار",
                                          "status": "تم الترقيد", "admission_notes": "خطة",
                                          "admission_type": "العناية المركزة", **_FU})
    with edit_env.SL() as s:
        s.get(Report, rid).group_message_id = 77
        s.commit()
    before, bot = _row(edit_env, rid), EditBot()
    r = _edit(edit_env, rid, bot, doctor="Dr. Other", action="operation",
              values={"operation_details": "تفاصيل", "operation_name_en": "Bypass"})
    after = _row(edit_env, rid)
    assert r["ok"] and r["republished"]
    assert edit_env.sent[-1]["replace_message"] == {"chat_id": -100, "message_id": 77}
    assert after["medical_action"] == "عملية" and after["doctor_name"] == "Dr. Other"
    assert not after["admission_notes"] and not after["case_status"]     # بقايا النوع السابق أزيلت
    for c in ("report_date", "created_at", "submitted_by_user_id", "translator_id", "has_paper_report"):
        assert after[c] == before[c], c
    assert edit_env.sent[-1]["is_edit"] and edit_env.sent[-1]["doctor_name"] == "Dr. Other"


def test_edit_is_limited_to_the_owner(edit_env, monkeypatch):
    from miniapp.edit import EditError, load
    from miniapp.submit import submit
    rid = _submit(edit_env, "periodic_followup", _FIRST[1][1])
    with edit_env.SL() as s:
        s.get(Report, rid).submitted_by_user_id = 999
        s.commit()
    with pytest.raises(EditError):
        load(UID, rid)
    with pytest.raises(FormError):
        asyncio.run(submit(SimpleNamespace(bot=EditBot(), user_data={}), UID, _payload(edit_id=str(rid))))
    with pytest.raises(EditError):
        load(UID, 12345)


def test_edit_keeps_travelled_patient_and_tolerates_old_empty_fields(edit_env):
    rid = _submit(edit_env, "periodic_followup", _FIRST[1][1])
    with edit_env.SL() as s:
        r = s.get(Report, rid)
        r.followup_date = r.followup_reason = None               # تقرير قديم بلا موعد
        s.get(Patient, 1).archived_at = datetime.utcnow()        # والمريض سافر
        s.commit()
    from miniapp.edit import load
    assert set(load(UID, rid)["lenient"]) == {"followup", "followup_reason"}
    assert _edit(edit_env, rid, values={"complaint": "معدّلة"})["ok"]
    assert _row(edit_env, rid)["complaint_text"] == "معدّلة"
    with pytest.raises(FormError):
        _edit(edit_env, rid, values={"decision": ""})            # ما كان معبّأً يبقى إلزامياً


def test_edit_corrects_plan_only_for_latest_report(edit_env):
    v = {"types": ["immuno"], "immuno_total": "6", "delivery": "outpatient", "complaint": "شكوى", **_FU}
    first = _submit(edit_env, "oncology", {**v, "immuno_current": "1"})
    last = _submit(edit_env, "oncology", {**v, "immuno_current": "3"})
    assert _edit(edit_env, last, values={"immuno_current": "2"})["ok"]     # تصحيح آخر تقرير
    assert _plan(edit_env, "immuno")["current_session"] == 2
    assert "2 من 6" in _row(edit_env, last)["treatment_plan_summary"]
    assert _edit(edit_env, first, values={"immuno_total": "9"})["ok"]      # تقرير قديم لا يمس الخطة
    assert (_plan(edit_env, "immuno")["current_session"], _plan(edit_env, "immuno")["total_sessions"]) == (2, 6)
    assert "1 من 9" in _row(edit_env, first)["treatment_plan_summary"]


def test_reports_list_opens_card_for_testers_only(edit_env, monkeypatch):
    import bot.handlers.user.user_reports_edit as ure
    rid = _submit(edit_env, "periodic_followup", _FIRST[1][1])
    other = _submit(edit_env, "periodic_followup", _FIRST[1][1])
    with edit_env.SL() as s:
        s.get(Report, other).medical_action = "معاملة الزراعة"
        s.commit()

    def buttons():
        with edit_env.SL() as s:
            _, kb = ure._build_reports_screen(s, UID, SimpleNamespace(user_data={}))
        return {b.text.split("#")[1].split(" ")[0]: b for row in kb.inline_keyboard for b in row if "#" in b.text}
    b = buttons()
    assert b[str(rid)].web_app.url == f"https://example.test/?edit={rid}"
    assert b[str(other)].callback_data == f"edit_report:{other}"            # نوع لا تدعمه البطاقة
    monkeypatch.delenv("MINIAPP_URL")
    assert buttons()[str(rid)].callback_data == f"edit_report:{rid}"        # الخادم الحالي بلا أي تغيير


# ── تاريخ التقرير ووقته ──────────────────────────────────────────────────────
def test_report_date_can_be_chosen_and_defaults_to_now(edit_env):
    from miniapp.submit import build_report_tmp
    tmp = build_report_tmp(_payload(report_date="2026-01-05T09:40"), UID)
    assert tmp["report_date"] == datetime(2026, 1, 5, 9, 40)
    assert "report_date" not in build_report_tmp(_payload(), UID)
    for bad in ("2999-01-01T10:00", "أمس", "2026-01-05"):
        with pytest.raises(FormError):
            build_report_tmp(_payload(report_date=bad), UID)


def test_edit_can_correct_report_date(edit_env):
    rid = _submit(edit_env, "periodic_followup", _FIRST[1][1])
    before = _row(edit_env, rid)["report_date"]
    assert _edit(edit_env, rid)["ok"] and _row(edit_env, rid)["report_date"] == before
    assert _edit(edit_env, rid, report_date="2026-01-05T09:40")["ok"]
    assert _row(edit_env, rid)["report_date"] == datetime(2026, 1, 5, 9, 40)
    assert edit_env.sent[-1]["report_date"] == "2026-01-05 09:40"


# ── التعديل يغيّر رسالة المجموعة نفسها ───────────────────────────────────────
class GroupBot(EditBot):
    """يحاكي المجموعة: يقبل تعديل الرسالة أو يرفضه بالسبب المعطى."""
    def __init__(self, *errors, send_fails=False):
        super().__init__()
        self.errors, self.edits, self.send_fails = list(errors), [], send_fails

    async def edit_message_text(self, **kw):
        if self.errors:
            raise RuntimeError(self.errors.pop(0))
        self.edits.append(kw)

    async def send_message(self, chat_id, text, **kw):
        if self.send_fails and str(chat_id) == "-100":
            raise RuntimeError("Not enough rights")
        return await super().send_message(chat_id, text, **kw)

    def group_posts(self):
        return [m for m in self.msgs if str(m[0]) == "-100"]


@pytest.fixture
def group_env(monkeypatch, request):
    import services.broadcast_service as bs
    real = bs.broadcast_new_report                       # قبل أن يستبدله env
    env = request.getfixturevalue("edit_env")
    monkeypatch.setattr(bs, "broadcast_new_report", real)
    monkeypatch.setattr(bs, "REPORTS_GROUP_ID", "-100")
    monkeypatch.setattr(bs, "ADMIN_IDS", [])
    monkeypatch.setattr(bs, "is_broadcast_enabled", lambda: True)
    env.rid = _submit(env, "periodic_followup", _FIRST[1][1])
    with env.SL() as s:
        s.get(Report, env.rid).group_message_id = 77
        s.commit()
    env.edit = lambda b, **v: _edit(env, env.rid, b, values=v or {"complaint": "معدّلة"})
    return env


def test_edit_updates_the_same_group_message(group_env):
    bot = GroupBot()
    r = group_env.edit(bot)
    assert r["republished"] and len(bot.edits) == 1
    e = bot.edits[0]
    assert e["message_id"] == 77 and "معدّلة" in e["text"] and "تقرير معدل" in e["text"]
    assert not bot.group_posts() and not bot.deleted
    assert _row(group_env, group_env.rid)["group_message_id"] == 77


def test_edit_without_change_or_with_broken_markdown_stays_in_place(group_env):
    for error, edits in (("Message is not modified", 0), ("Can't parse entities", 1)):
        bot = GroupBot(error)
        assert group_env.edit(bot)["republished"]
        assert len(bot.edits) == edits and not bot.group_posts() and not bot.deleted


@pytest.mark.parametrize("long", [False, True])
def test_edit_falls_back_to_a_new_message_then_deletes_the_old(group_env, long):
    bot = GroupBot() if long else GroupBot("Message to edit not found")
    r = group_env.edit(bot, **dict.fromkeys(("complaint", "diagnosis", "decision"), "نص " * 600 if long else "معدّلة"))
    assert r["republished"] and bot.group_posts() and bot.deleted == [77] and not bot.edits
    assert _row(group_env, group_env.rid)["group_message_id"] not in (None, 77)


def test_failed_group_update_keeps_old_message_and_says_so(group_env):
    bot = GroupBot("Message can't be edited", send_fails=True)
    r = group_env.edit(bot)
    assert r["ok"] and not r["republished"] and "تعذّر" in r["message"]
    assert not bot.deleted
    row = _row(group_env, group_env.rid)
    assert row["group_message_id"] == 77 and row["complaint_text"] == "معدّلة"


def test_card_key_is_signed_personal_and_expires():
    from miniapp.auth import KEY_DAYS, AuthError, make_card_key, read_card_key
    key = make_card_key(UID, TOKEN, now=1000)
    assert read_card_key(key, TOKEN, now=2000) == UID
    uid, exp, sig = key.split(".")
    for bad, now in ((key, 1001 + KEY_DAYS * 86400), (f"999.{exp}.{sig}", 2000),
                     (f"{uid}.{int(exp) + 9}.{sig}", 2000), ("", 2000), ("a.b", 2000), ("١.٢.ي", 2000)):
        with pytest.raises(AuthError):
            read_card_key(bad, TOKEN, now=now)
    with pytest.raises(AuthError):
        read_card_key(key, "other:token", now=2000)


def test_keyboard_button_opens_the_card_and_its_key_logs_in(env, monkeypatch, caplog):
    from aiohttp.test_utils import TestClient, TestServer
    from bot.keyboards import user_main_kb
    from miniapp import server
    monkeypatch.setattr("config.settings.BOT_TOKEN", TOKEN)
    monkeypatch.setattr(server, "_bot_token", lambda: TOKEN)
    url = user_main_kb(UID).keyboard[0][0].web_app.url
    assert url.startswith("https://example.test/?k=")
    key = url.split("?k=")[1]

    async def status(k):
        srv = TestServer(server.build_app(SimpleNamespace(bot=None, user_data={})))
        await srv.start_server(access_log_class=server._AccessLog)
        async with TestClient(srv) as client:
            await client.get("/?k=" + k)
            r = await client.get("/api/plans?patient=1", headers={"X-Telegram-Init-Data": "key:" + k})
            return r.status
    with caplog.at_level("INFO"):
        assert asyncio.run(status(key)) == 200
    assert "GET / 200" in caplog.text and key not in caplog.text                                  # المفتاح لا يُكتب في السجل
    assert asyncio.run(status(key[:-1] + ("0" if key[-1] != "0" else "1"))) == 401
    with env.SL() as s:                                            # إيقاف المستخدم يُبطل الزر فوراً
        s.query(User).filter_by(tg_user_id=UID).one().is_approved = False
        s.commit()
    assert asyncio.run(status(key)) == 403


# ── 👁 المعاينة: النص نفسه الذي سيُنشر، بلا أي أثر ───────────────────────────────
def _everything(env):
    """كل صفوف كل الجداول — المعاينة لا تغيّر منها شيئاً."""
    with env.SL() as s:
        return {t.name: [tuple(r) for r in s.execute(t.select())] for t in Base.metadata.sorted_tables}


def _preview(payload):
    from miniapp.submit import preview
    r = asyncio.run(preview(UID, payload))
    assert r["ok"], r
    return r["text"]


def _published(env):
    from miniapp.submit import _as_shown
    from services.broadcast_service import format_report_message
    return _as_shown(format_report_message(env.sent[-1]))


@pytest.mark.parametrize("action,values", _FIRST + [c[:2] for c in ALL_TYPES])
def test_preview_equals_published_and_leaves_no_trace(edit_env, action, values):
    from miniapp.edit import load
    env, when = edit_env, "2026-12-01T09:30"
    p = _payload(action=action, values=values, gate=_PENDING, report_date=when, doctor="Dr. New_Typed")
    before = _everything(env)
    text = _preview(p)
    assert _everything(env) == before and not env.sent
    from miniapp.submit import submit
    bot = FakeBot()
    r = asyncio.run(submit(SimpleNamespace(bot=bot, user_data={}), UID, p))
    assert r["ok"] and text == _published(env)
    assert "تقرير جديد" in text and "Dr. New_Typed" in text and "*" not in text
    # تعديل المنشور: المعاينة = الرسالة المحدَّثة، والتقرير لم يتغيّر قبل الحفظ
    card = load(UID, r["report_id"])
    e = {**card, "doctor": "Dr. Second", "edit_id": str(r["report_id"]), "gate": None}
    before, sent = _everything(env), len(env.sent)
    text = _preview(e)
    assert _everything(env) == before and len(env.sent) == sent
    assert asyncio.run(submit(SimpleNamespace(bot=EditBot(), user_data={}), UID, e))["republished"]
    assert text == _published(env) and "تقرير معدل" in text and "Dr. Second" in text


def test_preview_endpoint_checks_login_and_fields_and_keeps_uploads(edit_env, monkeypatch):
    from aiohttp.test_utils import TestClient, TestServer
    from miniapp import server
    from miniapp.submit import remember_upload, submit
    monkeypatch.setattr("config.settings.BOT_TOKEN", TOKEN)
    remember_upload(UID, {"type": "photo", "file_id": "pv1"})
    p = _payload(gate={"choice": "yes", "files": ["pv1"]}, nonce="pv-nonce", report_date="2026-12-01T09:30")
    bot = FakeBot()

    async def go():
        app = SimpleNamespace(bot=bot, user_data={})
        async with TestClient(TestServer(server.build_app(app))) as c:
            assert (await c.post("/api/preview", json=p)).status in (401, 403)
            h = {"X-Telegram-Init-Data": _init()}
            bad = await c.post("/api/preview", json=dict(p, doctor=""), headers=h)
            assert bad.status == 400 and "الطبيب" in (await bad.json())["error"]
            for _ in range(2):                              # تُفتح أكثر من مرة قبل النشر
                r = await c.post("/api/preview", json=p, headers=h)
                assert r.status == 200 and "1 ملف" in (await r.json())["text"]
            assert not bot.msgs and not edit_env.sent
            r = await c.post("/api/submit", json=p, headers=h)
            assert r.status == 200 and (await r.json())["ok"]
    asyncio.run(go())
    assert [f["file_id"] for f in edit_env.sent[0]["medical_attachments"]] == ["pv1"]
