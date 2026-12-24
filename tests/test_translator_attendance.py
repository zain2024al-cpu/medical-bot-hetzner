"""🗓️ دوام المترجمين: عمل/طوارئ/إجازة/غياب + الاعتماد + التقييم + التنبيهات."""
import asyncio
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import db.session as dbs
from db.models import Base, Report, User
from services import translator_attendance as ta

ME, OTHER = 5001, 5002
MON = date(2026, 12, 7)             # الإثنين — الجمعة 11 عطلة


@pytest.fixture
def SL(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    SL = sessionmaker(bind=eng)
    monkeypatch.setattr(dbs, "SessionLocal", SL)
    monkeypatch.setenv("ATTENDANCE_OFF_DAYS", "fri")
    monkeypatch.setattr(ta, "today_ist", lambda: MON + timedelta(days=6))     # الأحد 13
    with SL() as s:
        s.add(User(tg_user_id=ME, full_name="Ali", is_approved=True, is_active=True))
        s.add(User(tg_user_id=OTHER, full_name="Sami", is_approved=True, is_active=True))
        s.commit()
    return SL


def _report(SL, day, name="علي أحمد", uid=ME):
    with SL() as s:
        s.add(Report(translator_name=name, submitted_by_user_id=uid,
                     report_date=datetime.combine(day, datetime.min.time()) + timedelta(hours=11),
                     created_at=datetime.combine(day, datetime.min.time()) + timedelta(hours=6)))
        s.commit()


def test_week_summary_all_kinds(SL):
    ta.set_linked_name(ME, "علي أحمد")
    _report(SL, MON)                                   # الإثنين عمل
    _report(SL, MON + timedelta(days=1))               # الثلاثاء عمل
    # الأربعاء غياب، الخميس إجازة معتمدة، الجمعة عطلة، السبت طوارئ (أمس)، الأحد طوارئ (اليوم)
    rid = ta.create_leave_request(ME, "علي أحمد", MON + timedelta(days=3), 1, "مرض")
    assert ta.decide_request(rid, True, 1, "Admin")["status"] == "approved"
    assert ta.set_emergency(ME, "علي أحمد", MON + timedelta(days=5)) == "ok"
    assert ta.set_emergency(ME, "علي أحمد", MON + timedelta(days=6)) == "ok"

    a = ta.summarize(MON, MON + timedelta(days=6), ["علي احمد"])["علي احمد"]
    assert a == {"work": 2, "cover": 0, "emergency": 2, "leave": 1, "absent": 1, "off": 1, "scheduled": 6}
    assert ta.day_status(ME, MON + timedelta(days=2)) == "absent"
    assert ta.day_status(ME, MON + timedelta(days=4)) == "off"


def test_emergency_rules(SL):
    ta.set_linked_name(ME, "X")
    today = ta.today_ist()
    assert ta.set_emergency(ME, "X", today - timedelta(days=2)) == "not_allowed"   # أقدم من أمس
    _report(SL, today, name="X")
    assert ta.set_emergency(ME, "X", today) == "has_reports"                      # أنزل تقريراً ⇒ عمل
    assert ta.set_emergency(ME, "X", today - timedelta(days=1)) == "ok"
    assert ta.clear_emergency(ME, today - timedelta(days=1))
    assert ta.day_status(ME, today - timedelta(days=1)) == "absent"


def test_report_on_leave_day_counts_as_work(SL):
    ta.set_linked_name(ME, "X")
    rid = ta.create_leave_request(ME, "X", MON, 2, "سفر")
    ta.decide_request(rid, True, 1, "A")
    _report(SL, MON, name="X")
    a = ta.summarize(MON, MON + timedelta(days=1), ["X"])["x"]
    assert (a["work"], a["leave"], a["absent"]) == (1, 1, 0)


def test_decision_only_once_and_reject_has_no_days(SL):
    rid = ta.create_leave_request(ME, "X", MON, 3, "ظرف")
    assert ta.decide_request(rid, False, 1, "A")["status"] == "rejected"
    assert ta.decide_request(rid, True, 2, "B") is None             # أدمن آخر بعده ⇒ لا تغيير
    assert ta.recorded_kind(ME, MON) is None


def test_overlap_cancel_and_revoke(SL):
    rid = ta.create_leave_request(ME, "X", MON, 3, "ظرف")
    assert ta.overlapping_request(ME, MON + timedelta(days=2), MON + timedelta(days=4))["id"] == rid
    assert not ta.cancel_request(rid, OTHER)                         # ليس طلبه
    assert ta.cancel_request(rid, ME)
    assert ta.overlapping_request(ME, MON, MON) is None
    rid2 = ta.create_leave_request(ME, "X", MON, 2, "ظرف")
    ta.decide_request(rid2, True, 1, "A")
    assert ta.revoke_approved(rid2, 1, "A")
    assert ta.recorded_kind(ME, MON) is None


def test_relinking_name_updates_history(SL):
    ta.set_linked_name(ME, "اسم خطأ")
    ta.set_emergency(ME, "اسم خطأ", ta.today_ist())
    ta.set_linked_name(ME, "علي")
    assert ta.summarize(ta.today_ist(), ta.today_ist(), ["علي"])["علي"]["emergency"] == 1


def test_absence_counted_from_first_activity(SL):
    # مترجم جديد أول تقرير له الأحد ⇒ لا غياب عليه قبلها
    _report(SL, MON + timedelta(days=6), name="جديد", uid=OTHER)
    a = ta.summarize(MON, MON + timedelta(days=6), ["جديد"])["جديد"]
    assert (a["work"], a["absent"]) == (1, 0)


def test_parse_day():
    t = date(2026, 12, 13)
    assert ta and __import__("bot.handlers.user.user_attendance", fromlist=["x"]).parse_day("25-12", t) == date(2026, 12, 25)
    from bot.handlers.user.user_attendance import parse_day
    assert parse_day("٠٥/٠١", t) == date(2027, 1, 5)
    assert parse_day("2026-12-20", t) == date(2026, 12, 20)
    assert parse_day("31-02", t) is None


def test_daily_board(SL):
    ta.set_linked_name(ME, "علي")
    today = ta.today_ist()
    ta.set_emergency(ME, "علي", today)
    board = {b["tg_user_id"]: b["kind"] for b in ta.daily_board(today)}
    assert board == {ME: "emergency", OTHER: "none"}


def test_evaluation_attach_and_pdf_excel(SL, monkeypatch):
    from bot.handlers.admin import admin_evaluation as ev
    ta.set_linked_name(ME, "علي أحمد")
    _report(SL, MON)
    ta.set_emergency(ME, "علي أحمد", ta.today_ist())
    results = ev._compute_rating([{"translator_id": 1, "translator_name": "علي أحمد", "total_reports": 1,
                                   "late_reports": 0, "work_days": 1, "attendance_days": 1}])
    ev._attach_attendance(results, MON, MON + timedelta(days=6))
    it = results[0]
    assert (it["emergency_days"], it["absent_days"], it["has_attendance"]) == (1, 4, True)  # ث، ر، خ، س غياب — الجمعة عطلة
    assert ev._period_bounds(2026, 2) == (date(2026, 2, 1), date(2026, 2, 28))
    pdf, ext = ev._generate_pdf(results, "ديسمبر 2026", 2026, 12, "07/12/2026", "13/12/2026")
    assert ext == "pdf" and pdf[:4] == b"%PDF"
    xl = ev._generate_excel(results, "ديسمبر 2026", 2026, 12)
    import io
    from openpyxl import load_workbook
    ws = load_workbook(io.BytesIO(xl)).worksheets[0]
    hdr = [c.value for c in ws[4]]
    assert hdr[-3:] == ["🚑 طوارئ فقط", "🌴 إجازة", "❌ غياب"]
    assert [c.value for c in ws[5]][-3:] == [1, 0, 4]
    # تغطية العطلة (الجمعة هنا) عدّاد مستقل بجانب أيام العمل
    _report(SL, MON + timedelta(days=4))
    ev._attach_attendance(results, MON, MON + timedelta(days=6))
    assert results[0]["cover_days"] == 1
    ws = load_workbook(io.BytesIO(ev._generate_excel(results, "ديسمبر 2026", 2026, 12))).worksheets[0]
    assert {h.value: v.value for h, v in zip(ws[4], ws[5])}["تغطية العطلة"] == 1
    assert ev._generate_pdf(results, "ديسمبر 2026", 2026, 12, "07/12/2026", "13/12/2026")[0][:4] == b"%PDF"
    monkeypatch.setenv("ATTENDANCE_OFF_DAYS", "sun")
    assert ta.cover_label() == "تغطية الأحد"


def test_reminders_skip_emergency_and_reporters(SL, monkeypatch):
    from services import translator_reminders as tr
    monkeypatch.setattr("bot.shared_auth.is_admin", lambda uid: False)
    ta.set_emergency(ME, "X", ta.today_ist())
    me = SimpleNamespace(tg_user_id=ME, is_approved=True)
    other = SimpleNamespace(tg_user_id=OTHER, is_approved=True)
    assert tr._needs_report_today(me) is False
    assert tr._needs_report_today(other) is True
    _report(SL, ta.today_ist(), uid=OTHER)
    assert tr._needs_report_today(other) is False


# ── تدفق المترجم (أزرار + نص) ─────────────────────────────────────────────────

class _Q:
    def __init__(self, data):
        self.data, self.edits, self.alerts = data, [], []
        self.message = SimpleNamespace(reply_text=self._reply)

    async def _reply(self, text, reply_markup=None, **k):
        self.edits.append((text, reply_markup))

    async def answer(self, text=None, show_alert=False):
        if text:
            self.alerts.append(text)

    async def edit_message_text(self, text, reply_markup=None, **k):
        self.edits.append((text, reply_markup))


class _M:
    def __init__(self, text):
        self.text, self.replies = text, []

    async def reply_text(self, text, reply_markup=None, **k):
        self.replies.append((text, reply_markup))


def test_leave_flow_end_to_end(SL, monkeypatch):
    from telegram.ext import ApplicationHandlerStop
    from bot.handlers.user import user_attendance as ua
    from bot.handlers.admin import admin_attendance as aa
    sent = []

    async def _notify(bot, rid):
        sent.append(rid)
        return 1
    monkeypatch.setattr(aa, "notify_admins_new_request", _notify)
    ta.set_linked_name(ME, "علي")
    ctx = SimpleNamespace(user_data={}, bot=None)
    user = SimpleNamespace(id=ME, full_name="Ali")

    def press(data):
        q = _Q(data)
        asyncio.run(ua.on_callback(SimpleNamespace(callback_query=q, effective_user=user,
                                                   effective_message=q.message), ctx))
        return q

    def type_(text):
        m = _M(text)
        with pytest.raises(ApplicationHandlerStop):
            asyncio.run(ua.on_text(SimpleNamespace(message=m, callback_query=None, effective_user=user,
                                                   effective_message=m), ctx))
        return m

    press("att:lv")
    press("att:lvs:1")                               # غداً
    press("att:lvd:x")
    type_("3")
    type_("ظرف عائلي")
    q = press("att:lvok")
    assert sent and "تم إرسال طلب الإجازة" in q.edits[-1][0]
    r = ta.get_request(sent[0])
    assert (r["days"], r["reason"], r["start"]) == (3, "ظرف عائلي", ta.today_ist() + timedelta(days=1))
    # أي زر قائمة أثناء الخطوات ⇒ خروج هادئ بلا ابتلاع (السجل يُحمَّل عند الإقلاع)
    from core.modules_bootstrap import bootstrap_all
    bootstrap_all()
    press("att:lv")
    press("att:lvs:x")
    m = _M("📝 إضافة تقرير جديد")
    asyncio.run(ua.on_text(SimpleNamespace(message=m, callback_query=None, effective_user=user, effective_message=m), ctx))
    assert "_att" not in ctx.user_data


def test_admin_approve_callback_notifies_translator(SL, monkeypatch):
    from bot.handlers.admin import admin_attendance as aa
    monkeypatch.setattr("bot.handlers.admin.decorators.is_admin", lambda uid: True, raising=False)
    rid = ta.create_leave_request(ME, "علي", MON, 2, "مرض")
    msgs = []

    async def send_message(chat_id, text, **k):
        msgs.append((chat_id, text))
    ctx = SimpleNamespace(user_data={}, bot=SimpleNamespace(send_message=send_message))
    q = _Q(f"attadm:ok:{rid}")
    upd = SimpleNamespace(callback_query=q, effective_user=SimpleNamespace(id=1, full_name="Admin"))
    fn = getattr(aa.on_callback, "__wrapped__", aa.on_callback)
    asyncio.run(fn(upd, ctx))
    assert ta.get_request(rid)["status"] == "approved"
    assert msgs and msgs[0][0] == ME and "اعتُمدت" in msgs[0][1]
    assert ta.recorded_kind(ME, MON + timedelta(days=1)) == "leave"


def test_home_is_buttons_only_and_one_tap_emergency(SL):
    from bot.handlers.user import user_attendance as ua
    ta.set_linked_name(ME, "علي")
    text, kb = ua._home(ME)
    labels = [b.text for r in kb.inline_keyboard for b in r]
    assert labels == ["🚑 اليوم طوارئ", "🌴 طلب إجازة"]
    assert "أمس" not in text and "الشهر" not in text
    ctx = SimpleNamespace(user_data={}, bot=None)
    q = _Q("att:em:0")
    asyncio.run(ua.on_callback(SimpleNamespace(callback_query=q, effective_user=SimpleNamespace(id=ME),
                                               effective_message=q.message), ctx))
    assert ta.recorded_kind(ME, ta.today_ist()) == "emergency"
    assert "تم تسجيل اليوم طوارئ" in q.alerts[0]
    assert [b.text for r in q.edits[-1][1].inline_keyboard for b in r][0] == "↩️ إلغاء طوارئ اليوم"


def test_leave_with_attachments_reaches_admin(SL, monkeypatch):
    from telegram.ext import ApplicationHandlerStop
    from bot.handlers.user import user_attendance as ua
    from bot.handlers.admin import admin_attendance as aa
    import config.settings as cs
    monkeypatch.setattr(cs, "ADMIN_IDS", [900])
    calls = []

    async def send_photo(chat_id, file_id, caption=None):
        calls.append(("photo", chat_id, file_id))

    async def send_document(chat_id, file_id, caption=None):
        calls.append(("doc", chat_id, file_id))

    async def send_message(chat_id, text, **k):
        calls.append(("msg", chat_id, text))
    bot = SimpleNamespace(send_photo=send_photo, send_document=send_document, send_message=send_message)
    ta.set_linked_name(ME, "علي")
    ctx = SimpleNamespace(user_data={}, bot=bot)
    user = SimpleNamespace(id=ME, full_name="Ali")

    def press(data):
        q = _Q(data)
        asyncio.run(ua.on_callback(SimpleNamespace(callback_query=q, effective_user=user,
                                                   effective_message=q.message), ctx))
        return q

    def send_media(photo=None, doc=None, group=None):
        m = _M(None)
        m.photo = [SimpleNamespace(file_id="small"), SimpleNamespace(file_id=photo)] if photo else None
        m.document = SimpleNamespace(file_id=doc) if doc else None
        m.media_group_id = group
        with pytest.raises(ApplicationHandlerStop):
            asyncio.run(ua.on_media(SimpleNamespace(message=m, callback_query=None, effective_user=user,
                                                    effective_message=m), ctx))
        return m

    press("att:lv")
    press("att:lvs:0")
    press("att:lvd:2")
    m = _M("اختبارات الجامعة")
    with pytest.raises(ApplicationHandlerStop):
        asyncio.run(ua.on_text(SimpleNamespace(message=m, callback_query=None, effective_user=user,
                                               effective_message=m), ctx))
    assert "أرفق صورة" in m.replies[-1][0]
    r1 = send_media(photo="EXAM_SCHEDULE")
    assert "استُلم: *1*" in r1.replies[-1][0]
    r2 = send_media(doc="EXAM_PDF")
    assert "استُلم: *2*" in r2.replies[-1][0]
    q = press("att:lvattok")
    assert "المرفقات: 2" in q.edits[-1][0]
    press("att:lvok")
    req = ta.my_requests(ME)[0]
    assert req["attachments"] == [{"t": "photo", "id": "EXAM_SCHEDULE"}, {"t": "doc", "id": "EXAM_PDF"}]
    # الأدمن: المرفقات أولاً ثم الطلب بأزرار القرار
    assert [c[0] for c in calls] == ["photo", "doc", "msg"] and all(c[1] == 900 for c in calls)
    assert "المرفقات: 2" in calls[-1][2]


def test_media_ignored_outside_attach_step(SL):
    from bot.handlers.user import user_attendance as ua
    ctx = SimpleNamespace(user_data={}, bot=None)
    m = _M(None)
    m.photo, m.document, m.media_group_id = [SimpleNamespace(file_id="x")], None, None
    asyncio.run(ua.on_media(SimpleNamespace(message=m, effective_user=SimpleNamespace(id=ME)), ctx))
    assert not m.replies                                  # لا يبتلع صور المرفقات الطبية وغيرها


def test_absence_is_admin_only(SL, monkeypatch):
    """❌ الغياب من الأدمن فقط: لا زر عند المترجم، والمترجم لا يلغيه ولا يحوّله طوارئ."""
    from bot.handlers.user import user_attendance as ua
    from bot.handlers.admin import admin_attendance as aa
    monkeypatch.setattr("bot.handlers.admin.decorators.is_admin", lambda uid: True, raising=False)
    monkeypatch.setattr("bot.shared_auth.is_admin", lambda uid: False)
    msgs = []

    async def send_message(chat_id, text, **k):
        msgs.append((chat_id, text))
    ta.set_linked_name(ME, "علي")
    ctx = SimpleNamespace(user_data={}, bot=SimpleNamespace(send_message=send_message))
    today = ta.today_ist()

    def tr_press(data):
        q = _Q(data)
        asyncio.run(ua.on_callback(SimpleNamespace(callback_query=q, effective_user=SimpleNamespace(id=ME),
                                                   effective_message=q.message), ctx))
        return q

    def adm_press(data):
        q = _Q(data)
        upd = SimpleNamespace(callback_query=q, effective_user=SimpleNamespace(id=1, full_name="Admin"))
        asyncio.run(getattr(aa.on_callback, "__wrapped__", aa.on_callback)(upd, ctx))
        return q

    # زر قديم في رسالة سابقة لا يسجّل شيئاً
    tr_press("att:ab:0")
    assert ta.recorded_kind(ME, today) is None

    # المترجم سجّل طوارئ ⇒ الأدمن يسجّل غياباً فوقها
    ta.set_emergency(ME, "علي", today)
    q = adm_press("attadm:abs:0")
    cbs = [b.callback_data for r in q.edits[-1][1].inline_keyboard for b in r]
    assert f"attadm:abt:0:{ME}" in cbs
    adm_press(f"attadm:abt:0:{ME}")
    assert ta.recorded_kind(ME, today) == "absent"
    assert msgs and msgs[-1][0] == ME and "غياب" in msgs[-1][1]
    assert ta.summarize(today, today, ["علي"])["علي"]["absent"] == 1

    # المترجم: لا إلغاء ولا تحويل لطوارئ
    text, kb = ua._home(ME)
    assert "غياب" in text and not kb.inline_keyboard[0][0].text.startswith("↩️")
    assert all(b.callback_data not in ("att:abx:0", "att:em:0") for r in kb.inline_keyboard for b in r)
    assert ta.set_emergency(ME, "علي", today) == "is_absent"
    tr_press("att:abx:0")
    assert ta.recorded_kind(ME, today) == "absent"

    # الأدمن يلغيه بضغطة ثانية ⇒ يُبلَّغ المترجم
    adm_press(f"attadm:abt:0:{ME}")
    assert ta.recorded_kind(ME, today) is None and "أُلغي" in msgs[-1][1]

    # لا غياب على من أنزل تقريراً
    _report(SL, today, uid=OTHER)
    assert ta.admin_set_absent(OTHER, "سامي", today) == "has_reports"
    assert ta.admin_set_absent(ME, "علي", today + timedelta(days=1)) == "not_allowed"


def test_sunday_is_default_off_and_sunday_cover_counts_as_work(SL, monkeypatch):
    monkeypatch.delenv("ATTENDANCE_OFF_DAYS", raising=False)
    assert ta.weekly_off_days() == {6}
    sun = MON + timedelta(days=6)                      # الأحد 13
    sat = MON + timedelta(days=5)
    ta.set_linked_name(ME, "علي")
    _report(SL, MON - timedelta(days=7), name="علي")   # نشاط سابق (لا غياب قبل أول نشاط)
    _report(SL, sun, name="علي")                       # نزل الأحد يغطي
    a = ta.summarize(sat, sun, ["علي"])["علي"]
    # السبت بلا شيء ⇒ غياب • الأحد بتقرير ⇒ عمل (لا يُحسب عطلة)
    assert (a["work"], a["cover"], a["absent"], a["off"]) == (1, 1, 1, 0)
    # أحد بلا تقرير ⇒ عطلة لا غياب
    b = ta.summarize(MON - timedelta(days=1), MON - timedelta(days=1), ["علي"])
    assert (b["علي"]["absent"], b["علي"]["off"]) == (0, 1)


def test_attendance_opens_directly_with_auto_name(SL):
    """«🗓️ الدوام» يفتح الخيارين مباشرة — الاسم يُستنتج تلقائياً بلا «حدّد اسمك»."""
    from bot.handlers.user import user_attendance as ua
    _report(SL, MON, name="علي أحمد")
    _report(SL, MON, name="علي أحمد")
    _report(SL, MON, name="سامي")
    shown = []

    async def fake_show(update, text, kb):
        shown.append((text, kb))
    import pytest as _p
    mp = _p.MonkeyPatch()
    mp.setattr(ua, "_show", fake_show)
    try:
        upd = SimpleNamespace(effective_user=SimpleNamespace(id=ME))
        asyncio.run(ua._go_home(upd, SimpleNamespace(user_data={})))
    finally:
        mp.undo()
    labels = [b.text for r in shown[-1][1].inline_keyboard for b in r]
    assert labels == ["🚑 اليوم طوارئ", "🌴 طلب إجازة"]
    assert "اسمك" not in shown[-1][0]
    assert ta.linked_name(ME) == "علي أحمد"
    # بلا تقارير ⇒ من دليل المترجمين بنفس المعرّف، ثم اسم الحساب
    from db.models import TranslatorDirectory
    with SL() as s:
        s.add(TranslatorDirectory(translator_id=OTHER, name="سامي محمد"))
        s.commit()
    assert ta.ensure_linked_name(OTHER) == "سامي محمد"
    assert ta.auto_name(999) == "999"
