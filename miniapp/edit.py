"""تعديل تقرير منشور من البطاقة نفسها.

load(): تقرير محفوظ ⇒ قيم البطاقة (بصيغة المسودة التي تعرفها الصفحة).
submit_edit(): قيم البطاقة ⇒ report_tmp ⇒ save_report_to_database على التقرير
نفسه (_edit_report_id) ⇒ handle_republish الحالية (تعدّل رسالة المجموعة
نفسها في مكانها). لا منطق حفظ أو نشر هنا.

ما لا تستطيع البطاقة تمثيله بأمانة (زراعة، صيغ قديمة جداً) يعيد None ⇒ يُفتح
بشاشة التعديل القديمة بدل أن تضيع منه بيانات.
"""
from __future__ import annotations

import json
import logging
import re
from types import SimpleNamespace

from bot.handlers.user.user_reports_add_new_system.flows.app_reschedule import (
    RESCHEDULE_CAUSES, cause_text,
)
from bot.handlers.user.user_reports_add_new_system.flows.endoscopy import (
    ENDOSCOPY_PROCEDURE_OPTIONS, ENDOSCOPY_TYPES,
)
from miniapp.forms import ACTIONS, ONCOLOGY, FormError, _flag, _visible, action_key_of

logger = logging.getLogger(__name__)

# حالة التقرير الطبي والمرفقات لا تُعدَّل من هنا — تبقى كما نُشرت
_KEEP = ("has_paper_report", "no_paper_report_reason")
_EMPTY = {"", "لا يوجد", "غير محدد"}


class EditError(Exception):
    """رسالة تُعرض للمترجم كما هي."""


def _t(v) -> str:
    v = str(v or "").strip()
    return "" if v in _EMPTY else v


def _segments(text: str, labels: tuple[str, ...]) -> dict[str, str]:
    """مقاطع doctor_decision المركّب: {العنوان: النص}."""
    pat = re.compile(r"(?:^|\n)\s*(" + "|".join(map(re.escape, labels)) + r"):")
    marks = list(pat.finditer(text or ""))
    out: dict[str, str] = {}
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        out.setdefault(m.group(1), text[m.end():end].strip())
    return out


_LABELS = {
    "new_consult": ("التشخيص", "قرار الطبيب", "الفحوصات المطلوبة"),
    "periodic_followup": ("التشخيص", "قرار الطبيب"),
    "inpatient_followup": ("التشخيص", "قرار الطبيب"),
    "final_consult": ("التشخيص النهائي", "قرار الطبيب", "التوصيات الطبية"),
    "anesthesia_consult": ("قرار الطبيب", "الفحوصات المطلوبة"),
    "surgery_consult": ("التشخيص", "قرار الطبيب", "اسم العملية بالإنجليزي", "نسبة نجاح العملية",
                        "نسبة الاستفادة من العملية", "الفحوصات المطلوبة"),
    "emergency": ("التشخيص", "قرار الطبيب", "وضع الحالة", "ملاحظات الرقود", "نوع الترقيد",
                  "تفاصيل العملية"),
    "admission": ("سبب الرقود", "رقم الغرفة", "ملاحظات"),
    "operation": ("تفاصيل العملية", "اسم العملية بالإنجليزي", "ملاحظات"),
    "discharge": ("ملخص الرقود", "تفاصيل العملية", "اسم العملية بالإنجليزي"),
    "rehab": ("تفاصيل الجلسة", "تفاصيل جلسة العلاج الطبيعي", "تفاصيل الجهاز"),
}


def _oncology_values(r) -> dict | None:
    names = [p.strip() for p in (r.medical_action or "").split("+")]
    keys = [o[0] for o in ONCOLOGY if o[2] in names]
    if len(keys) != len(names):
        return None
    if keys == ["radiation"]:
        cur, rem = str(r.radiation_therapy_session_number or ""), str(r.radiation_therapy_remaining or "")
        if not (cur.isdecimal() and rem.isdecimal()):
            return None
        return {"types": keys, "radiation_therapy_type": _t(r.radiation_therapy_type),
                "radiation_total": str(int(cur) + int(rem)), "radiation_current": cur,
                "radiation_therapy_recommendations": _t(r.radiation_therapy_recommendations),
                "radiation_therapy_final_notes": _t(r.radiation_therapy_final_notes)}
    text = r.treatment_plan_summary or ""
    out = {"types": keys, "complaint": _t(r.complaint_text), "notes": _t(r.notes)}
    blocks = {keys[0]: text}
    if len(keys) > 1:
        starts = {}
        for key, label, *_ in ONCOLOGY:
            icon, short = label.split(" ", 1)
            pos = text.find(f"{icon} **{short}**")
            if key in keys:
                if pos < 0:
                    return None
                starts[key] = pos
        order = sorted(starts, key=starts.get)
        blocks = {k: text[starts[k]:starts[order[i + 1]] if i + 1 < len(order) else len(text)]
                  for i, k in enumerate(order)}
    for key, block in blocks.items():
        m = re.search(r"الحالية:\**\s*(\d+)(?:\s*من\s*(\d+))?", block)
        if not m:
            return None
        out[f"{key}_current"], out[f"{key}_total"] = m.group(1), m.group(2) or ""
    if "chemo" in keys:
        block = blocks["chemo"]
        m = re.search(r"🧩\s*(\d+) جلسات في كل دورة", block)
        out["chemo_per_cycle"] = (m.group(1) if m else "2" if "🧩 جلستان" in block
                                  else "1" if "🧩 جلسة واحدة" in block else "")
        out["chemo_session_number"] = str(r.chemo_session_number or "")
    m = re.search(r"رقود \((\d+) أيام", text)
    out["delivery"] = "admission" if m else "outpatient"
    if m:
        out["delivery_days"] = m.group(1)
    return out


def _values(r, action: str) -> dict | None:
    dd = r.doctor_decision or ""
    seg = _segments(dd, _LABELS[action]) if action in _LABELS else {}
    get = lambda col, *labels: _t(getattr(r, col, None)) or next(
        (_t(seg[x]) for x in labels if _t(seg.get(x))), "")
    decision = _t(seg.get("قرار الطبيب")) or ("" if seg else _t(dd))

    if action in ("new_consult", "periodic_followup", "inpatient_followup", "emergency"):
        out = {"complaint": _t(r.complaint_text), "diagnosis": get("diagnosis", "التشخيص"),
               "decision": decision}
        if action == "new_consult":
            out["tests"] = _t(r.medications) or _t(r.notes) or _t(seg.get("الفحوصات المطلوبة"))
        elif action == "inpatient_followup":
            if out.pop("diagnosis"):
                return None                       # صيغة أقدم فيها تشخيص لا خانة له في البطاقة
            out["room_number"] = _t(r.room_number)
        elif action == "emergency":
            status = get("case_status", "وضع الحالة")
            kind = get("admission_type", "نوع الترقيد")
            if status not in {"تم الخروج من الطوارئ", "تم الترقيد", "تم إجراء عملية"} or \
                    kind not in {"", "العناية المركزة", "الرقود"}:
                return None
            out.update(status=status, admission_type=kind, room_number=_t(r.room_number),
                       admission_notes=get("admission_notes", "ملاحظات الرقود"),
                       operation_details=get("operation_details", "تفاصيل العملية"))
        return out
    if action == "final_consult":
        return {"diagnosis": get("diagnosis", "التشخيص النهائي"), "decision": decision,
                "recommendations": get("treatment_plan", "التوصيات الطبية")}
    if action == "anesthesia_consult":
        return {"decision": decision, "notes": _t(r.notes), "tests": _t(r.medications),
                "has_followup": "yes" if r.followup_date else "no"}
    if action == "surgery_consult":
        return {"diagnosis": get("diagnosis", "التشخيص"), "decision": decision,
                "operation_name_en": get("operation_name_en", "اسم العملية بالإنجليزي"),
                "success_rate": get("success_rate", "نسبة نجاح العملية"),
                "benefit_rate": get("benefit_rate", "نسبة الاستفادة من العملية"),
                "tests": _t(seg.get("الفحوصات المطلوبة")) or _t(r.medications)}
    if action == "admission":
        return {"admission_reason": get("admission_reason", "سبب الرقود"),
                "room_number": get("room_number", "رقم الغرفة"), "notes": get("notes", "ملاحظات")}
    if action == "operation":
        return {"operation_details": get("operation_details", "تفاصيل العملية"),
                "operation_name_en": get("operation_name_en", "اسم العملية بالإنجليزي"),
                "notes": get("notes", "ملاحظات")}
    if action == "discharge":
        out = {"admission_summary": get("admission_summary", "ملخص الرقود"),
               "operation_details": get("operation_details", "تفاصيل العملية"),
               "operation_name_en": get("operation_name_en", "اسم العملية بالإنجليزي")}
        kind = r.discharge_type or ("admission" if out["admission_summary"] else "operation")
        return {"discharge_type": kind, **out} if kind in ("admission", "operation") else None
    if action == "rehab":
        device = r.medical_action == "أجهزة تعويضية"
        return ({"rehab_type": "device", "device_details": get("device_details", "تفاصيل الجهاز")
                 or ("" if seg else _t(dd))} if device else
                {"rehab_type": "physical_therapy", "therapy_details": get(
                    "therapy_details", "تفاصيل الجلسة", "تفاصيل جلسة العلاج الطبيعي")
                    or ("" if seg else _t(dd))})
    if action == "radiology":
        return {"radiology_type": _t(r.radiology_type)}
    if action == "endoscopy":
        code = next((c for c, lbl in ENDOSCOPY_TYPES if lbl == r.endoscopy_type), None)
        try:
            procs = json.loads(r.endoscopy_procedures or "{}")
        except ValueError:
            return None
        by_label = {lbl: c for c, lbl in ENDOSCOPY_PROCEDURE_OPTIONS}
        chosen = [by_label.get(x) for x in procs.get("list") or []]
        if not code or None in chosen:
            return None
        other = _t(procs.get("other"))
        return {"complaint_text": _t(r.complaint_text), "endoscopy_type": code,
                "endoscopy_result": _t(r.endoscopy_result), "notes": _t(r.notes),
                "procedures": chosen + (["other"] if other else []), "procedures_other": other}
    if action == "dialysis":
        m = re.search(r"الحالية:\**\s*(\d+)", r.treatment_plan_summary or "")
        return {"session": m.group(1)} if m else None
    if action == "appointment_booking":
        return {"booking_reason": _t(r.app_reschedule_reason)}
    if action == "appointment_reschedule":
        reason = _t(r.app_reschedule_reason)
        for key, label in RESCHEDULE_CAUSES:
            cause = cause_text(label)
            if reason == cause or reason.startswith(cause + " — "):
                return {"cause": key, "cause_details": reason[len(cause):].removeprefix(" — ")}
        return {"cause": "", "cause_details": reason}      # سبب حر من تقرير قديم
    if action == "oncology":
        return _oncology_values(r)
    return None


def card_values(r) -> tuple[str, dict] | None:
    """(نوع البطاقة، القيم) أو None إذا كانت شاشة التعديل القديمة أسلم له."""
    action = action_key_of(r.medical_action)
    if not action:
        return None
    try:
        values = _values(r, action)
    except Exception:
        logger.exception("[miniapp] report #%s cannot be opened in the card", getattr(r, "id", "?"))
        return None
    if values is None:
        return None
    keys = {f["key"] for f in ACTIONS[action]["fields"]}
    when = r.followup_date or (r.radiology_delivery_date if action == "radiology" else
                               r.app_reschedule_return_date if action.startswith("appointment") else None)
    if "followup" in keys and when:
        clock = _t(r.followup_time) or (when.strftime("%H:%M") if when.hour or when.minute else "")
        if clock and not re.fullmatch(r"\d{1,2}:\d{2}", clock):
            return None
        values["followup"] = {"date": when.strftime("%Y-%m-%d"), "time": clock.zfill(5) if clock else ""}
    if "followup_reason" in keys:
        values["followup_reason"] = _t(r.followup_reason) or _t(r.app_reschedule_return_reason)
    return action, {k: v for k, v in values.items() if v}


def _lenient(action: str, values: dict) -> list[str]:
    """إلزامية لكنها فارغة أصلاً في التقرير المحفوظ — لا تمنع تعديل غيرها."""
    got, out = {}, []
    for f in ACTIONS[action]["fields"]:
        if not _visible(f, got):
            continue
        v = values.get(f["key"])
        got[f["key"]] = int(v) if v and f["type"] == "number" else v
        optional = f.get("optional_when") and _flag(f["optional_when"], got)
        if f["required"] and not v and not optional:
            out.append(f["key"])
    return out


def _open(session, report_id, tg_id: int):
    from bot.shared_auth import can_modify_report
    from db.models import Report
    report = session.get(Report, report_id)
    if report is None:
        raise EditError("التقرير غير موجود")
    if not can_modify_report(report, tg_id, session):
        raise EditError("لا يمكنك تعديل هذا التقرير")
    found = card_values(report)
    if not found:
        raise EditError("هذا التقرير يُعدَّل من شاشة «تعديل التقارير» في المحادثة")
    return report, found[0], found[1]


def load(tg_id: int, report_id: int) -> dict:
    import db.session as dbs
    with dbs.SessionLocal() as s:
        r, action, values = _open(s, report_id, tg_id)
        return {"id": r.id, "patient": {"id": r.patient_id, "name": r.patient_name or ""},
                "hospital": r.hospital_name, "department": r.department, "doctor": r.doctor_name,
                "action": action, "values": values, "lenient": _lenient(action, values),
                "translator": r.translator_name,
                "report_date": r.report_date.strftime("%Y-%m-%dT%H:%M") if r.report_date else None}


def _settle_plans(tmp: dict, values: dict, old: dict, old_summary: str, same_patient: bool, plans: dict) -> None:
    """خطة العلاج تُصحَّح فقط إذا كان هذا آخر تقرير مسجَّل فيها، ولا تُنشأ خطة من تعديل."""
    pending = tmp.get("_plan_pending")
    if not pending:
        return
    keys = [k for k in {**old, **values} if k == "types" or k.startswith("delivery")
            or k.endswith(("_total", "_current", "_per_cycle"))]
    norm = lambda v: sorted(v) if isinstance(v, list) else str(v or "")
    if old.get("types") and all(norm(values.get(k)) == norm(old.get(k)) for k in keys):
        tmp.pop("_plan_pending")
        if tmp["current_flow"] != "radiation_therapy":
            tmp["treatment_plan_summary"] = old_summary       # يبقى سطر «عُدّلت الخطة» كما كان
        return
    for key, p in pending.items():
        plan = plans.get(key) if same_patient else None
        latest = plan and plan.get("mode") == "sessions" and (
            str(plan.get("current_session")), str(plan.get("total_sessions"))) == (
            old.get(f"{key}_current"), old.get(f"{key}_total"))
        if not latest:
            p["no_store"] = True
            continue
        p["plan_id"] = plan["id"]
        if plan["total_sessions"] != p["total"]:
            p.update(old_total=plan["total_sessions"], edit_reason="تصحيح بعد نشر التقرير")
        if key == "chemo" and p["has_sessions"] is None:
            p["has_sessions"] = plan.get("cycle_has_sessions")
        elif key == "chemo" and p["has_sessions"] != plan.get("cycle_has_sessions"):
            p["old_has_sessions"] = plan.get("cycle_has_sessions")


def build_edit_tmp(tg_id: int, payload: dict) -> dict:
    """report_tmp للتعديل (للحفظ وللمعاينة) أو FormError."""
    import db.session as dbs
    from miniapp import data as md
    from miniapp.submit import build_report_tmp

    try:
        report_id = int(payload.get("edit_id"))
    except (TypeError, ValueError):
        raise FormError("رقم تقرير غير صالح")
    with dbs.SessionLocal() as s:
        try:
            r, action, old = _open(s, report_id, tg_id)
        except EditError as e:
            raise FormError(str(e))
        original = SimpleNamespace(patient_id=r.patient_id, patient_name=r.patient_name,
                                   translator_name=r.translator_name or "",
                                   report_date=r.report_date, summary=r.treatment_plan_summary)

    tmp = build_report_tmp(payload, tg_id, original=original,
                           lenient=_lenient(action, old) if payload.get("action") == action else [])
    _settle_plans(tmp, tmp.pop("_values"), old if action == "oncology" else {},
                  original.summary or "", tmp["patient_id"] == original.patient_id,
                  md.patient_plans(tmp["patient_id"]) if tmp.get("_plan_pending") else {})
    keep = list(_KEEP)
    if tmp.get("translator_name", "") == original.translator_name:
        keep += ["translator_id", "translator_name"]
    tmp.update(_edit_report_id=report_id, _edit_keep=keep)
    return tmp


async def submit_edit(application, tg_id: int, payload: dict) -> dict:
    from bot.handlers.user.user_reports_add_new_system.flows.shared import save_report_to_database
    from bot.handlers.user.user_reports_edit import handle_republish
    from miniapp.submit import _Query

    tmp = build_edit_tmp(tg_id, payload)
    report_id = tmp["_edit_report_id"]
    out: list[str] = []
    query = _Query(application.bot, tg_id, out)
    ctx = SimpleNamespace(user_data={"report_tmp": tmp, "_user_id": tg_id}, bot=application.bot)
    await save_report_to_database(query, ctx, tmp["current_flow"])
    if ctx.user_data.get("_edited_report_id") != report_id:
        return {"ok": False, "message": "تعذّر حفظ التعديل — لم يتغيّر التقرير"}

    ctx = SimpleNamespace(user_data={"edit_report_id": report_id}, bot=application.bot)
    await handle_republish(SimpleNamespace(callback_query=query, message=None), ctx)
    published = any("تم تحديث التقرير في المجموعة" in t for t in out)
    return {"ok": True, "report_id": report_id, "edited": True, "republished": published,
            "message": "" if published else "حُفظ التعديل، لكن تعذّر تحديث الرسالة في المجموعة"}
