"""
تقارير الخدمات العامة (الواصلون/المغادرون) + خطوة المدينة + تاريخ المغادرة.

قاعدة SQLite في الذاكرة لكل اختبار عبر monkeypatch — لا تُمسّ قاعدة حقيقية
ولا يتسرّب التبديل لاختبارات أخرى.
"""

import asyncio
import io
from contextlib import contextmanager
from datetime import date, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import db.session as db_session
from db.models import Base


@pytest.fixture
def mem_db(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    SL = sessionmaker(autocommit=False, autoflush=False, bind=eng)

    @contextmanager
    def _get_db():
        s = SL()
        try:
            yield s
            s.commit()
        except Exception:
            s.rollback()
            raise
        finally:
            s.close()

    monkeypatch.setattr(db_session, "engine", eng)
    monkeypatch.setattr(db_session, "SessionLocal", SL)
    monkeypatch.setattr(db_session, "get_db", _get_db)
    return SL


# ───────────────────────── التواريخ ─────────────────────────

def test_period_ranges():
    from modules.general_services.reports.flow import period_range
    fri = date(2026, 12, 11)
    assert period_range("today", fri) == (fri, fri)
    assert period_range("week", fri) == (date(2026, 12, 7), fri)          # يبدأ الاثنين
    assert period_range("month", fri) == (date(2026, 12, 1), fri)
    assert period_range("lastmonth", fri) == (date(2026, 11, 1), date(2026, 11, 30))
    assert period_range("lastmonth", date(2026, 1, 15)) == (date(2025, 12, 1), date(2025, 12, 31))
    assert period_range("nonsense", fri) is None


def test_session_date_to_local():
    from modules.general_services.departures.models import session_date_to_local
    # "✅ اليوم" = utcnow بساعات ⇒ يُحوَّل لتوقيت الهند (20:00 UTC = 01:30 اليوم التالي)
    assert session_date_to_local("2026-12-10T20:00:00.123456") == datetime(2026, 12, 11)
    # التقويم = يوم محلي عند منتصف الليل ⇒ بلا إزاحة
    assert session_date_to_local("2026-12-05T00:00:00") == datetime(2026, 12, 5)
    assert session_date_to_local("garbage") is None


# ───────────────────────── البيانات والتقرير ─────────────────────────

def _seed(SL):
    from modules.general_services.arrivals.models import save_arrival_batch
    from modules.general_services.departures.models import save_departure_record
    from db.models import ArrivalPatient, DepartureRecord

    save_arrival_batch(specialist_id="", specialist_label="", created_by=1, patients=[
        {"name": "مريض بنغالور", "arrival_date": "01/12/2026", "city": "بنغالور",
         "companions": [{"name": "مرافق ١"}, {"name": "مرافق ٢"}]},
        {"name": "مريض تشناي", "arrival_date": "03/12/2026", "city": "تشناي", "companions": []},
        # بلا مدينة ولا تاريخ وصول ⇒ "غير محددة" + created_at
        {"name": "مريض قديم", "arrival_date": "", "companions": [{"name": "مرافق ٣"}]},
    ])
    with SL() as s:
        old = s.query(ArrivalPatient).filter_by(name="مريض قديم").one()
        old.created_at = datetime(2026, 12, 2, 10, 0)       # UTC ⇒ 2026-12-02 محلياً
        s.commit()
        pid = s.query(ArrivalPatient).filter_by(name="مريض بنغالور").one().id

    save_departure_record(
        arrival_patient_ids=[pid], patients_text="", hospital_id="", hospital_label="",
        images=[], notes="", specialist_id="", specialist_label="", created_by=1,
        departure_date="2026-12-20T00:00:00",
    )
    # سجل مغادرة قديم: نص حر بلا ربط ولا departure_date
    save_departure_record(
        arrival_patient_ids=[], patients_text="أ\nب", hospital_id="", hospital_label="",
        images=[], notes="", specialist_id="", specialist_label="", created_by=1,
    )
    with SL() as s:
        legacy = s.query(DepartureRecord).filter(DepartureRecord.departure_date.is_(None)).one()
        legacy.created_at = datetime(2026, 12, 21, 3, 0)
        s.commit()


def test_city_saved_and_null_when_skipped(mem_db):
    from db.models import ArrivalPatient
    _seed(mem_db)
    with mem_db() as s:
        cities = {p.name: p.city for p in s.query(ArrivalPatient)}
    assert cities == {"مريض بنغالور": "بنغالور", "مريض تشناي": "تشناي", "مريض قديم": None}


def test_departure_date_saved(mem_db):
    from db.models import DepartureRecord
    _seed(mem_db)
    with mem_db() as s:
        dates = sorted(str(r.departure_date) for r in s.query(DepartureRecord))
    assert dates == ["2026-12-20 00:00:00", "None"]


def test_collect_arrivals_counts_and_cities(mem_db):
    from services.gs_movement_report import collect_arrivals, collect_arrivals_undated
    _seed(mem_db)
    sec = collect_arrivals(date(2026, 12, 1), date(2026, 12, 31))
    # "مريض قديم" بلا تاريخ وصول ⇒ خارج أرقام الواصلين
    assert sec.total_patients == 2
    assert sec.total_companions == 2
    assert sec.daily_summary() == [
        (date(2026, 12, 1), "بنغالور", 1, 2),
        (date(2026, 12, 3), "تشناي", 1, 0),
    ]
    # ...ويظهر في القسم المستقل بيوم تسجيله
    und = collect_arrivals_undated(date(2026, 12, 1), date(2026, 12, 31))
    assert [(r.name, r.day, r.companions) for r in und.rows] == [
        ("مريض قديم", date(2026, 12, 2), ["مرافق ٣"])]
    assert und.undated and und.title == "واصلون بلا تاريخ وصول"
    # تسجيله خارج الفترة ⇒ لا يظهر
    assert collect_arrivals_undated(date(2026, 12, 3), date(2026, 12, 31)).rows == []
    # الحدود شاملة، وما خارجها لا يدخل
    assert collect_arrivals(date(2026, 12, 3), date(2026, 12, 3)).total_patients == 1
    assert collect_arrivals(date(2026, 11, 1), date(2026, 11, 30)).total_patients == 0


def test_collect_departures_inherits_city(mem_db):
    from services.gs_movement_report import collect_departures
    _seed(mem_db)
    sec = collect_departures(date(2026, 12, 1), date(2026, 12, 31))
    by_name = {r.name: r for r in sec.rows}
    # المدينة والمرافقون موروثون من سجل الوصول
    assert by_name["مريض بنغالور"].city == "بنغالور"
    assert by_name["مريض بنغالور"].companions == ["مرافق ١", "مرافق ٢"]
    assert by_name["مريض بنغالور"].day == date(2026, 12, 20)
    # السجل القديم: سطر لكل اسم، بلا مدينة، بتاريخ created_at
    assert by_name["أ"].city == "غير محددة" and by_name["أ"].day == date(2026, 12, 21)
    assert sec.total_patients == 3 and sec.total_companions == 2


def test_pdf_and_excel_build(mem_db):
    from openpyxl import load_workbook
    from services import gs_movement_report as rep
    _seed(mem_db)
    start, end = date(2026, 12, 1), date(2026, 12, 31)
    sections = rep.collect("both", start, end)

    pdf = rep.build_pdf(sections, rep.report_title("both"), start, end).getvalue()
    assert pdf.startswith(b"%PDF") and len(pdf) > 2000

    wb = load_workbook(io.BytesIO(rep.build_excel(sections, "t", start, end).getvalue()))
    assert wb.sheetnames == ["ملخص الواصلون", "أسماء الواصلون", "واصلون بلا تاريخ وصول",
                             "ملخص المغادرون", "أسماء المغادرون"]
    ws = wb["ملخص الواصلون"]
    totals = [r for r in ws.iter_rows(values_only=True) if r and r[0] == "المجموع"]
    assert totals == [("المجموع", None, 2, 2)]
    und = [r for r in wb["واصلون بلا تاريخ وصول"].iter_rows(values_only=True) if r and r[0] == 1]
    assert und == [(1, "2026-12-02", "مريض قديم", "مرافق ٣", "غير محددة")]

    # تقرير "الواصلون" وحده: قسمان، و"المغادرون" وحده: قسم واحد
    assert [x.kind for x in rep.collect("arrivals", start, end)] == ["arrivals", "arrivals_undated"]
    assert [x.kind for x in rep.collect("departures", start, end)] == ["departures"]
    # لا قسم فارغاً لمن لا يوجد بلا تاريخ في الفترة
    assert [x.kind for x in rep.collect("arrivals", date(2026, 12, 3), end)] == ["arrivals"]

    # قسم فارغ لا يُسقِط المولّدين
    empty = rep.collect("arrivals", date(2020, 1, 1), date(2020, 1, 2))
    assert rep.build_pdf(empty, "t", start, end).getvalue().startswith(b"%PDF")
    rep.build_excel(empty, "t", start, end)


def test_filename_is_safe():
    from services.gs_movement_report import build_filename
    n = build_filename("both", date(2026, 12, 1), date(2026, 12, 31), "pdf")
    assert n == "تقرير_الواصلين_والمغادرين_2026-12-01_2026-12-31.pdf"
    assert not set('\\/:*?"<>|') & set(n)


# ───────────────────────── الترحيل ─────────────────────────

def test_migration_adds_new_columns():
    """قاعدة إنتاج قديمة بلا city/departure_date ⇒ يُضافان عند الإقلاع."""
    eng = create_engine("sqlite://", poolclass=StaticPool)
    with eng.begin() as c:
        c.execute(text("CREATE TABLE gs_arrival_patients (id INTEGER PRIMARY KEY, name TEXT)"))
        c.execute(text("CREATE TABLE gs_departure_records (id INTEGER PRIMARY KEY)"))
    db_session._ensure_schema_compatibility(eng)
    with eng.connect() as c:
        ap = {r[1] for r in c.execute(text("PRAGMA table_info(gs_arrival_patients)"))}
        dr = {r[1] for r in c.execute(text("PRAGMA table_info(gs_departure_records)"))}
    assert "city" in ap
    assert "departure_date" in dr


# ───────────────────────── خطوة المدينة في التدفّق ─────────────────────────

class _FakeQuery:
    def __init__(self):
        self.edits = []
        self.message = SimpleNamespace(message_id=1, chat_id=1)

    async def edit_message_text(self, text, reply_markup=None, parse_mode=None):
        self.edits.append(text)


def _update(q, text_msg=None):
    msgs = []

    async def reply_text(t, reply_markup=None, parse_mode=None):
        msgs.append(t)

    m = SimpleNamespace(text=text_msg, message_id=2, reply_text=reply_text)
    return SimpleNamespace(callback_query=q, effective_user=SimpleNamespace(id=1),
                           effective_message=m), msgs


def _session_at(user_data, step):
    from modules.general_services.arrivals.session import ArrivalSession
    s = ArrivalSession.create(user_data)
    s.patient_count = 1
    s.init_current_patient()
    s.current_patient["name"] = "س"
    s.step = step
    s.save(user_data)
    return s


def test_city_step_buttons_and_manual_text(monkeypatch):
    from modules.general_services.arrivals import flow
    from modules.general_services.arrivals.session import (
        ArrivalSession, STEP_P_ARRIVAL_DATE, STEP_P_CITY, STEP_P_PASSPORT_EXPIRY,
    )
    monkeypatch.setattr(flow, "_is_authorized", lambda uid: True)
    ctx = SimpleNamespace(user_data={})
    run = asyncio.run

    # تاريخ الوصول ⇒ شاشة المدينة
    _session_at(ctx.user_data, STEP_P_ARRIVAL_DATE)
    q = _FakeQuery(); upd, _ = _update(q)
    run(flow._dispatch_callback_inner(upd, ctx, "cal_pick:2026:12:1", 1))
    s = ArrivalSession.load(ctx.user_data)
    assert s.step == STEP_P_CITY and "المدينة" in q.edits[-1]

    # زر تشناي ⇒ يُحفَظ ويُنتقَل لانتهاء الجواز
    run(flow._dispatch_callback_inner(upd, ctx, "p_city_city_maa", 1))
    s = ArrivalSession.load(ctx.user_data)
    assert s.current_patient["city"] == "تشناي" and s.step == STEP_P_PASSPORT_EXPIRY

    # "رجوع" من انتهاء الجواز ⇒ المدينة
    run(flow._dispatch_callback_inner(upd, ctx, "back_p_city", 1))
    assert ArrivalSession.load(ctx.user_data).step == STEP_P_CITY

    # "مدينة أخرى" ⇒ كتابة يدوية
    run(flow._dispatch_callback_inner(upd, ctx, "p_city_city_other", 1))
    assert "اكتب اسم المدينة" in q.edits[-1]
    tupd, replies = _update(None, text_msg="  ميسور  ")
    run(flow._handle_text_input(tupd, ctx))
    s = ArrivalSession.load(ctx.user_data)
    assert s.current_patient["city"] == "ميسور" and s.step == STEP_P_PASSPORT_EXPIRY

    # تخطٍّ ⇒ فراغ
    _session_at(ctx.user_data, STEP_P_CITY)
    run(flow._dispatch_callback_inner(upd, ctx, "skip_p_city", 1))
    s = ArrivalSession.load(ctx.user_data)
    assert s.current_patient["city"] == "" and s.step == STEP_P_PASSPORT_EXPIRY


def test_reports_button_admin_only(monkeypatch):
    import bot.shared_auth as auth
    from modules.general_services.views import build_gs_menu
    monkeypatch.setattr(auth, "ADMIN_IDS", [42])

    def cbs(uid):
        _, kb = build_gs_menu(uid)
        return [b.callback_data for row in kb.inline_keyboard for b in row]

    assert "gs:reports" in cbs(42)
    assert "gs:reports" not in cbs(7)
    assert "gs:reports" not in cbs(None)


def test_reports_dispatch_blocks_non_admin(monkeypatch):
    import bot.shared_auth as auth
    from modules.general_services.reports import flow as rflow
    monkeypatch.setattr(auth, "ADMIN_IDS", [42])
    monkeypatch.setattr(rflow, "is_admin", auth.is_admin)

    answers = []

    class Q(_FakeQuery):
        data = "gsr:f:pdf:both:2026-12-01:2026-12-31"
        from_user = SimpleNamespace(id=7)

        async def answer(self, text=None, show_alert=False):
            answers.append(text)

    q = Q()
    upd = SimpleNamespace(callback_query=q, effective_chat=SimpleNamespace(id=7))
    asyncio.run(rflow._dispatch(upd, SimpleNamespace(user_data={})))
    assert answers and "للأدمن" in answers[0]
    assert q.edits == []


def test_system_menu_has_services_reports_and_back_returns_there(monkeypatch):
    import bot.shared_auth as auth
    from bot.handlers.admin.admin_system_menu import _menu_kb
    from modules.general_services.reports import flow as rflow

    cbs = [b.callback_data for row in _menu_kb().inline_keyboard for b in row]
    assert "sys_menu:gs_reports" in cbs

    monkeypatch.setattr(rflow, "is_admin", lambda uid: True)
    shown = []

    class Q(_FakeQuery):
        from_user = SimpleNamespace(id=42)

        async def edit_message_text(self, text, reply_markup=None, parse_mode=None):
            shown.append([b.callback_data for row in reply_markup.inline_keyboard for b in row])

        async def answer(self, *a, **k):
            pass

    ctx = SimpleNamespace(user_data={})
    upd = SimpleNamespace(callback_query=Q())
    asyncio.run(rflow.show_reports_menu(upd, ctx, origin="sys"))
    # الأنواع الثلاثة + رجوع لإدارة النظام
    assert shown[-1] == ["gsr:k:arrivals", "gsr:k:departures", "gsr:k:both", "sys_menu:back"]

    # النوع ← الفترة ← "رجوع" ← شاشة النوع ما زالت ترجع لإدارة النظام
    upd.callback_query.data = "gsr:home"
    asyncio.run(rflow._dispatch(upd, ctx))
    assert shown[-1][-1] == "sys_menu:back"

    # من الخدمات العامة يرجع لقائمتها
    asyncio.run(rflow.show_reports_menu(upd, ctx, origin="gs"))
    assert shown[-1][-1] == "gs:main"
