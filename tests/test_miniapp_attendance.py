"""🗓️ بطاقة الدوام: حضور / غياب / طوارئ / طلب إجازة."""
import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import db.session as dbs
from db.models import Base, Report, TranslatorDirectory, User
from miniapp import attendance as card
from miniapp.auth import make_card_key
from miniapp.forms import FormError
from services import translator_attendance as ta

TOKEN, UID, OTHER, ADMIN = "123456:TEST-TOKEN", 501, 777, 1


class Bot:
    def __init__(self):
        self.msgs, self.files, self.captions = [], [], []

    async def send_message(self, chat_id, text, **kw):
        self.msgs.append((chat_id, text, kw.get("reply_markup")))

    async def send_photo(self, chat_id, fid, **kw):
        self.files.append(("photo", fid))
        self.captions.append(kw["caption"])

    async def send_document(self, chat_id, fid, **kw):
        self.files.append(("doc", fid))
        self.captions.append(kw["caption"])


@pytest.fixture
def env(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    SL = sessionmaker(bind=eng)
    monkeypatch.setattr(dbs, "SessionLocal", SL)
    monkeypatch.setattr("bot.shared_auth.SessionLocal", SL)
    monkeypatch.setattr("bot.shared_auth.is_admin", lambda uid: uid == ADMIN)
    monkeypatch.setattr("config.settings.ADMIN_IDS", [ADMIN])
    monkeypatch.setattr("config.settings.BOT_TOKEN", TOKEN)
    monkeypatch.setenv("MINIAPP_URL", "https://example.test")
    monkeypatch.setenv("MINIAPP_TESTERS", str(UID))
    monkeypatch.setenv("ATTENDANCE_OFF_DAYS", "none")
    with SL() as s:
        for u in (UID, OTHER):
            s.add(User(tg_user_id=u, full_name=f"U{u}", is_approved=True, is_active=True))
        s.add(TranslatorDirectory(translator_id=UID, name="ادريس"))
        s.commit()
    return SimpleNamespace(SL=SL, bot=Bot(), today=ta.today_ist())


def _mark(env, kind, on=True, **over):
    return asyncio.run(card.mark(env.bot, UID, {"kind": kind, "on": on, "day": env.today.isoformat(), **over}))["state"]


def _report(env, uid=UID):
    with env.SL() as s:
        s.add(Report(translator_name="ادريس", submitted_by_user_id=uid, created_at=datetime.utcnow(),
                     report_date=datetime.combine(env.today, datetime.min.time())))
        s.commit()


def _board(env, uid=UID):
    return next(b for b in ta.daily_board(env.today) if b["tg_user_id"] == uid)


def test_each_button_records_switches_and_undoes(env):
    st = card.state(UID)
    assert (st["name"], st["kind"], st["locked"]) == ("ادريس", None, False)
    for kind in ("present", "emergency", "absent", "present"):
        st = _mark(env, kind)
        assert (st["kind"], st["locked"]) == (kind, False)
        assert st["at"] and datetime.strptime(st["at"], "%H:%M")
        assert _board(env)["kind"] == kind
    # الوقت المعروض وقت آخر تغيير لا أول تسجيل
    with env.SL() as s:
        from db.models import TranslatorDayStatus
        s.query(TranslatorDayStatus).update({"created_at": datetime(2026, 1, 1)})
        s.commit()
    assert _mark(env, "present")["at"] == "05:30"
    _mark(env, "emergency")
    assert ta.recorded_mark(UID, env.today)[2] > datetime(2026, 1, 2)
    _mark(env, "present")
    st = _mark(env, "present", on=False)
    assert st["kind"] is None and st["at"] is None
    assert ta.recorded_kind(UID, env.today) is None


def test_admin_is_notified_of_every_status(env):
    texts = lambda: [m[1] for m in env.bot.msgs]            # noqa: E731
    for kind, word in (("present", "حضور"), ("emergency", "طوارئ"), ("absent", "غياب")):
        _mark(env, kind)
        _mark(env, kind)                                   # ضغطة مكرّرة ⇒ لا إشعار ثانٍ
        assert word in texts()[-1].split("(")[0] and "ادريس" in texts()[-1]
    assert len(texts()) == 3 and all(m[0] == ADMIN for m in env.bot.msgs)
    assert "كانت" not in texts()[0] and "كانت: 🚑 طوارئ" in texts()[2]      # التعديل يذكر الحالة السابقة
    _mark(env, "absent", on=False)
    assert "ألغى" in texts()[3] and "غياب" in texts()[3]
    _mark(env, "absent", on=False)                         # لا شيء ليُلغى
    assert len(texts()) == 4


def test_weekly_off_day_is_for_cover_only(env, monkeypatch):
    """الأحد: لا غياب، و«حضور» = تغطية، وتُحسب عملاً بعد رفع التقرير فقط."""
    from bot.handlers.admin.admin_attendance import _board as board
    assert card.state(UID)["off"] is False
    monkeypatch.setenv("ATTENDANCE_OFF_DAYS", "mon,tue,wed,thu,fri,sat,sun")
    assert card.state(UID)["off"] is True and card.state(UID)["kind"] is None
    with pytest.raises(FormError):
        _mark(env, "absent")
    assert not env.bot.msgs
    _mark(env, "present")
    assert env.bot.msgs[-1][1].startswith(f"*🟢 تغطية يوم {ta.day_name(env.today)}*")
    assert "تغطية بلا تقرير" in board(0)[0]
    total = ta.summarize(env.today, env.today, ["ادريس"])["ادريس"]
    assert (total["work"], total["cover"], total["absent"]) == (0, 0, 0)
    _mark(env, "emergency")
    assert "كانت: 🟢 تغطية" in env.bot.msgs[-1][1]
    _report(env)
    total = ta.summarize(env.today, env.today, ["ادريس"])["ادريس"]
    assert (total["work"], total["cover"], total["emergency"]) == (1, 1, 0)
    assert "✅ تغطية" in board(0)[0]


def test_failed_notice_does_not_lose_the_status(env):
    async def broken(*a, **k):
        raise RuntimeError("blocked")
    env.bot.send_message = broken
    assert _mark(env, "present")["kind"] == "present"


def test_admin_absence_stays_locked(env):
    _mark(env, "absent")
    assert ta.admin_set_absent(UID, "ادريس", env.today) == "ok"      # الإدارة أكّدته ⇒ لم يعد بيد المترجم
    assert card.state(UID)["locked"]
    for kind in card.KINDS:
        with pytest.raises(FormError):
            _mark(env, kind)
    assert _mark(env, "absent", on=False)["kind"] == "absent"
    assert ta.admin_clear_absent(UID, env.today) and card.state(UID)["kind"] is None


def test_reports_and_leave_win(env):
    _mark(env, "absent")
    _report(env)
    st = card.state(UID)
    assert (st["kind"], st["locked"], st["reports"], st["at"]) == (None, False, 1, None)
    for kind in ("absent", "emergency"):               # يناقضان التقرير
        with pytest.raises(FormError):
            _mark(env, kind)
    # «حضور» يُسجَّل ويصل للإدارة حتى مع التقارير، واليوم يبقى «عمل»
    n = len(env.bot.msgs)
    st = _mark(env, "present")
    assert (st["kind"], st["locked"], st["reports"]) == ("present", False, 1) and st["at"]
    assert len(env.bot.msgs) == n + 1 and "حضور" in env.bot.msgs[-1][1]
    assert _board(env)["kind"] == "work" and ta.day_status(UID, env.today) == "work"
    total = ta.summarize(env.today, env.today, ["ادريس"])["ادريس"]
    assert (total["work"], total["absent"]) == (1, 0)
    assert _mark(env, "present", on=False)["kind"] is None
    # غياب سجّلته الإدارة أو إجازة معتمدة مع تقرير ⇒ يوم عمل مقفل
    with env.SL() as s:
        s.query(Report).delete()
        s.commit()
    assert ta.admin_set_absent(UID, "ادريس", env.today) == "ok"
    _report(env)
    assert (card.state(UID)["kind"], card.state(UID)["locked"]) == ("work", True)
    with pytest.raises(FormError):
        _mark(env, "present")
    rid = ta.create_leave_request(OTHER, "U", env.today, 1, "مرض")
    ta.decide_request(rid, True, ADMIN, "A")
    assert card.state(OTHER)["kind"] == "leave" and card.state(OTHER)["locked"]


def test_present_does_not_replace_the_report(env):
    """القاعدة القائمة: يوم بلا تقرير ولا طوارئ ولا إجازة = غياب في التقييم، ويبقى التذكير."""
    from services.translator_reminders import _needs_report_today
    _mark(env, "present")
    assert ta.summarize(env.today, env.today, ["ادريس"])["ادريس"]["absent"] == 1
    assert _needs_report_today(SimpleNamespace(tg_user_id=UID, is_approved=True))
    _mark(env, "emergency")
    assert not _needs_report_today(SimpleNamespace(tg_user_id=UID, is_approved=True))


def test_admin_board_shows_new_states(env):
    from bot.handlers.admin.admin_attendance import _absence_screen, _board as board
    _mark(env, "present")
    assert "حاضرون بلا تقرير" in board(0)[0]
    _mark(env, "absent")
    assert "سجّله بنفسه" in board(0)[0]
    _absence_screen(0)


def test_bad_marks_are_refused(env):
    yesterday = (env.today - timedelta(days=1)).isoformat()
    for over in ({"kind": "leave"}, {"kind": "work"}, {"kind": None}, {"day": yesterday}, {"day": None}):
        with pytest.raises(FormError):
            _mark(env, **{"kind": "present", **over})
    assert ta.recorded_kind(UID, env.today) is None


def _leave(env, **over):
    p = {"start": env.today.isoformat(), "days": 2, "reason": "ظرف عائلي", "files": [], **over}
    return asyncio.run(card.request_leave(env.bot, UID, p))


def test_leave_request_reaches_admin_with_files(env):
    from miniapp.submit import remember_upload
    remember_upload(UID, {"type": "photo", "file_id": "P"})
    remember_upload(UID, {"type": "document", "file_id": "D", "file_name": "a.pdf"})
    r = _leave(env, files=[{"id": "P", "kind": "exam"}, {"id": "D", "kind": "permission"}])
    assert r["ok"] and r["notified"]
    assert env.bot.files == [("photo", "P"), ("doc", "D")]
    assert env.bot.msgs[-1][2].inline_keyboard[0][0].callback_data == f"attadm:ok:{r['id']}"
    assert "جدول الاختبارات" in env.bot.captions[0] and "ورقة الإذن" in env.bot.captions[1]
    assert "المرفقات: جدول الاختبارات، ورقة الإذن" in env.bot.msgs[-1][1]
    got = ta.get_request(r["id"])
    assert (got["name"], got["days"], got["status"], len(got["attachments"])) == ("ادريس", 2, "pending", 2)
    with pytest.raises(FormError):                         # طلب ثانٍ لنفس الأيام
        _leave(env)


def test_bad_leave_requests_are_refused(env):
    from miniapp.submit import remember_upload
    remember_upload(OTHER, {"type": "photo", "file_id": "X"})
    remember_upload(UID, {"type": "video", "file_id": "V"})
    remember_upload(UID, {"type": "photo", "file_id": "P"})
    for over in ({"start": ""}, {"start": "2020-01-01"}, {"start": (env.today + timedelta(days=400)).isoformat()},
                 {"days": 0}, {"days": 31}, {"days": "٣"}, {"days": None}, {"days": -1}, {"reason": "ab"},
                 {"files": [{"id": "X", "kind": "exam"}]}, {"files": [{"id": "V", "kind": "other"}]},
                 {"files": ["P"]}, {"files": [{"id": "P", "kind": "zzz"}]}, {"files": {"id": "P"}}):
        with pytest.raises(FormError):
            _leave(env, **over)
    assert not ta.my_requests(UID) and not env.bot.msgs


def test_http_login_page_and_errors(env):
    from aiohttp.test_utils import TestClient, TestServer
    from miniapp import server

    async def go():
        async with TestClient(TestServer(server.build_app(SimpleNamespace(bot=env.bot)))) as c:
            me = {"X-Telegram-Init-Data": "key:" + make_card_key(UID, TOKEN)}
            out = {"X-Telegram-Init-Data": "key:" + make_card_key(OTHER, TOKEN)}
            html = await (await c.get("/attendance")).text()
            assert "/*@shared*/" not in html and "--page:" in html
            assert (await c.get("/api/attendance")).status == 401
            assert (await c.get("/api/attendance", headers=out)).status == 403
            body = {"kind": "present", "day": env.today.isoformat()}
            assert (await c.post("/api/attendance/mark", json=body)).status == 401
            r = await c.post("/api/attendance/mark", json=body, headers=me)
            assert r.status == 200 and (await r.json())["state"]["kind"] == "present"
            assert (await (await c.get("/api/attendance", headers=me)).json())["kind"] == "present"
            for url, bad in (("mark", {"kind": "x"}), ("leave", {}), ("mark", [])):
                r = await c.post("/api/attendance/" + url, json=bad, headers=me)
                assert r.status == 400
    asyncio.run(go())


def test_keyboard_button_opens_card_for_testers_only(env, monkeypatch):
    from bot.keyboards import user_main_kb

    def button(uid):
        return next(b for row in user_main_kb(uid).keyboard for b in row if b.text == "🗓️ الدوام")
    assert button(UID).web_app.url.startswith("https://example.test/attendance?k=")
    assert button(OTHER).web_app is None
    monkeypatch.delenv("MINIAPP_URL")                      # البوت الحالي: لا تغيير
    assert button(UID).web_app is None


def test_no_screen_sends_the_old_keyboard():
    """لوحة بلا معرّف المترجم تعيد الأزرار النصّية القديمة فلا يفتح «الدوام» البطاقة."""
    from pathlib import Path
    bad = [str(p) for d in ("bot", "core", "shared", "services") for p in Path(d).rglob("*.py")
           if "reply_markup=user_main_kb()" in p.read_text(encoding="utf-8")]
    assert not bad


def test_refresh_and_old_button_bring_the_direct_button(env):
    from telegram.ext import ApplicationHandlerStop
    from bot.handlers.shared import shared_refresh  # noqa: F401  (يُستورد بلا أخطاء)
    from bot.handlers.user.user_help import user_refresh
    from miniapp.handlers import on_attendance
    sent = []

    async def reply_text(text, reply_markup=None, **k):
        sent.append(reply_markup)
    upd = SimpleNamespace(effective_user=SimpleNamespace(id=UID), message=SimpleNamespace(reply_text=reply_text))
    ctx = SimpleNamespace(user_data={}, bot=env.bot)

    def direct(kb):
        return any(getattr(b, "web_app", None) and "/attendance?k=" in b.web_app.url for r in kb.keyboard for b in r)
    asyncio.run(user_refresh(upd, ctx))
    assert direct(sent[-1])
    sent.clear()
    with pytest.raises(ApplicationHandlerStop):
        asyncio.run(on_attendance(upd, ctx))
    assert direct(sent[0]) and sent[1].inline_keyboard[0][0].web_app.url.endswith("/attendance")
