"""كل قسم في الشاشات يجد أطباءه، ومن المستشفى المختار فقط."""
import asyncio
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import bot.handlers.user.user_reports_add_new_system.doctor_handlers as dh
from db.models import Base, Department, Doctor, Hospital
from services.department_matching import is_known, matches
from shared.departments import DIRECT_DEPARTMENTS, PREDEFINED_DEPARTMENTS

ALL = [s for subs in PREDEFINED_DEPARTMENTS.values() for s in subs] + list(DIRECT_DEPARTMENTS)


def test_every_screen_department_is_mapped():
    assert [d for d in ALL if not is_known(d)] == []


@pytest.mark.parametrize("ui,yes,no", [
    ("باطنية القلب", "Interventional Cardiology", "Cardiac Surgery"),
    ("جراحة القلب", "Cardiothoracic & Vascular Surgery", "Cardiology"),
    ("جراحة المسالك البولية", "Nephrology & Urology", "Neurology"),          # neUROLOGy
    ("جراحة الأوعية الدموية", "Vascular Surgery", "Cardiovascular Medicine"),
    ("جراحة التجميل", "Plastic Surgery", "Oculoplastic & Lacrimal Surgery"),
    ("باطنية المخ والأعصاب", "Neurology, Epilepsy", "Paediatric Neurology"),
    ("أطفال - مخ وأعصاب", "Paediatric Neurology", "Neurology"),
    ("العناية المركزة", "ICU / Critical Care", "Paediatric Intensive Care"),
    ("التخدير", "Anaesthesiology", "Critical Care"),
    ("جراحة الأورام", "Surgical Oncology", "Medical Oncology"),
    ("النساء والتوليد", "Obstetrics & Gynaecology", "Paediatrics"),
    ("جراحة القلب", "جراحة القلب", "باطنية القلب"),                         # قسم محفوظ بالعربية
])
def test_department_rules(ui, yes, no):
    assert matches(ui, yes) and not matches(ui, no)


def test_step_bot_doctor_list_is_limited_to_hospital_and_department(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    SL = sessionmaker(bind=eng)
    monkeypatch.setattr(dh, "SessionLocal", SL)
    with SL() as s:
        s.add_all([Hospital(id=1, name="Fortis Hospital, BG Road Bangalore"), Hospital(id=2, name="Rela Hospital, Chennai"),
                   Department(id=1, name="Cardiology"), Department(id=2, name="Urology"),
                   Doctor(full_name="Dr. A", hospital_id=1, department_id=1),
                   Doctor(full_name="Dr. B", hospital_id=1, department_id=2),
                   Doctor(full_name="Dr. C", hospital_id=2, department_id=1),
                   Doctor(full_name="Dr. D")])
        s.commit()

    async def quiet(*a, **k):
        return SimpleNamespace(message_id=1)

    def names(hospital, department):
        ctx = SimpleNamespace(user_data={"report_tmp": {"hospital_name": hospital, "department_name": department}})
        asyncio.run(dh.render_doctor_selection(SimpleNamespace(reply_text=quiet), ctx))
        return ctx.user_data["report_tmp"].get("_doctors_list") or []

    assert names("Fortis Hospital BG Road, Bangalore", "باطنية القلب") == ["Dr. A"]
    assert names("Rela Hospital, Chennai", "باطنية القلب") == ["Dr. C"]
    assert names("Rela Hospital, Chennai", "جراحة المسالك البولية") == []
