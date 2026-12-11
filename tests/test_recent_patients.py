"""🕘 «آخر مرضاك» في شاشة اختيار المريض عند إضافة تقرير."""
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from db.models import Base, Patient, Report
import bot.handlers.user.user_reports_add_new_system.patient_handlers as ph


@pytest.fixture
def SL(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    SL = sessionmaker(bind=eng)
    monkeypatch.setattr(ph, "SessionLocal", SL)
    return SL


def _seed(SL):
    t0 = datetime(2026, 12, 1)
    with SL() as s:
        names = ["أحمد", "سالم", "مسافر", "مرافق", "خالد", "فهد", "ناصر", "علي"]
        ps = []
        for n in names:
            p = Patient(full_name=n, patient_type="companion" if n == "مرافق" else "general",
                        archived_at=t0 if n == "مسافر" else None)
            s.add(p); ps.append(p)
        s.flush()
        by = {p.full_name: p.id for p in ps}
        # المترجم 1 — الأحدث أولاً: علي، أحمد (مكرر)، مسافر، مرافق، سالم، خالد، فهد، ناصر
        order = ["ناصر", "فهد", "خالد", "سالم", "مرافق", "مسافر", "أحمد", "أحمد", "علي"]
        for i, n in enumerate(order):
            s.add(Report(patient_id=by[n], patient_name=n, submitted_by_user_id=1,
                         created_at=t0 + timedelta(hours=i)))
        # مترجم آخر لا يجب أن يظهر مريضه
        s.add(Report(patient_id=by["سالم"], submitted_by_user_id=2, created_at=t0 + timedelta(days=5)))
        s.commit()


def test_recent_order_dedup_visibility_limit(SL):
    _seed(SL)
    names = [n for _, n in ph.recent_patients_for(1)]
    assert names == ["علي", "أحمد", "سالم", "خالد", "فهد"]


def test_other_translator_and_empty(SL):
    _seed(SL)
    assert [n for _, n in ph.recent_patients_for(2)] == ["سالم"]
    assert ph.recent_patients_for(999) == []


def test_recent_button_is_registered():
    from telegram.ext import Application, CallbackQueryHandler, ConversationHandler
    from bot.handlers_registry import register_all_handlers
    app = Application.builder().token("1:T").build()
    register_all_handlers(app)
    hits = []
    for hs in app.handlers.values():
        for h in hs:
            if isinstance(h, ConversationHandler):
                for st in h.states.values():
                    hits += [x for x in st if isinstance(x, CallbackQueryHandler)
                             and x.pattern and x.pattern.match("patient_recent:5")]
    # STATE_SELECT_PATIENT == R_PATIENT (نفس الرقم) ⇒ حالة واحدة فعلياً
    assert len(hits) >= 1
