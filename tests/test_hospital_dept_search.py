"""🔍 بحث المستشفيات/الأقسام + ⭐ ترتيب المستشفيات الشخصي لكل مترجم."""
import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import db.session as dbs
from db.models import Base, Hospital, Report
from bot.handlers.user.user_reports_add_new_system import (
    department_handlers as dh, hospital_handlers as hh, selection_search_inline as ssi,
)
from bot.handlers.user.user_reports_add_new_system.states import (
    STATE_SELECT_DEPARTMENT, STATE_SELECT_DOCTOR, R_SUBDEPARTMENT,
)

ME, OTHER = 111, 222


@pytest.fixture
def SL(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    SL = sessionmaker(bind=eng)
    monkeypatch.setattr(dbs, "SessionLocal", SL)
    with SL() as s:
        for n in ["Apollo Hospital", "Manipal Hospital", "Fortis Hospital", "Aster CMI"]:
            s.add(Hospital(name=n))
        now = datetime.utcnow()
        # الأكثر عموماً: Apollo (30 تقريراً من مترجم آخر)
        for i in range(30):
            s.add(Report(hospital_name="Apollo Hospital", submitted_by_user_id=OTHER,
                         report_date=now, created_at=now))
        # عادتي: Fortis على 5 أيام مختلفة، Aster يوم واحد بـ 6 تقارير
        for d in range(5):
            t = now - timedelta(days=d)
            s.add(Report(hospital_name="Fortis Hospital", submitted_by_user_id=ME,
                         report_date=t, created_at=t))
        for _ in range(6):
            s.add(Report(hospital_name="Aster CMI", submitted_by_user_id=ME,
                         report_date=now, created_at=now))
        # قديم جداً (خارج النافذة) لا يُحسب
        old = now - timedelta(days=200)
        for d in range(10):
            s.add(Report(hospital_name="Manipal Hospital", submitted_by_user_id=ME,
                         report_date=old - timedelta(days=d), created_at=old - timedelta(days=d)))
        s.commit()
    return SL


def test_personal_order_by_daily_habit(SL):
    assert hh.personal_hospital_ranking(ME) == ["fortis hospital", "aster cmi"]
    mine = hh.get_hospitals_list(None, tg_id=ME)
    assert mine[:2] == ["Fortis Hospital", "Aster CMI"]
    # مترجم بلا سجل ⇒ الترتيب العام كما كان
    assert hh.get_hospitals_list(None, tg_id=999)[0] == "Apollo Hospital"
    assert hh.get_hospitals_list(None)[0] == "Apollo Hospital"


def test_keyboard_has_star_and_search_button(SL):
    ctx = SimpleNamespace(user_data={}, _user_id=ME)
    text, kb, _ = hh._build_hospitals_keyboard(0, "", ctx)
    labels = [b.text for r in kb.inline_keyboard for b in r]
    assert labels[0] == "⭐ Fortis Hospital"
    search = [b for r in kb.inline_keyboard for b in r if b.text == "🔍 بحث عن مستشفى"][0]
    assert search.switch_inline_query_current_chat == f"{ssi.HOSPITAL_PREFIX} "
    assert "مستشفياتك المعتادة" in text


def test_matches_normalizes_arabic_and_word_order():
    assert ssi.matches("طب وجراحة العيون", "جراحه عيون")
    assert ssi.matches("الأمراض الجلدية", "امراض")
    assert ssi.matches("Manipal Hospital - Old Airport Road", "airport manipal")
    assert not ssi.matches("Apollo", "fortis")


def test_route_query():
    assert ssi.route_query("مستشفى: apo") == ("hospital", "apo")
    assert ssi.route_query("قسم:") == ("department", "")
    assert ssi.route_query("محمد") == (None, None)


def test_department_results_include_subspecialties():
    titles = [r.title for r in ssi.department_results("عظام")]
    assert any("جراحة العظام" in t for t in titles)


class _Msg:
    def __init__(self, text):
        self.text = text
        self.chat = SimpleNamespace(id=ME)
        self.replies = []

    async def delete(self):
        pass

    async def reply_text(self, text, reply_markup=None, **k):
        self.replies.append((text, reply_markup))


def _send(handler, text, user_data):
    m = _Msg(text)
    upd = SimpleNamespace(message=m, effective_user=SimpleNamespace(id=ME))
    ctx = SimpleNamespace(user_data=user_data, _user_id=ME)
    return asyncio.run(handler(upd, ctx)), m, ctx


def test_inline_pick_hospital_moves_to_departments(SL):
    st, m, ctx = _send(hh.handle_hospital_search, f"{ssi.HOSPITAL_SELECTED}Aster CMI", {"report_tmp": {}})
    assert st == STATE_SELECT_DEPARTMENT
    assert ctx.user_data["report_tmp"]["hospital_name"] == "Aster CMI"


def test_inline_pick_unknown_hospital_is_rejected(SL):
    st, m, ctx = _send(hh.handle_hospital_search, f"{ssi.HOSPITAL_SELECTED}Fake", {"report_tmp": {}})
    assert "hospital_name" not in ctx.user_data["report_tmp"]


def test_typed_text_filters_hospitals(SL):
    st, m, ctx = _send(hh.handle_hospital_search, "fort", {"report_tmp": {}})
    labels = [b.text for r in m.replies[-1][1].inline_keyboard for b in r]
    assert "⭐ Fortis Hospital" in labels and not any("Apollo" in l for l in labels)


def test_inline_pick_subspecialty_goes_to_doctor(monkeypatch):
    async def _noop(*a, **k):
        pass
    import bot.handlers.user.user_reports_add_new_system.doctor_handlers as doc
    monkeypatch.setattr(doc, "show_doctor_input", _noop)
    st, m, ctx = _send(dh.handle_department_search, f"{ssi.DEPT_SELECTED}جراحة العظام", {"report_tmp": {}})
    rt = ctx.user_data["report_tmp"]
    assert st == STATE_SELECT_DOCTOR
    assert rt["department_name"] == "جراحة العظام" and rt["main_department"] == "الجراحة"


def test_inline_pick_main_department_asks_subspecialty(monkeypatch):
    async def _noop(*a, **k):
        pass
    monkeypatch.setattr(dh, "show_subdepartment_options", _noop)
    st, m, ctx = _send(dh.handle_department_search, f"{ssi.DEPT_SELECTED}الجراحة", {"report_tmp": {}})
    assert st == R_SUBDEPARTMENT


def test_department_keyboard_search_matches_children():
    ctx = SimpleNamespace(user_data={})
    _, kb, _ = dh._build_departments_keyboard(0, "عظام", ctx)
    labels = [b.text for r in kb.inline_keyboard for b in r]
    assert any("الجراحة" in l for l in labels)
    assert "📋 كل الأقسام" in labels
