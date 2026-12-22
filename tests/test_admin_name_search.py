"""🔍 بحث بالاسم في قوائم الأدمن: نتائج بنفس أزرار القائمة الأصلية."""
import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from telegram.ext import ApplicationHandlerStop

import db.session as dbs
from db.models import Base, Patient, Report, User
from bot.handlers.admin import admin_name_search as ns


@pytest.fixture
def SL(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    SL = sessionmaker(bind=eng)
    monkeypatch.setattr(dbs, "SessionLocal", SL)
    with SL() as s:
        s.add(Patient(id=1, full_name="محمد أحمد علي"))
        s.add(Patient(id=2, full_name="سالم عبدالله"))
        s.add(Patient(id=3, full_name="محمد صالح", archived_at=datetime.utcnow(), exit_type="traveled"))
        s.add(User(id=10, tg_user_id=501, full_name="Edress", is_approved=True))
        s.add(User(id=11, tg_user_id=502, full_name="ياسر", is_approved=False))
        d = datetime(2026, 12, 20, 11)
        s.add(Report(id=70, patient_name="محمد أحمد علي", medical_action="متابعة", translator_name="ياسر",
                     report_date=d, created_at=d))
        s.add(Report(id=71, patient_name="سالم عبدالله", medical_action="طوارئ", report_date=d, created_at=d))
        s.commit()
    monkeypatch.setattr("bot.shared_auth.is_admin", lambda uid: True)
    return SL


def _cbs(kb):
    return [b.callback_data for r in kb.inline_keyboard for b in r]


def _ctx():
    return SimpleNamespace(user_data={})


def test_patient_lists_use_original_callbacks(SL):
    ctx = _ctx()
    _t, kb = ns.build_results(ctx, "pedit", "", "احمد")       # أ ⇐ ا
    assert "edit_patient:1" in _cbs(kb) and "edit_patient:2" not in _cbs(kb)
    assert ctx.user_data["patient_names_cache"][1] == "محمد أحمد علي"
    _t, kb = ns.build_results(ctx, "pexit", "", "محمد")        # النشطون فقط
    assert "pex:start:1:0" in _cbs(kb) and not any(c.startswith("pex:start:3") for c in _cbs(kb))
    _t, kb = ns.build_results(ctx, "parch", "", "محمد")        # المسافرون فقط
    assert _cbs(kb)[0] == "pex:undoask:3:0"
    text, kb = ns.build_results(ctx, "pview", "", "سالم")
    assert "سالم عبدالله" in text and _cbs(kb)[-1] == "view_patient_names"
    text, _kb = ns.build_results(ctx, "pedit", "", "زززز")
    assert "لا توجد نتائج" in text


def test_users_and_translators(SL, monkeypatch):
    ctx = _ctx()
    _t, kb = ns.build_results(ctx, "users", "all", "edress")
    assert "aum:user:10" in _cbs(kb) and "aum:user:11" not in _cbs(kb)
    _t, kb = ns.build_results(ctx, "users", "approved", "ياسر")
    assert "aum:user:11" not in _cbs(kb)
    _t, kb = ns.build_results(ctx, "perm", "", "502")
    assert not any(c.startswith("amod:list:502") for c in _cbs(kb))   # غير معتمد
    monkeypatch.setattr("bot.handlers.admin.admin_translators_management.get_translator_names_from_file",
                        lambda: ["زيد", "ادريس", "علي"])
    _t, kb = ns.build_results(ctx, "tdel", "", "إدريس")
    # الفهرس في القائمة المرتبة نفسها التي يقرأها معالج الحذف
    names = ctx.user_data["delete_translator_names_list"]
    i = int(_cbs(kb)[0].split(":")[1])
    assert names[i] == "ادريس" and _cbs(kb)[0].startswith("confirm_delete_trans:")
    _t, kb = ns.build_results(ctx, "tedit", "", "علي")
    assert ctx.user_data["edit_translator_names_list"][int(_cbs(kb)[0].split(":")[1])] == "علي"


def test_delete_reports_search_in_selected_period(SL):
    ctx = _ctx()
    ctx.user_data["delete_reports"] = {"year": 2026, "month": 12, "day": 20}
    text, kb = ns.build_results(ctx, "delrep", "", "ياسر")      # بالمترجم أيضاً
    assert "delrep:delete:70" in _cbs(kb) and "delrep:delete:71" not in _cbs(kb)
    assert _cbs(kb)[-1] == "delrep:back_to_list"
    ctx.user_data["delete_reports"] = {"year": 2026, "month": 11, "day": 0}
    text, _kb = ns.build_results(ctx, "delrep", "", "محمد")
    assert "لا توجد نتائج" in text


class _Q:
    def __init__(self, data):
        self.data, self.edits = data, []

    async def answer(self, *a, **k):
        pass

    async def edit_message_text(self, text, reply_markup=None, **k):
        self.edits.append((text, reply_markup))


class _M:
    def __init__(self, text):
        self.text, self.replies = text, []

    async def reply_text(self, text, reply_markup=None, **k):
        self.replies.append((text, reply_markup))


def _run(coro):
    try:
        asyncio.run(coro)
        return False
    except ApplicationHandlerStop:
        return True


def test_flow_button_then_text_and_cancellation(SL):
    ctx = _ctx()
    user = SimpleNamespace(id=1)
    q = _Q("asrch:pedit:")
    assert _run(ns.on_search_button(SimpleNamespace(callback_query=q, effective_user=user), ctx))
    assert "اكتب" in q.edits[-1][0]
    m = _M("سالم")
    assert _run(ns.on_text(SimpleNamespace(message=m, effective_user=user), ctx))
    assert "edit_patient:2" in _cbs(m.replies[-1][1])
    assert "_asrch" not in ctx.user_data                         # بحث واحد لكل ضغطة

    # زر آخر ⇒ يُلغى الانتظار، والنص لا يُخطف
    _run(ns.on_search_button(SimpleNamespace(callback_query=_Q("asrch:pedit:"), effective_user=user), ctx))
    asyncio.run(ns.clear_on_other_button(SimpleNamespace(callback_query=_Q("manage_patients")), ctx))
    m2 = _M("نص لخطوة أخرى")
    assert not _run(ns.on_text(SimpleNamespace(message=m2, effective_user=user), ctx)) and not m2.replies

    # زر قائمة ⇒ يمرّ لمعالجه
    _run(ns.on_search_button(SimpleNamespace(callback_query=_Q("asrch:pedit:"), effective_user=user), ctx))
    m3 = _M("🗑️ حذف التقارير")
    assert not _run(ns.on_text(SimpleNamespace(message=m3, effective_user=user), ctx)) and not m3.replies


def test_lists_show_search_button(SL, monkeypatch):
    import bot.handlers.admin.admin_users_management as um
    import bot.handlers.admin.admin_schedule_management as sm
    monkeypatch.setattr(um, "_resolve_translator_directory_name", lambda tg: None)
    users = [SimpleNamespace(id=i, tg_user_id=i, full_name=f"u{i}", is_approved=True, is_suspended=False)
             for i in range(10)]
    assert "asrch:users:all" in _cbs(um._list_kb("all", 0, 3, users))
    q = _Q("parch:pick:0")
    asyncio.run(sm._render_archive_pick(q, 0))
    assert "asrch:pexit:" in _cbs(q.edits[-1][1])
    monkeypatch.setattr("bot.handlers.admin.decorators.is_admin", lambda uid: True, raising=False)
    q = _Q("edit_patient_name")
    fn = getattr(sm.handle_edit_patient_name, "__wrapped__", sm.handle_edit_patient_name)
    asyncio.run(fn(SimpleNamespace(callback_query=q, effective_user=SimpleNamespace(id=1)), _ctx()))
    assert _cbs(q.edits[-1][1])[0] == "asrch:pedit:"


def test_comprehensive_report_tier_search():
    from bot.handlers.admin import admin_comprehensive_report as cr
    filt = cr._new_filters()
    filt["_options"] = [{"name": f"Hospital {i}", "count": i} for i in range(12)] + \
                       [{"name": "Apollo Chennai", "count": 5}]
    filt["hospitals"] = ["Apollo Chennai"]
    filt["hospitals_all"] = False
    kb = cr._tier_kb("hospitals", filt, 0)
    assert "asrch:comp:hospitals" in _cbs(kb)
    ctx = SimpleNamespace(user_data={cr._KEY: filt})
    _t, kb = ns.build_results(ctx, "comp", "hospitals", "apollo")
    assert _cbs(kb)[0] == "cr:hsel:toggle:12"
    assert kb.inline_keyboard[0][0].text.startswith("✅")
    assert _cbs(kb)[-1] == "cr:hsel:page:0"
    # صفحة واحدة ⇒ لا حاجة لزر البحث
    filt["_options"] = filt["_options"][:3]
    assert "asrch:comp:hospitals" not in _cbs(cr._tier_kb("hospitals", filt, 0))
