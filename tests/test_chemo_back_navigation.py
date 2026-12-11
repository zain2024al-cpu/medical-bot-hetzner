"""رجوع مسار الكيماوي: رقم الجلسة ⇐ رقم الدورة، وشكوى المريض ⇐ طريقة الإعطاء."""
import asyncio
from types import SimpleNamespace

from bot.handlers.user.user_reports_add_new_system.execute_smart_state_action import execute_smart_state_action
from bot.handlers.user.user_reports_add_new_system.states import (
    TREATMENT_PLAN_SETUP, ONCOLOGY_DELIVERY_MODE,
)


class _Q:
    def __init__(self):
        self.calls = []

    async def edit_message_text(self, text, reply_markup=None, parse_mode=None):
        self.calls.append((text, reply_markup))

    async def answer(self, *a, **k):
        pass


def _run(step, flow, tmp):
    q = _Q()
    upd = SimpleNamespace(callback_query=q, effective_user=SimpleNamespace(id=1), effective_chat=None)
    ctx = SimpleNamespace(user_data={"report_tmp": tmp})
    res = asyncio.run(execute_smart_state_action(step, flow, upd, ctx))
    return res, q.calls


def _cb(markup):
    return [b.callback_data for row in markup.inline_keyboard for b in row]


def test_back_to_chemo_cycle_number_shows_chemo_screen():
    # حتى لو بقي مفتاح قديم من تقرير غسيل كلى سابق، المسار الحالي هو الحَكَم
    res, calls = _run(TREATMENT_PLAN_SETUP, "treatment_chemo",
                      {"current_flow": "treatment_chemo", "_treatment_key": "dialysis"})
    assert res == TREATMENT_PLAN_SETUP
    text = calls[-1][0]
    assert "العلاج الكيماوي" in text and "الدورة" in text
    assert "غسيل" not in text and "الكلي" not in text


def test_back_to_delivery_mode_is_known_and_has_back():
    res, calls = _run(ONCOLOGY_DELIVERY_MODE, "treatment_chemo", {"current_flow": "treatment_chemo"})
    assert res == ONCOLOGY_DELIVERY_MODE
    text, markup = calls[-1]
    assert "طريقة الإعطاء" in text and "خطأ" not in text
    assert {"onc_delivery:outpatient", "onc_delivery:admission", "nav:back"} <= set(_cb(markup))


def test_delivery_mode_state_accepts_back():
    from telegram.ext import Application, CallbackQueryHandler, ConversationHandler
    from bot.handlers_registry import register_all_handlers
    app = Application.builder().token("1:T").build()
    register_all_handlers(app)
    ok = False
    for hs in app.handlers.values():
        for h in hs:
            if isinstance(h, ConversationHandler) and ONCOLOGY_DELIVERY_MODE in h.states:
                ok = any(isinstance(x, CallbackQueryHandler) and x.pattern and x.pattern.match("nav:back")
                         for x in h.states[ONCOLOGY_DELIVERY_MODE])
    assert ok
