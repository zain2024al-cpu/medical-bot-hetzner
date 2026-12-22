"""وصف نماذج أنواع الإجراء في الـ Mini App — مصدر واحد للواجهة وللتحقق.

كل حقل: key (مفتاح report_tmp نفسه الذي تكتبه مسارات المحادثة)، label،
type ∈ text | textarea | choice | datetime، required، options (للاختيار)،
show_if (يظهر فقط إذا كان للحقل المذكور قيمة).

المرحلة 1: استشارة جديدة، مراجعة / عودة دورية، تأجيل موعد، حجز موعد.
بقية الأنواع تُضاف هنا بنفس الصيغة في المرحلة 2.
"""
from __future__ import annotations

from bot.handlers.user.user_reports_add_new_system.flows.app_reschedule import (
    BOOKING_ACTION, RESCHEDULE_ACTION, RESCHEDULE_CAUSES, cause_text,
)

# موعد العودة وسببه إلزاميان — كمسار المحادثة (سبب العودة ≥ 3 أحرف)
_FOLLOWUP = {"key": "followup", "label": "📅 موعد العودة", "type": "datetime", "required": True}
_FOLLOWUP_REASON = {"key": "followup_reason", "label": "✍️ سبب العودة", "type": "text",
                    "required": True, "min": 3}

ACTIONS: dict[str, dict] = {
    "new_consult": {
        "label": "استشارة جديدة", "flow": "new_consult", "medical_action": "استشارة جديدة",
        "gate": True,
        "fields": [
            {"key": "complaint", "label": "💬 شكوى المريض", "type": "textarea", "required": True},
            {"key": "diagnosis", "label": "🔬 التشخيص الطبي", "type": "textarea", "required": True},
            {"key": "decision", "label": "📝 قرار الطبيب", "type": "textarea", "required": True},
            {"key": "tests", "label": "🧪 الفحوصات والأشعة", "type": "textarea", "required": False},
            _FOLLOWUP, _FOLLOWUP_REASON,
        ],
    },
    "periodic_followup": {
        "label": "مراجعة / عودة دورية", "flow": "periodic_followup",
        "medical_action": "مراجعة / عودة دورية", "gate": True,
        "fields": [
            {"key": "complaint", "label": "💬 شكوى المريض", "type": "textarea", "required": True},
            {"key": "diagnosis", "label": "🔬 التشخيص الطبي", "type": "textarea", "required": True},
            {"key": "decision", "label": "📝 قرار الطبيب", "type": "textarea", "required": True},
            _FOLLOWUP, _FOLLOWUP_REASON,
        ],
    },
    "appointment_reschedule": {
        "label": "تأجيل موعد", "flow": "appointment_reschedule",
        "medical_action": RESCHEDULE_ACTION, "gate": False,
        "fields": [
            {"key": "cause", "label": "❓ سبب التأجيل", "type": "choice", "required": True,
             "options": [{"value": k, "label": lbl} for k, lbl in RESCHEDULE_CAUSES]},
            {"key": "cause_details", "label": "📝 تفاصيل إضافية", "type": "text", "required": False},
            {"key": "followup", "label": "📅 موعد العودة الجديد", "type": "datetime", "required": True},
            _FOLLOWUP_REASON,
        ],
    },
    "appointment_booking": {
        "label": "حجز موعد", "flow": "appointment_reschedule",
        "medical_action": BOOKING_ACTION, "gate": False,
        "fields": [
            {"key": "booking_reason", "label": "📝 سبب الموعد", "type": "text", "required": True},
            {"key": "followup", "label": "🗓️ الموعد المحجوز", "type": "datetime", "required": True},
        ],
    },
}

GATE_OPTIONS = [
    {"value": "yes", "label": "✅ يوجد تقرير طبي"},
    {"value": "pending", "label": "🟡 لم يجهز بعد"},
    {"value": "no", "label": "❌ لا يوجد تقرير"},
]

MAX_TEXT = 3000


class FormError(ValueError):
    pass


def public_schema() -> dict:
    """ما تحتاجه الصفحة لرسم النماذج."""
    return {
        "actions": [{"key": k, **{kk: v for kk, v in a.items() if kk != "flow"}}
                    for k, a in ACTIONS.items()],
        "gate": GATE_OPTIONS,
    }


def _clean(v) -> str:
    return str(v or "").strip()[:MAX_TEXT]


def _visible(field: dict, values: dict) -> bool:
    dep = field.get("show_if")
    return not dep or bool(values.get(dep))


def _parse_datetime(value):
    """{"date": "YYYY-MM-DD", "time": "HH:MM"|""} ⇒ (date, "HH:MM"|"")."""
    from datetime import datetime
    if not isinstance(value, dict) or not value.get("date"):
        return None, ""
    try:
        d = datetime.strptime(value["date"], "%Y-%m-%d").date()
    except (TypeError, ValueError):
        raise FormError("تاريخ غير صالح")
    t = _clean(value.get("time"))
    if t:
        try:
            t = datetime.strptime(t, "%H:%M").strftime("%H:%M")
        except ValueError:
            raise FormError("وقت غير صالح")
    return d, t


def build_action_fields(action_key: str, values: dict) -> dict:
    """يحوّل قيم النموذج إلى مفاتيح report_tmp كما تكتبها مسارات المحادثة."""
    action = ACTIONS.get(action_key)
    if not action:
        raise FormError("نوع إجراء غير مدعوم")
    values = values or {}
    out: dict = {"current_flow": action["flow"], "medical_action": action["medical_action"]}
    missing = []
    for f in action["fields"]:
        if not _visible(f, values):
            continue
        raw = values.get(f["key"])
        if f["type"] == "datetime":
            d, t = _parse_datetime(raw)
            if f["required"] and not d:
                missing.append(f["label"])
            continue
        v = _clean(raw)
        if f["type"] == "choice" and v and v not in {o["value"] for o in f["options"]}:
            raise FormError(f"قيمة غير صالحة: {f['label']}")
        if f["required"] and not v:
            missing.append(f["label"])
        elif v and f.get("min") and len(v) < f["min"]:
            raise FormError(f"{f['label']}: {f['min']} أحرف على الأقل")
    if missing:
        raise FormError("حقول ناقصة: " + "، ".join(missing))

    d, t = _parse_datetime(values.get("followup"))
    out["followup_date"] = d
    out["followup_time"] = t or ("" if d else None)
    reason = _clean(values.get("followup_reason")) if d else ""

    if action["flow"] in ("new_consult", "periodic_followup"):
        out["complaint"] = _clean(values.get("complaint"))
        out["diagnosis"] = _clean(values.get("diagnosis"))
        out["decision"] = _clean(values.get("decision"))
        if action["flow"] == "new_consult":
            out["tests"] = _clean(values.get("tests")) or "لا يوجد"
        if reason:
            out["followup_reason"] = reason
    elif action_key == "appointment_reschedule":
        cause = cause_text(dict(RESCHEDULE_CAUSES)[_clean(values.get("cause"))])
        details = _clean(values.get("cause_details"))
        out["app_reschedule_cause"] = cause
        out["app_reschedule_reason"] = f"{cause} — {details}" if details else cause
        out["app_reschedule_return_date"] = d
        if reason:
            out["app_reschedule_return_reason"] = reason
            out["followup_reason"] = reason
    elif action_key == "appointment_booking":
        out["app_reschedule_reason"] = _clean(values.get("booking_reason"))
        out["app_reschedule_return_date"] = d
    return out


def build_gate_fields(action_key: str, gate: dict | None) -> tuple[dict, bool]:
    """(مفاتيح بوابة التقرير الطبي، هل ينتظر مرفقات في المحادثة؟)."""
    if not ACTIONS[action_key]["gate"]:
        return {}, False
    gate = gate or {}
    choice = gate.get("choice")
    if choice == "no":
        reason = _clean(gate.get("reason"))
        if not reason:
            raise FormError("اكتب سبب عدم وجود تقرير طبي")
        return {"no_paper_report_reason": reason, "_medical_report_step_done": True}, False
    if choice == "pending":
        try:
            count = max(1, min(int(gate.get("count") or 1), 20))
        except (TypeError, ValueError):
            count = 1
        return {"_medical_report_pending": True, "_medical_report_step_done": True,
                "_pending_exam_count": count}, False
    if choice == "yes":
        return {"_medical_attachments": [], "_medical_report_step_done": False}, True
    raise FormError("اختر حالة التقرير الطبي")
