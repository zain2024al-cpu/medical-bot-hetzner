# services/patient_exit_service.py
# ================================================
# 🚪 خروج المريض (سفر / وفاة) — نقطة واحدة تُحدِّث الأنظمة الثلاثة معاً
# ================================================
#
# قبل هذه الخدمة كان «السفر» يُسجَّل في ثلاثة أماكن لا يعرف أحدها الآخر:
#   • أرشيف الأدمن (Patient.archived_at)   ⇒ يختفي عن المترجمين فقط
#   • 🛫 المغادرين في الخدمات (ArrivalPatient.arrival_status) ⇒ سجلّ الوصول فقط
#   • «سافر» في الإقامات (ResidencyPerson.frozen_at)          ⇒ ملف الإقامة فقط
# فيكون المريض «مسافراً» في بوت و«نشطاً» في آخر.
#
# الآن: الأدمن يبدأ (قرار المستخدم 2026-12-12) ⇒ `apply_exit` يؤرشف المريض
# ومرافقيه المغادرين معه ويجمّد ملفات إقامتهم، ويتركه «⏳ بانتظار توثيق
# المغادرة» في بوت الخدمات. وعند توثيق مختص الخدمات للمغادرة يُستدعى
# `mark_documented_by_arrival_ids` فيخرج من قائمة الانتظار.
#
# ⚠️ الربط بين الأنظمة **بالاسم** (لا مفتاح مشترك بين Patient وArrivalPatient
# وResidencyPerson) — نفس أسلوب pcdel في patients_service. لذلك كل خطوة هنا
# مستقلة في try/except: فشل الإقامة لا يُلغي أرشفة المريض.

from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Optional

logger = logging.getLogger(__name__)

EXIT_TRAVELED = "traveled"
EXIT_DECEASED = "deceased"
EXIT_TYPES = (EXIT_TRAVELED, EXIT_DECEASED)

EXIT_ICON = {EXIT_TRAVELED: "✈️", EXIT_DECEASED: "🕊️"}
EXIT_LABEL = {EXIT_TRAVELED: "سافر", EXIT_DECEASED: "توفي"}


def _clean(name) -> str:
    return " ".join(str(name or "").split())


def get_patient_companions(patient_id: int) -> list[str]:
    """أسماء مرافقي المريض: من سجلّ المرضى أولاً، ثم من جدول الوصول احتياطاً."""
    from db.session import SessionLocal
    from db.models import Patient, ArrivalPatient, ArrivalCompanion

    names: list[str] = []
    try:
        with SessionLocal() as s:
            p = s.query(Patient).filter_by(id=patient_id).first()
            if not p:
                return []
            rows = (s.query(Patient).filter(Patient.companion_of_id == patient_id)
                    .order_by(Patient.id.asc()).all())
            names = [_clean(r.full_name) for r in rows if _clean(r.full_name)]
            if not names and p.full_name:
                arr = (s.query(ArrivalPatient)
                       .filter(ArrivalPatient.name == p.full_name)
                       .order_by(ArrivalPatient.id.desc()).first())
                if arr:
                    comps = (s.query(ArrivalCompanion)
                             .filter(ArrivalCompanion.patient_id == arr.id)
                             .order_by(ArrivalCompanion.id.asc()).all())
                    names = [_clean(c.name) for c in comps if _clean(c.name)]
    except Exception as exc:
        logger.error(f"[exit] فشل جلب المرافقين id={patient_id}: {exc}", exc_info=True)
    # إزالة التكرار مع الحفاظ على الترتيب
    seen, out = set(), []
    for n in names:
        if n not in seen:
            seen.add(n)
            out.append(n)
    return out


def _residency_people(session, patient_name: str):
    """(الجذر، أبناؤه) في الإقامة لاسم المريض — أو (None, [])."""
    from db.models import ResidencyPerson
    root = (session.query(ResidencyPerson)
            .filter(ResidencyPerson.name == patient_name,
                    ResidencyPerson.parent_id.is_(None))
            .order_by(ResidencyPerson.id.desc()).first())
    if not root:
        return None, []
    kids = session.query(ResidencyPerson).filter(ResidencyPerson.parent_id == root.id).all()
    return root, kids


def apply_exit(patient_id: int, exit_type: str, exit_date: str,
               companions: list[str], note: str = "",
               by_id: Optional[int] = None, by_name: str = "") -> Optional[dict]:
    """يسجّل خروج المريض في الأنظمة الثلاثة. يُرجِع ملخّصاً أو None عند الفشل.

    companions: أسماء المرافقين الذين **غادروا معه** (الباقون يبقون نشطين).
    """
    if exit_type not in EXIT_TYPES:
        raise ValueError(f"exit_type غير معروف: {exit_type!r}")

    from db.session import SessionLocal
    from db.models import Patient

    companions = [_clean(c) for c in (companions or []) if _clean(c)]
    now = datetime.utcnow()
    try:
        with SessionLocal() as s:
            p = s.query(Patient).filter_by(id=patient_id).first()
            if not p:
                return None
            name = _clean(p.full_name)
            p.archived_at = now
            p.exit_type = exit_type
            p.exit_date = exit_date
            p.exit_note = (note or "").strip() or None
            p.exit_by = by_id
            p.exit_by_name = by_name or None
            p.exit_companions = json.dumps(companions, ensure_ascii=False)
            p.exit_documented_at = None
            if companions:
                (s.query(Patient)
                 .filter(Patient.companion_of_id == patient_id,
                         Patient.full_name.in_(companions))
                 .update({"archived_at": now}, synchronize_session=False))
            s.commit()
    except Exception as exc:
        logger.error(f"[exit] فشل تسجيل الخروج id={patient_id}: {exc}", exc_info=True)
        return None

    frozen = 0
    try:
        from modules.residency.models import freeze_person
        with SessionLocal() as s:
            root, kids = _residency_people(s, name)
            ids = ([root.id] if root else []) + [k.id for k in kids if _clean(k.name) in companions]
        frozen = sum(1 for pid in ids if freeze_person(pid, by_id))
    except Exception as exc:
        logger.error(f"[exit] فشل تجميد الإقامة لـ {name!r}: {exc}", exc_info=True)

    logger.info(f"[exit] {exit_type} id={patient_id} name={name!r} "
                f"companions={len(companions)} residency_frozen={frozen}")
    return {"id": patient_id, "name": name, "exit_type": exit_type,
            "exit_date": exit_date, "companions": companions,
            "note": (note or "").strip(), "residency_frozen": frozen}


def revert_exit(patient_id: int, by_id: Optional[int] = None) -> Optional[str]:
    """↩️ عاد المريض: يُرجعه نشطاً في الأنظمة الثلاثة. يُرجِع الاسم أو None."""
    from db.session import SessionLocal
    from db.models import Patient, ArrivalPatient

    try:
        with SessionLocal() as s:
            p = s.query(Patient).filter_by(id=patient_id).first()
            if not p:
                return None
            name = _clean(p.full_name)
            try:
                comps = json.loads(p.exit_companions or "[]")
            except Exception:
                comps = []
            was_documented = p.exit_documented_at is not None
            p.archived_at = None
            for col in ("exit_type", "exit_date", "exit_note", "exit_by",
                        "exit_by_name", "exit_companions", "exit_documented_at"):
                setattr(p, col, None)
            if comps:
                (s.query(Patient)
                 .filter(Patient.companion_of_id == patient_id,
                         Patient.full_name.in_(comps))
                 .update({"archived_at": None}, synchronize_session=False))
            if was_documented:
                arr = (s.query(ArrivalPatient)
                       .filter(ArrivalPatient.name == p.full_name,
                               ArrivalPatient.arrival_status == "departed")
                       .order_by(ArrivalPatient.id.desc()).first())
                if arr:
                    arr.arrival_status = "active"
            s.commit()
    except Exception as exc:
        logger.error(f"[exit] فشل الإرجاع id={patient_id}: {exc}", exc_info=True)
        return None

    try:
        from modules.residency.models import unfreeze_person
        with SessionLocal() as s:
            root, kids = _residency_people(s, name)
            ids = ([root.id] if root else []) + [k.id for k in kids if _clean(k.name) in comps]
        for pid in ids:
            unfreeze_person(pid, by_id)
    except Exception as exc:
        logger.error(f"[exit] فشل إلغاء تجميد الإقامة لـ {name!r}: {exc}", exc_info=True)

    logger.info(f"[exit] ↩️ عاد id={patient_id} name={name!r}")
    return name


def _active_arrival_id(session, name: str) -> Optional[int]:
    from db.models import ArrivalPatient
    from sqlalchemy import or_
    arr = (session.query(ArrivalPatient)
           .filter(ArrivalPatient.name == name,
                   or_(ArrivalPatient.arrival_status == "active",
                       ArrivalPatient.arrival_status.is_(None)))
           .order_by(ArrivalPatient.id.desc()).first())
    return arr.id if arr else None


def pending_documentation() -> list[dict]:
    """من سجّل الأدمن خروجهم ولم يوثّق بوت الخدمات مغادرتهم بعد — الأقدم أولاً."""
    from db.session import SessionLocal
    from db.models import Patient
    out: list[dict] = []
    try:
        with SessionLocal() as s:
            rows = (s.query(Patient)
                    .filter(Patient.exit_type.isnot(None),
                            Patient.archived_at.isnot(None),
                            Patient.exit_documented_at.is_(None))
                    .order_by(Patient.archived_at.asc()).all())
            for p in rows:
                try:
                    comps = json.loads(p.exit_companions or "[]")
                except Exception:
                    comps = []
                out.append({
                    "id": p.id, "name": _clean(p.full_name),
                    "exit_type": p.exit_type, "exit_date": p.exit_date or "",
                    "companions": comps, "note": p.exit_note or "",
                    "arrival_id": _active_arrival_id(s, p.full_name),
                })
    except Exception as exc:
        logger.error(f"[exit] فشل جلب قائمة الانتظار: {exc}", exc_info=True)
    return out


def get_exit(patient_id: int) -> Optional[dict]:
    for item in pending_documentation():
        if item["id"] == patient_id:
            return item
    return None


def mark_documented(patient_id: int) -> None:
    from db.session import SessionLocal
    from db.models import Patient
    try:
        with SessionLocal() as s:
            p = s.query(Patient).filter_by(id=patient_id).first()
            if p and p.exit_type and p.exit_documented_at is None:
                p.exit_documented_at = datetime.utcnow()
                s.commit()
    except Exception as exc:
        logger.error(f"[exit] فشل تعليم التوثيق id={patient_id}: {exc}", exc_info=True)


def mark_documented_by_arrival_ids(arrival_ids: list[int]) -> int:
    """بعد حفظ تقرير مغادرة في الخدمات: من كان منهم بانتظار التوثيق يخرج منها."""
    if not arrival_ids:
        return 0
    from db.session import SessionLocal
    from db.models import Patient, ArrivalPatient
    n = 0
    try:
        with SessionLocal() as s:
            names = [a.name for a in s.query(ArrivalPatient)
                     .filter(ArrivalPatient.id.in_(arrival_ids)).all() if a.name]
            if not names:
                return 0
            rows = (s.query(Patient)
                    .filter(Patient.full_name.in_(names),
                            Patient.exit_type.isnot(None),
                            Patient.exit_documented_at.is_(None)).all())
            for p in rows:
                p.exit_documented_at = datetime.utcnow()
                n += 1
            s.commit()
    except Exception as exc:
        logger.error(f"[exit] فشل تعليم التوثيق للوصول {arrival_ids}: {exc}", exc_info=True)
    return n
