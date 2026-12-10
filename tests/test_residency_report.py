"""تقرير الإقامات (زر «🪪 تقرير الإقامات» في إدارة النظام)."""

import asyncio
import io
from contextlib import contextmanager
from datetime import date, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import db.session as db_session
from db.models import Base


@pytest.fixture
def mem_db(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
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


def _seed(SL):
    from db.models import ResidencyPerson as RP, ResidencyStatusLog as Log, DepartureRecord
    with SL() as s:
        a = RP(name="مريض أ", status="ACTIVE", expiry_date="2026-12-20")
        s.add(a); s.flush()
        s.add(RP(name="مرافق أ", parent_id=a.id, status="ACTIVE", expiry_date="2027-01-05"))
        s.add(RP(name="مريض ب", status="ACTIVE", expiry_date="2028-03-01"))   # بعد الـ12 شهراً
        s.add(RP(name="متأخر", status="ACTIVE", expiry_date="2026-10-01"))    # انتهى ولم يُنقَل
        s.add(RP(name="مريض ج", status="ACTIVE", expiry_date=""))             # بلا انتهاء
        s.add(RP(name="مريض د", status="EXPIRY_PENDING"))
        s.add(RP(name="مريض هـ", status="SUBMITTED"))
        i = RP(name="مريض و", status="ISSUED")
        s.add(i); s.flush()
        s.add(Log(person_id=i.id, old_status="SUBMITTED", new_status="ISSUED",
                  created_at=datetime(2026, 12, 3, 8, 0)))
        # مجمَّد (سافر) في الفترة — حالته ACTIVE لكن لا يُعدّ في النشطة
        s.add(RP(name="مسافر", status="ACTIVE", expiry_date="2026-12-25",
                 frozen_at=datetime(2026, 12, 4, 9, 0)))
        s.add(DepartureRecord(patients_text="مسافر\nآخر", departure_date=datetime(2026, 12, 4)))
        s.commit()


def test_collect(mem_db):
    from services.residency_report import collect
    _seed(mem_db)
    today = date(2026, 12, 11)
    rep = collect(date(2026, 12, 1), date(2027, 1, 31), today=today)
    c = rep.status_counts
    assert (c["ACTIVE"].patients, c["ACTIVE"].companions) == (4, 1)   # المجمَّد مستبعد
    assert (rep.expiry_from, rep.expiry_to) == (date(2026, 12, 1), date(2027, 11, 30))
    assert rep.active_overdue == 1 and rep.active_beyond == 1
    assert c["EXPIRY_PENDING"].total == 1 and c["SUBMITTED"].total == 1 and c["ISSUED"].total == 1
    assert rep.active_no_expiry == 1
    assert [(p.name, p.day) for p in rep.expiring] == [
        ("مريض أ", date(2026, 12, 20)), ("مرافق أ", date(2027, 1, 5))]
    assert rep.expiring[1].family == "مريض أ" and rep.expiring[1].kind == "مرافق"
    assert rep.expiring_by_month() == [("ديسمبر 2026", 1, 0), ("يناير 2027", 0, 1)]
    assert [(p.name, p.day) for p in rep.issued_in_period] == [("مريض و", date(2026, 12, 3))]
    assert [p.name for p in rep.frozen_in_period] == ["مسافر"]
    assert rep.frozen_total.total == 1
    assert rep.departures_in_period == 2 and not rep.frozen_matches_departures

    # فترة قديمة: التمديدات والإلغاء فارغان، لكن شهور الانتهاء **لا تتبع الفترة**
    rep2 = collect(date(2025, 1, 1), date(2025, 1, 31), today=today)
    assert rep2.frozen_in_period == [] and rep2.issued_in_period == []
    assert [p.name for p in rep2.expiring] == ["مريض أ", "مرافق أ"]
    assert rep2.status_counts["ACTIVE"].total == 5                       # اللقطة لا تتأثر


def test_pdf_and_excel(mem_db):
    from openpyxl import load_workbook
    from services import residency_report as rr
    _seed(mem_db)
    rep = rr.collect(date(2026, 12, 1), date(2027, 1, 31), today=date(2026, 12, 11))
    assert rr.build_pdf(rep).getvalue().startswith(b"%PDF")
    wb = load_workbook(io.BytesIO(rr.build_excel(rep).getvalue()))
    assert wb.sheetnames == ["الملخص", "تنتهي خلال 12 شهرا", "تمديدات موثقة", "الملغاة (سافروا)"]
    vals = [r for r in wb["الملخص"].iter_rows(values_only=True)]
    assert ("حالات الإقامة النشطة (إقامات سارية)", 4, 1, 5) in vals
    assert ("نشطة انتهى تاريخها ولم تُنقَل", None, None, 1) in vals
    assert "بغضّ النظر عن الفترة" in rr._expiry_note(rep)
    # تقرير فارغ لا يُسقط المولّدين
    empty = rr.collect(date(2020, 1, 1), date(2020, 1, 2), today=date(2020, 1, 1))
    rr.build_pdf(empty); rr.build_excel(empty)


def test_period_range():
    from modules.residency.report_flow import period_range
    t = date(2026, 12, 11)
    assert period_range("month", t) == (date(2026, 12, 1), date(2026, 12, 31))
    assert period_range("next", t) == (date(2027, 1, 1), date(2027, 1, 31))
    assert period_range("next3", t) == (date(2026, 12, 1), date(2027, 2, 28))
    assert period_range("lastmonth", t) == (date(2026, 11, 1), date(2026, 11, 30))
    assert period_range("year", t) == (date(2026, 1, 1), date(2026, 12, 31))
    assert period_range("x", t) is None


def test_menu_button_and_admin_guard(monkeypatch):
    from bot.handlers.admin.admin_system_menu import _menu_kb
    from modules.residency import report_flow as rf
    assert "sys_menu:res_report" in [b.callback_data for r in _menu_kb().inline_keyboard for b in r]

    monkeypatch.setattr(rf, "is_admin", lambda uid: uid == 42)
    answers, edits = [], []

    class Q:
        message = None
        def __init__(self, uid, data):
            self.from_user = SimpleNamespace(id=uid); self.data = data
        async def answer(self, text=None, show_alert=False):
            answers.append(text)
        async def edit_message_text(self, text, reply_markup=None, parse_mode=None):
            edits.append([b.callback_data for r in reply_markup.inline_keyboard for b in r])

    ctx = SimpleNamespace(user_data={})
    asyncio.run(rf._dispatch(SimpleNamespace(callback_query=Q(7, "rnrep:f:pdf:2026-12-01:2026-12-31")), ctx))
    assert "للأدمن" in answers[-1] and edits == []

    asyncio.run(rf._dispatch(SimpleNamespace(callback_query=Q(42, "rnrep:home")), ctx))
    assert edits[-1][-1] == "sys_menu:back" and "rnrep:custom" in edits[-1]
    # تقويم مخصّص: البداية ثم النهاية (بترتيب معكوس) ⇒ شاشة الصيغة
    asyncio.run(rf._dispatch(SimpleNamespace(callback_query=Q(42, "rnrep:cal_pick:2026:12:20")), ctx))
    asyncio.run(rf._dispatch(SimpleNamespace(callback_query=Q(42, "rnrep:cal_pick:2026:12:5")), ctx))
    assert edits[-1][0] == "rnrep:f:pdf:2026-12-05:2026-12-20"
