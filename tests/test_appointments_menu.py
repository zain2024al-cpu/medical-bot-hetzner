"""📅 المواعيد: «تأجيل موعد» بسبب مختار بزر + «حجز موعد» على نفس المسار."""
import asyncio
from types import SimpleNamespace

from bot.handlers.user.user_reports_add_helpers import PREDEFINED_ACTIONS
from bot.handlers.user.user_reports_add_new_system import action_type_handlers as ath
from bot.handlers.user.user_reports_add_new_system.flows import app_reschedule as ar
from bot.handlers.user.user_reports_add_new_system.field_registry import (
    get_fields_for_medical_action, VALID_FLOW_TYPES,
)
from bot.handlers.user.user_reports_add_new_system.states import (
    APP_RESCHEDULE_REASON, APP_RESCHEDULE_RETURN_DATE,
)
from services.broadcast_service import _build_appointment_reschedule_fields


class Msg:
    def __init__(self, text=None):
        self.text = text
        self.sent = []

    async def reply_text(self, text, reply_markup=None, parse_mode=None):
        self.sent.append((text, reply_markup))
        return self


class Query:
    def __init__(self, data):
        self.data = data
        self.message = Msg()
        self.edits = []

    async def answer(self, *a, **k):
        pass

    async def edit_message_text(self, text, reply_markup=None, parse_mode=None):
        self.edits.append((text, reply_markup))


def _ctx(action):
    return SimpleNamespace(user_data={"report_tmp": {"medical_action": action}})


def _cbs(kb):
    return [b.callback_data for row in kb.inline_keyboard for b in row]


def _run(c):
    return asyncio.run(c)


def test_appointments_category_groups_both_actions():
    text, kb, _ = ath._build_action_type_keyboard(city=None)
    cbs = _cbs(kb)
    assert "action_cat:appointments" in cbs
    # «تأجيل موعد» لم يعد زراً مباشراً في القائمة الرئيسية
    resch_idx = PREDEFINED_ACTIONS.index("تأجيل موعد")
    assert f"action_idx:{resch_idx}" not in cbs
    _t, sub, _ = ath._build_category_submenu("appointments")
    sub_cbs = _cbs(sub)
    assert f"action_idx:{resch_idx}" in sub_cbs
    assert f"action_idx:{PREDEFINED_ACTIONS.index('حجز موعد')}" in sub_cbs
    # حجز موعد في آخر القائمة ⇒ فهارس الأزرار القديمة لم تتغيّر
    assert PREDEFINED_ACTIONS[-1] == "حجز موعد"


def test_reschedule_start_shows_cause_buttons():
    ctx, m = _ctx("تأجيل موعد"), Msg()
    st = _run(ar.start_appointment_reschedule_flow(m, ctx))
    assert st == APP_RESCHEDULE_REASON
    cbs = _cbs(m.sent[0][1])
    assert {"resch_cause:doctor", "resch_cause:patient", "resch_cause:translator",
            "resch_cause:other"} <= set(cbs)


def test_cause_then_skip_goes_to_calendar(monkeypatch):
    async def fake_cal(message, context):
        context.user_data["_cal_shown"] = True
    monkeypatch.setattr(ar, "_show_reschedule_calendar", fake_cal)
    ctx = _ctx("تأجيل موعد")
    _run(ar.start_appointment_reschedule_flow(Msg(), ctx))
    assert _run(ar.handle_reschedule_cause(SimpleNamespace(callback_query=Query("resch_cause:doctor")), ctx)) == APP_RESCHEDULE_REASON
    st = _run(ar.handle_reschedule_cause(SimpleNamespace(callback_query=Query("resch_cause:skip")), ctx))
    assert st == APP_RESCHEDULE_RETURN_DATE
    assert ctx.user_data["report_tmp"]["app_reschedule_reason"] == "الطبيب غير موجود"
    assert ctx.user_data["_cal_shown"]


def test_cause_with_details_and_typing_before_choice(monkeypatch):
    async def fake_cal(message, context):
        pass
    monkeypatch.setattr(ar, "_show_reschedule_calendar", fake_cal)
    ctx = _ctx("تأجيل موعد")
    _run(ar.start_appointment_reschedule_flow(Msg(), ctx))
    # كتابة نص قبل اختيار السبب ⇒ إعادة عرض الأزرار
    m = Msg("سبب ما")
    assert _run(ar.handle_app_reschedule_reason(SimpleNamespace(message=m), ctx)) == APP_RESCHEDULE_REASON
    assert "app_reschedule_reason" not in ctx.user_data["report_tmp"]
    _run(ar.handle_reschedule_cause(SimpleNamespace(callback_query=Query("resch_cause:patient")), ctx))
    st = _run(ar.handle_app_reschedule_reason(SimpleNamespace(message=Msg("لم يرد على الاتصال")), ctx))
    assert st == APP_RESCHEDULE_RETURN_DATE
    assert ctx.user_data["report_tmp"]["app_reschedule_reason"] == "المريض لم ينزل / لم يتجاوب — لم يرد على الاتصال"


def test_other_cause_requires_text(monkeypatch):
    async def fake_cal(message, context):
        pass
    monkeypatch.setattr(ar, "_show_reschedule_calendar", fake_cal)
    ctx = _ctx("تأجيل موعد")
    _run(ar.start_appointment_reschedule_flow(Msg(), ctx))
    q = Query("resch_cause:other")
    _run(ar.handle_reschedule_cause(SimpleNamespace(callback_query=q), ctx))
    assert "resch_cause:skip" not in _cbs(q.edits[-1][1])
    _run(ar.handle_app_reschedule_reason(SimpleNamespace(message=Msg("ظرف طارئ في المستشفى")), ctx))
    assert ctx.user_data["report_tmp"]["app_reschedule_reason"] == "ظرف طارئ في المستشفى"


def test_booking_flow_text_purpose_and_skips_return_reason(monkeypatch):
    async def fake_cal(message, context):
        pass
    called = {}
    async def fake_sel(message, context, flow):
        called["flow"] = flow
    monkeypatch.setattr(ar, "_show_reschedule_calendar", fake_cal)
    monkeypatch.setattr(ar, "show_translator_selection", fake_sel)
    ctx, m = _ctx("حجز موعد"), Msg()
    _run(ar.start_appointment_reschedule_flow(m, ctx))
    assert not any(c and c.startswith("resch_cause:") for c in _cbs(m.sent[0][1]))
    _run(ar.handle_app_reschedule_reason(SimpleNamespace(message=Msg("مراجعة نتائج التحاليل")), ctx))
    rt = ctx.user_data["report_tmp"]
    assert rt["app_reschedule_reason"] == "مراجعة نتائج التحاليل"
    assert rt["medical_action"] == "حجز موعد"
    _run(ar.finish_booking_after_time(Msg(), ctx))
    assert called["flow"] == "appointment_reschedule"


def test_broadcast_labels_and_fields():
    b = "\n".join(_build_appointment_reschedule_fields(
        {"medical_action": "حجز موعد", "app_reschedule_reason": "فحوصات"}))
    assert "سبب الموعد" in b and "تأجيل" not in b
    r = "\n".join(_build_appointment_reschedule_fields(
        {"medical_action": "تأجيل موعد", "app_reschedule_reason": "الطبيب غير موجود"}))
    assert "سبب تأجيل الموعد" in r
    keys = [f.key for f in get_fields_for_medical_action("حجز موعد")]
    assert "app_reschedule_reason" in keys and "app_reschedule_return_reason" not in keys
    assert "appointment_booking" not in VALID_FLOW_TYPES
    src = open(ath.__file__, encoding="utf-8").read()
    assert '"حجز موعد": "appointment_reschedule"' in src
