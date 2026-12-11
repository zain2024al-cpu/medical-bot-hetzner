"""كيماوي + مناعي: «طريقة الإعطاء» تُسأل مرة واحدة بعد آخر نوع لا بعد كل نوع."""
import asyncio
from types import SimpleNamespace

import bot.handlers.user.user_reports_add_new_system.flows.oncology_multiselect as om
import bot.handlers.user.user_reports_add_new_system.flows.oncology_plan as op
from bot.handlers.user.user_reports_add_new_system.states import (
    ONCOLOGY_DELIVERY_MODE, ONCOLOGY_QUEUE_CHEMO_SESSION, TREATMENT_COMPLAINT, PLAN_CURRENT,
)


class _Msg:
    def __init__(self, log, text=""):
        self.log, self.text = log, text

    async def reply_text(self, text, reply_markup=None, parse_mode=None):
        self.log.append(text)


def _upd(log, text):
    return SimpleNamespace(message=_Msg(log, text), effective_user=SimpleNamespace(id=1, full_name="x", username=None))


def test_delivery_asked_once_after_last_type():
    log = []
    ctx = SimpleNamespace(user_data={"report_tmp": {
        "_onc_queue": ["chemo", "immuno"], "_onc_selected_snapshot": ["chemo", "immuno"], "_onc_summaries": {}}})

    async def flow():
        # بلا patient_id ⇒ لا خطة تُحفظ: رقم الحالية فقط
        st = await om._process_next_in_queue(_Msg(log), ctx)
        assert st == PLAN_CURRENT                                # رقم دورة الكيماوي
        st = await op.handle_plan_text(_upd(log, "3"), ctx)
        assert st == ONCOLOGY_QUEUE_CHEMO_SESSION                # رقم الجلسة
        st = await om.handle_oncology_queue_chemo_session(_upd(log, "2"), ctx)
        assert st == PLAN_CURRENT                                # ⬅️ مباشرة للمناعي، بلا طريقة إعطاء
        assert not any("طريقة الإعطاء" in t for t in log)
        st = await op.handle_plan_text(_upd(log, "5"), ctx)
        assert st == ONCOLOGY_DELIVERY_MODE                      # مرة واحدة الآن
        st = await om.handle_oncology_delivery_days(_upd(log, "4"), ctx)
        assert st == TREATMENT_COMPLAINT

    asyncio.run(flow())
    assert sum("طريقة الإعطاء" in t for t in log) == 1
    summary = ctx.user_data["report_tmp"]["treatment_plan_summary"]
    assert "الكيماوي" in summary and "المناعي" in summary
    assert summary.count("رقود (4 أيام متوقعة)") == 1


def test_single_type_still_asks_delivery():
    log = []
    ctx = SimpleNamespace(user_data={"report_tmp": {}})
    st = asyncio.run(om._after_type_numbers(_Msg(log), ctx))
    assert st == ONCOLOGY_DELIVERY_MODE
