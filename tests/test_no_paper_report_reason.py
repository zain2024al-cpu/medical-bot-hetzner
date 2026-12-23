"""سبب «لا يوجد تقرير طبي» يظهر في رسالة المجموعة من أول نشر."""
import asyncio
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import bot.handlers.user.user_reports_add_new_system.flows.shared as sh
from db.models import Base, Patient, Report
from services.broadcast_service import format_report_message

NO = {"_medical_report_step_done": True}


@pytest.mark.parametrize("gate,line", [
    ({**NO, "no_paper_report_reason": "الطبيب_مسافر"}, "❌ لا يوجد تقرير — الطبيب\\_مسافر"),
    ({**NO, "no_paper_report_reason": "لا يوجد"}, "❌ لا يوجد تقرير"),
    ({**NO, "_medical_report_pending": True}, "🟡 لم يجهز بعد"),
    ({**NO, "_medical_attachments": [{"type": "photo", "file_id": "f"}]}, "✅ يوجد تقرير طبي — تم الإرسال (1 ملف)"),
    ({}, None),                                    # نوع لا يُسأل عن التقرير الطبي
])
def test_group_message_shows_paper_report_status(monkeypatch, gate, line):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    SL = sessionmaker(bind=eng)
    monkeypatch.setattr(sh, "SessionLocal", SL)
    monkeypatch.setattr("services.pending_reports_service.add_pending_report", lambda **k: None)
    with SL() as s:
        s.add(Patient(id=1, full_name="مريض"))
        s.commit()
    sent = []

    async def broadcast(bot, data):
        sent.append(data)
        return {}

    async def quiet(*a, **k):
        return None

    monkeypatch.setattr("services.broadcast_service.broadcast_new_report", broadcast)
    query = SimpleNamespace(from_user=SimpleNamespace(id=5), edit_message_text=quiet, answer=quiet,
                            message=SimpleNamespace(reply_text=quiet))
    tmp = {"patient_id": 1, "patient_name": "مريض", "hospital_name": "H", "department_name": "D",
           "doctor_name": "Dr", "translator_name": "م", "medical_action": "استشارة جديدة",
           "current_flow": "new_consult", "complaint": "أ", "diagnosis": "ب", "decision": "ج", **gate}
    asyncio.run(sh.save_report_to_database(
        query, SimpleNamespace(user_data={"report_tmp": tmp}, bot=None), "new_consult"))
    with SL() as s:
        assert s.query(Report).count() == 1
    shown = [x for x in format_report_message(sent[0]).splitlines() if x.startswith("📎")]
    assert shown == ([f"📎 تقرير طبي: {line}"] if line else [])
