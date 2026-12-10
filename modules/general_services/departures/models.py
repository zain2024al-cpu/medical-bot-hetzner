# modules/general_services/departures/models.py

import json
import logging
from dataclasses import dataclass

logger = logging.getLogger(__name__)


def session_date_to_local(iso_value: str):
    """
    يحوّل تاريخ جلسة الخدمات العامة (`session.created_at`) إلى **يوم محلي**
    (بتوقيت الهند) كـdatetime عند منتصف الليل.

    ⚠️ القيمة تأتي بصيغتين مختلفتين من نفس الحقل:
      • "✅ اليوم"  → `datetime.utcnow().isoformat()` — وقت UTC فعلي بساعات
        ودقائق، فيُحوَّل لتوقيت الهند أولاً (UTC+5:30) وإلا سقطت مغادرة
        ما بعد منتصف الليل محلياً على اليوم السابق.
      • التقويم/الكتابة → `datetime(y, m, d).isoformat()` — يوم محلي أصلاً
        (الساعة 00:00 بالضبط)، فلا يُزاح.
    يُرجع None إن تعذّر التحليل (لا يُسقِط الحفظ).
    """
    from datetime import datetime, timedelta
    try:
        dt = datetime.fromisoformat(str(iso_value))
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is not None:
        dt = dt.replace(tzinfo=None)
    if (dt.hour, dt.minute, dt.second, dt.microsecond) != (0, 0, 0, 0):
        dt = dt + timedelta(hours=5, minutes=30)
    return datetime(dt.year, dt.month, dt.day)


@dataclass
class SavedDepartureRecord:
    record_id:        int
    hospital_label:   str
    specialist_label: str
    image_count:      int


def save_departure_record(
    *,
    arrival_patient_ids: list[int],
    patients_text:       str,
    hospital_id:         str,
    hospital_label:      str,
    images:              list[dict],
    notes:               str,
    specialist_id:       str,
    specialist_label:    str,
    created_by:          int | None,
    departure_date:      str | None = None,   # session.created_at (اليوم/التقويم)
) -> SavedDepartureRecord:
    from db.session import get_db
    from db.models import DepartureRecord

    image_file_ids = [d.get("file_id", "") for d in images]

    with get_db() as db:
        record = DepartureRecord(
            arrival_patient_ids= json.dumps(arrival_patient_ids, ensure_ascii=False),
            patients_text=       patients_text or "",
            hospital_id=         hospital_id,
            hospital_label=      hospital_label,
            image_file_ids=      json.dumps(image_file_ids, ensure_ascii=False),
            image_count=         len(images),
            notes=               notes or "",
            specialist_id=       specialist_id,
            specialist_label=    specialist_label,
            created_by=          created_by,
            departure_date=      session_date_to_local(departure_date) if departure_date else None,
        )
        db.add(record)
        db.flush()
        record_id = record.id

    logger.info(
        f"[departures] saved record id={record_id}"
        f"  hospital={hospital_label!r}  specialist={specialist_label!r}"
        f"  patients={len(arrival_patient_ids)}  images={len(images)}"
    )
    return SavedDepartureRecord(
        record_id=        record_id,
        hospital_label=   hospital_label,
        specialist_label= specialist_label,
        image_count=      len(images),
    )
