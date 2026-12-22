"""💉 استشارة التخدير — المسار كاملاً عبر معالجات ConversationHandler الفعلية حتى الحفظ والبطاقة."""
import asyncio
from datetime import datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from telegram.ext import Application, CallbackQueryHandler, ConversationHandler, MessageHandler

import db.session as dbs
from bot.handlers.user.user_reports_add_new_system import states as st
from db.models import Base, Patient, Report, TranslatorDirectory, User

ACTION = "استشارة التخدير"
UID = 501


class Msg:
    def __init__(self, out, text=None):
        self.out, self.text, self.message_id, self.chat_id = out, text, 1, UID
        self.chat = SimpleNamespace(id=UID)

    async def reply_text(self, text, reply_markup=None, **k):
        self.out.append((text, reply_markup))
        return Msg(self.out)

    async def delete(self):
        pass


class Query:
    def __init__(self, out, data):
        self.out, self.data, self.message = out, data, Msg(out)
        self.from_user = SimpleNamespace(id=UID)

    async def answer(self, *a, **k):
        pass

    async def edit_message_text(self, text, reply_markup=None, **k):
        self.out.append((text, reply_markup))


@pytest.fixture(scope="module")
def conv():
    from bot.handlers_registry import register_all_handlers
    app = Application.builder().token("1:T").build()
    register_all_handlers(app)
    return next(h for hs in app.handlers.values() for h in hs
                if isinstance(h, ConversationHandler) and st.ANESTHESIA_DECISION in h.states)


class Chat:
    """يختار المعالج من حالة المحادثة نفسها كما يفعل PTB، ويتابع الحالة الراجعة."""
    def __init__(self, conv, state, tmp=None):
        self.conv, self.state, self.out = conv, state, []
        self.ctx = SimpleNamespace(user_data={"report_tmp": tmp or {}, "_nav_stack": []}, bot=None, args=None)

    @property
    def tmp(self):
        return self.ctx.user_data["report_tmp"]

    def _run(self, kind, upd, data=None):
        for h in self.conv.states[self.state]:
            if isinstance(h, kind) and (data is None or h.pattern.match(data)):
                res = asyncio.run(h.callback(upd, self.ctx))
                self.state = self.state if res is None else res
                return self
        raise AssertionError(f"لا معالج في الحالة {self.state} لـ {data or 'نص'}")

    def say(self, text):
        u = SimpleNamespace(id=UID)
        m = Msg(self.out, text)
        return self._run(MessageHandler, SimpleNamespace(
            message=m, effective_message=m, callback_query=None, effective_user=u, effective_chat=m.chat))

    def tap(self, data):
        q = Query(self.out, data)
        return self._run(CallbackQueryHandler, SimpleNamespace(
            message=None, effective_message=q.message, callback_query=q, effective_user=q.from_user,
            effective_chat=q.message.chat), data)

    @property
    def last(self):
        return self.out[-1][0]

    @property
    def buttons(self):
        return [b.callback_data for row in self.out[-1][1].inline_keyboard for b in row]


def _start(conv):
    from bot.handlers.user.user_reports_add_helpers import PREDEFINED_ACTIONS
    return Chat(conv, st.STATE_SELECT_ACTION_TYPE).tap(f"action_idx:{PREDEFINED_ACTIONS.index(ACTION)}")


def test_listed_under_consultations_and_department_exists():
    from bot.handlers.user.user_reports_add_new_system.action_type_handlers import ACTION_CATEGORIES
    from shared.departments import DIRECT_DEPARTMENTS
    consult = next(c for c in ACTION_CATEGORIES if c[0] == "consult")
    assert ACTION in [a[0] for a in consult[2]]
    assert "التخدير" in DIRECT_DEPARTMENTS


def test_steps_with_return_date(conv):
    c = _start(conv)
    assert c.state == st.ANESTHESIA_DECISION and "قرار الطبيب" in c.last
    assert c.say("لائق للتخدير").state == st.ANESTHESIA_NOTES and "ملاحظات" in c.last
    assert c.say("ضغط مرتفع").state == st.ANESTHESIA_TESTS and "فحوصات" in c.last
    assert c.say("تخطيط قلب").state == st.ANESTHESIA_FOLLOWUP_ASK and "تاريخ عودة" in c.last
    assert c.tap("anesthesia:followup_yes").state == st.ANESTHESIA_FOLLOWUP_DATE
    assert c.tap("followup_cal_day:2099-01-05").state == st.ANESTHESIA_FOLLOWUP_DATE
    assert c.tap("followup_time_hour:11").state == st.ANESTHESIA_FOLLOWUP_REASON and "سبب العودة" in c.last
    assert c.say("قبل العملية").state == "MEDICAL_REPORT_ASK"
    t = c.tmp
    assert (t["decision"], t["notes"], t["tests"], t["followup_reason"]) == (
        "لائق للتخدير", "ضغط مرتفع", "تخطيط قلب", "قبل العملية")
    assert str(t["followup_date"]).startswith("2099-01-05") and t["followup_time"] == "11:00"


def test_no_tests_no_return_date_then_back_and_change_mind(conv):
    c = _start(conv).say("قرار").say("ملاحظة").tap("anesthesia:no_tests")
    assert c.tmp["tests"] == "لا يوجد"
    assert c.tap("anesthesia:followup_no").state == "MEDICAL_REPORT_ASK"
    assert c.tmp["followup_date"] is None and c.tmp["followup_reason"] == "لا يوجد"
    # رجوع خطوة خطوة: البوابة ⇐ تاريخ العودة ⇐ الفحوصات ⇐ ملاحظات ⇐ قرار، بأزرار كل شاشة
    assert c.tap("nav:back").state == st.ANESTHESIA_FOLLOWUP_ASK
    assert {"anesthesia:followup_yes", "anesthesia:followup_no", "nav:back"} <= set(c.buttons)
    assert c.tap("nav:back").state == st.ANESTHESIA_TESTS and "anesthesia:no_tests" in c.buttons
    assert c.tap("nav:back").state == st.ANESTHESIA_NOTES and "ملاحظات" in c.last
    assert c.tap("nav:back").state == st.ANESTHESIA_DECISION and "قرار الطبيب" in c.last
    # نعم ثم رجوع ثم لا ⇒ لا يبقى تاريخ عالق
    c.say("ق").say("م").say("لا").tap("anesthesia:followup_yes")
    assert "followup_reason" not in c.tmp
    c.tap("followup_cal_day:2099-01-05").tap("followup_time_hour:11")
    while c.state != st.ANESTHESIA_FOLLOWUP_ASK:
        c.tap("nav:back")
    c.tap("anesthesia:followup_no")
    assert c.tmp["followup_date"] is None and c.tmp["followup_time"] is None


@pytest.fixture
def db(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    SL = sessionmaker(bind=eng)
    import bot.shared_auth as sa
    import bot.handlers.user.user_reports_add_new_system.flows.shared as sh
    import bot.handlers.user.user_reports_edit as ure
    for mod in (dbs, sa, sh, ure):
        monkeypatch.setattr(mod, "SessionLocal", SL)
    monkeypatch.setattr("services.report_groups.resolve_report_card_group_id", lambda rid: -100)
    with SL() as s:
        s.add(Patient(id=1, full_name="مريض"))
        s.add(User(id=10, tg_user_id=UID, full_name="T", is_approved=True))
        s.add(TranslatorDirectory(translator_id=UID, name="زين"))
        s.commit()
    sent = []

    async def fake(bot, data):
        sent.append(data)
        return {}
    monkeypatch.setattr("services.broadcast_service.broadcast_new_report", fake)
    return SimpleNamespace(SL=SL, sent=sent)


def _save(db, **over):
    from bot.handlers.user.user_reports_add_new_system.flows.shared import save_report_to_database
    tmp = {"patient_id": 1, "patient_name": "مريض", "hospital_name": "Apollo", "department_name": "التخدير",
           "doctor_name": "Dr. A", "report_date": datetime(2026, 12, 23, 10), "translator_name": "زين",
           "translator_id": UID, "medical_action": ACTION, "current_flow": "anesthesia_consult",
           "decision": "قرار-س", "notes": "ملاحظة-س", "tests": "فحص-س", "followup_date": datetime(2099, 1, 5),
           "followup_time": "11:00", "followup_reason": "سبب-س", "_medical_report_pending": True,
           "_medical_report_step_done": True, **over}
    ctx = SimpleNamespace(user_data={"report_tmp": tmp, "_user_id": UID}, bot=SimpleNamespace())
    asyncio.run(save_report_to_database(Query([], "save"), ctx, "anesthesia_consult"))
    with db.SL() as s:
        rep = s.query(Report).one()
        return {c: getattr(rep, c) for c in Report.__table__.columns.keys()}


def _card(data):
    from services.broadcast_service import format_report_message
    return format_report_message(data).replace("\\", "")


def test_saved_and_shown_in_group_in_order(db):
    r = _save(db)
    assert r["medical_action"] == ACTION and r["department"] == "التخدير"
    assert (r["notes"], r["medications"], r["followup_reason"]) == ("ملاحظة-س", "فحص-س", "سبب-س")
    text = _card(db.sent[0])
    order = [text.index(w) for w in ("التخدير", "قرار-س", "ملاحظة-س", "فحص-س", "2099", "سبب-س", "زين")]
    assert order == sorted(order), text
    for w in ("قرار-س", "ملاحظة-س", "فحص-س"):
        assert text.count(w) == 1


def test_without_tests_and_return_date_nothing_empty_is_shown(db):
    r = _save(db, tests="لا يوجد", followup_date=None, followup_time=None, followup_reason="لا يوجد")
    assert r["followup_date"] is None
    text = _card(db.sent[0])
    for w in ("الفحوصات", "موعد العودة", "سبب العودة"):
        assert w not in text


@pytest.mark.parametrize("field,kept", [("decision", ("ملاحظة-س", "فحص-س")), ("tests", ("قرار-س", "ملاحظة-س")),
                                        ("notes", ("قرار-س", "فحص-س"))])
def test_edit_after_publish_changes_only_that_field(db, field, kept):
    import bot.handlers.user.user_reports_edit as ure
    r = _save(db)
    out = []
    ctx = SimpleNamespace(user_data={"edit_report_id": r["id"]}, bot=SimpleNamespace())
    q = Query(out, f"edit_report:{r['id']}")
    upd = SimpleNamespace(callback_query=q, message=None, effective_user=q.from_user, effective_chat=q.message.chat)
    asyncio.run(ure.handle_report_selection(upd, ctx))
    shown = [b.callback_data for row in out[-1][1].inline_keyboard for b in row]
    assert {"edit_field:decision", "edit_field:notes", "edit_field:tests", "edit_field:followup_date"} <= set(shown)
    assert ctx.user_data["current_report_data"]["decision"] == "قرار-س"
    assert ctx.user_data["current_report_data"]["tests"] == "فحص-س"

    ctx.user_data.update(edit_field=field, new_value="جديد-س")
    assert asyncio.run(ure.save_edit_to_database(q, ctx))
    asyncio.run(ure.handle_republish(upd, ctx))
    text = _card(db.sent[-1])
    for w in (*kept, "جديد-س", "سبب-س"):
        assert w in text, text


def test_edit_before_publish(conv, db):
    c = _start(conv).say("قرار").say("ملاحظة").say("فحص").tap("anesthesia:followup_no")
    c.state = st.ANESTHESIA_CONFIRM
    c.tap("edit_field:anesthesia_consult:tests").say("فحص-معدّل")
    assert c.tmp["tests"] == "فحص-معدّل" and c.tmp["decision"] == "قرار"
    assert "فحص-معدّل" in "".join(t for t, _ in c.out)
