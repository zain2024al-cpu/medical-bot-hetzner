"""الخطة العلاجية للكيماوي/المناعي/الموجّه: أول مرة، ✅ التالية، التمديد، دورة بلا جلسات."""
import asyncio
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import services.treatment_plan_service as tps
import bot.handlers.user.user_reports_add_new_system.flows.oncology_plan as op
from db.models import Base, TreatmentPlan, TreatmentPlanChangeLog
from bot.handlers.user.user_reports_add_new_system.states import (
    PLAN_TOTAL, PLAN_CURRENT, PLAN_CHEMO_MODE, PLAN_NEXT, PLAN_EDIT_TOTAL, PLAN_EDIT_REASON,
    TREATMENT_CHEMO_SESSION_NUMBER, ONCOLOGY_DELIVERY_MODE, PLAN_SESSIONS_COUNT,
)


@pytest.fixture
def SL(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    SL = sessionmaker(bind=eng)
    monkeypatch.setattr(tps, "SessionLocal", SL)
    return SL


class _Msg:
    def __init__(self, log, text=""):
        self.log, self.text = log, text

    async def reply_text(self, text, reply_markup=None, parse_mode=None):
        self.log.append((text, reply_markup))


class _Q:
    def __init__(self, log, data):
        self.log, self.data, self.message = log, data, _Msg(log)

    async def answer(self, *a, **k):
        pass

    async def edit_message_text(self, text, reply_markup=None, parse_mode=None):
        self.log.append((text, reply_markup))


def _ctx(**tmp):
    return SimpleNamespace(user_data={"report_tmp": dict(tmp)})


def _txt(log, ctx, t):
    return asyncio.run(op.handle_plan_text(SimpleNamespace(message=_Msg(log, t)), ctx))


def _cb(log, ctx, d):
    return asyncio.run(op.handle_plan_callback(SimpleNamespace(callback_query=_Q(log, d)), ctx))


def _buttons(markup):
    return [b.callback_data for r in markup.inline_keyboard for b in r]


def test_first_time_chemo_plan_then_next_then_extend(SL):
    log = []
    # ── التقرير ١: لا خطة ⇒ العدد الكلي، الحالية، نظام الدورة ──
    ctx = _ctx(patient_id=7)
    assert asyncio.run(op.start_plan_step(_Msg(log), ctx, "chemo")) == PLAN_TOTAL
    assert _txt(log, ctx, "4") == PLAN_CURRENT
    assert _txt(log, ctx, "1") == PLAN_CHEMO_MODE
    assert _cb(log, ctx, "oplan:mode:single") == ONCOLOGY_DELIVERY_MODE  # بلا سؤال رقم الجلسة
    summ = ctx.user_data["report_tmp"]["treatment_plan_summary"]
    assert "رقم الدورة الحالية: 1 من 4" in summ and "جلسة واحدة فقط" in summ
    op.commit_pending_plans(ctx.user_data["report_tmp"], actor_id=1, actor_name="م")
    with SL() as s:
        plan = s.query(TreatmentPlan).one()
        assert (plan.total_sessions, plan.current_session, plan.cycle_has_sessions) == (4, 1, 0)

    # ── التقرير ٢: ✅ الدورة 2 بضغطة ──
    log, ctx = [], _ctx(patient_id=7)
    assert asyncio.run(op.start_plan_step(_Msg(log), ctx, "chemo")) == PLAN_NEXT
    assert "oplan:next" in _buttons(log[-1][1]) and "الدورة 2" in str(log[-1][1])
    assert _cb(log, ctx, "oplan:next") == ONCOLOGY_DELIVERY_MODE
    op.commit_pending_plans(ctx.user_data["report_tmp"])
    with SL() as s:
        assert s.query(TreatmentPlan).one().current_session == 2
        assert s.query(TreatmentPlanChangeLog).count() == 0  # التقدّم العادي لا يُسجَّل كتعديل

    # ── التقرير ٣: الطبيب مدّد 4 ⇒ 6 بسبب ──
    log, ctx = [], _ctx(patient_id=7)
    asyncio.run(op.start_plan_step(_Msg(log), ctx, "chemo"))
    assert _cb(log, ctx, "oplan:edit") == PLAN_EDIT_TOTAL
    assert _txt(log, ctx, "6") == PLAN_EDIT_REASON
    assert _txt(log, ctx, "قرار الطبيب بالتمديد") == PLAN_NEXT
    assert "من 4 إلى 6" in log[-1][0]
    _cb(log, ctx, "oplan:next")
    summ = ctx.user_data["report_tmp"]["treatment_plan_summary"]
    assert "3 من 6" in summ and "عُدّلت الخطة من 4 إلى 6 — قرار الطبيب بالتمديد" in summ
    op.commit_pending_plans(ctx.user_data["report_tmp"], actor_id=1, actor_name="م")
    with SL() as s:
        plan = s.query(TreatmentPlan).one()
        assert (plan.total_sessions, plan.current_session) == (6, 3)
        assert s.query(TreatmentPlanChangeLog).one().reason == "قرار الطبيب بالتمديد"


def test_reason_is_optional_and_nothing_saved_without_publish(SL):
    tps.create_plan(9, "immuno", "sessions", total_sessions=5, current_session=5)
    log, ctx = [], _ctx(patient_id=9)
    asyncio.run(op.start_plan_step(_Msg(log), ctx, "immuno"))
    assert "اكتملت الخطة" in log[-1][0]                       # 5 من 5
    _cb(log, ctx, "oplan:edit"); _txt(log, ctx, "8")
    assert _cb(log, ctx, "oplan:noreason") == PLAN_NEXT       # تخطي السبب
    _cb(log, ctx, "oplan:next")
    with SL() as s:                                            # لم يُنشَر ⇒ لا تغيير
        assert s.query(TreatmentPlan).one().total_sessions == 5
    op.commit_pending_plans(ctx.user_data["report_tmp"])
    with SL() as s:
        assert (s.query(TreatmentPlan).one().total_sessions, s.query(TreatmentPlan).one().current_session) == (8, 6)
        assert s.query(TreatmentPlanChangeLog).one().reason is None


def test_multi_session_chemo_asks_session_number(SL):
    log, ctx = [], _ctx(patient_id=3)
    asyncio.run(op.start_plan_step(_Msg(log), ctx, "chemo"))
    _txt(log, ctx, "6"); _txt(log, ctx, "2")
    assert _cb(log, ctx, "oplan:mode:more") == PLAN_SESSIONS_COUNT
    assert _txt(log, ctx, "2") == TREATMENT_CHEMO_SESSION_NUMBER
    assert "chemo_sess:none" in _buttons(log[-1][1])
    assert "(من 2)" in log[-1][0]
    assert "جلستان في كل دورة" in ctx.user_data["report_tmp"]["treatment_plan_summary"]


def test_texts_and_more_sessions_count(SL):
    log, ctx = [], _ctx(patient_id=5)
    asyncio.run(op.start_plan_step(_Msg(log), ctx, "chemo"))
    assert "كم عدد الدورات المقررة للمريض؟" in log[-1][0] and "مثال: 6 دورات" in log[-1][0]
    _txt(log, ctx, "6"); _txt(log, ctx, "1")
    assert "عدد الجلسات في كل دورة؟" in log[-1][0]
    labels = [b.text for r in log[-1][1].inline_keyboard for b in r]
    assert labels[:2] == ["1️⃣ جلسة واحدة فقط", "🔢 جلستين أو أكثر (أدخل العدد)"]
    assert "oplan:mode:2" not in _buttons(log[-1][1])          # اختياران فقط
    assert _cb(log, ctx, "oplan:mode:more") == PLAN_SESSIONS_COUNT
    assert _txt(log, ctx, "1") == PLAN_SESSIONS_COUNT          # أقل من 2 ⇒ يبقى
    assert _txt(log, ctx, "4") == TREATMENT_CHEMO_SESSION_NUMBER
    assert "(من 4)" in log[-1][0]
    op.commit_pending_plans(ctx.user_data["report_tmp"])
    with SL() as s:
        assert s.query(TreatmentPlan).one().cycle_has_sessions == 4


def test_edit_sessions_per_cycle_later(SL):
    tps.create_plan(9, "chemo", "sessions", total_sessions=6, current_session=2,
                    cycle_has_sessions=2)
    log, ctx = [], _ctx(patient_id=9)
    assert asyncio.run(op.start_plan_step(_Msg(log), ctx, "chemo")) == PLAN_NEXT
    assert "جلستان في كل دورة" in log[-1][0] and "oplan:editmode" in _buttons(log[-1][1])
    assert _cb(log, ctx, "oplan:editmode") == PLAN_CHEMO_MODE
    _cb(log, ctx, "oplan:mode:more")
    assert _txt(log, ctx, "3") == PLAN_NEXT                    # يعود لشاشة الخطة
    assert "3 جلسات في كل دورة" in log[-1][0]
    _cb(log, ctx, "oplan:next")
    assert "عُدّل من: جلستان" in ctx.user_data["report_tmp"]["treatment_plan_summary"]
    op.commit_pending_plans(ctx.user_data["report_tmp"])
    with SL() as s:
        plan = s.query(TreatmentPlan).one()
        assert (plan.cycle_has_sessions, plan.current_session, plan.total_sessions) == (3, 3, 6)
        assert s.query(TreatmentPlanChangeLog).count() >= 1


def test_total_is_mandatory(SL):
    log, ctx = [], _ctx(patient_id=4)
    asyncio.run(op.start_plan_step(_Msg(log), ctx, "targeted"))
    assert "oplan:nototal" not in _buttons(log[-1][1])          # لا زر «غير محدد»
    assert _txt(log, ctx, "ابدأ") == PLAN_TOTAL                 # نص غير رقمي ⇒ يبقى
    assert _txt(log, ctx, "0") == PLAN_TOTAL


def test_back_renders_every_plan_screen(SL):
    from bot.handlers.user.user_reports_add_new_system.execute_smart_state_action import execute_smart_state_action
    ctx = _ctx(patient_id=1, _plan_key="chemo", _plan_pending={"chemo": {"total": 4, "last": 2, "plan_id": 1}})
    for st in op.PLAN_STATES:
        log = []
        q = _Q(log, "nav:back")
        res = asyncio.run(execute_smart_state_action(st, "treatment_chemo", SimpleNamespace(callback_query=q, message=None), ctx))
        assert res == st and log and "خطأ" not in log[-1][0]
