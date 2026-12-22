"""وصف نماذج أنواع الإجراء في الـ Mini App — مصدر واحد للواجهة وللتحقق.

كل نوع: label، group (عنوان مجموعته في القائمة)، flow، medical_action، gate
(هل تُسأل «يوجد تقرير طبي؟»)، fields. والحقل: key (مفتاح report_tmp غالباً)، label، type:
  text | textarea | number | choice | multi | date | datetime | head (عنوان فرعي)
وrequired، options، وشروط الظهور:
  show_if={"key", "in": [...]}   يظهر إذا كانت قيمة الحقل المذكور ضمن القائمة
  show_if={"key", "only": قيمة}  يظهر إذا كانت هي الاختيار الوحيد
  when / unless / optional_when = "rad_done"  (اكتملت جلسات الإشعاعي)
  plan_if = "complete" | "changed"  حقول تخص خطة علاج محفوظة للمريض
الحقل الذي يعتمد على حقل مخفي يُخفى معه، وقيم الحقول المخفية تُهمَل هنا أيضاً.
"""
from __future__ import annotations

from bot.handlers.user.user_reports_add_new_system.flows.app_reschedule import (
    BOOKING_ACTION, RESCHEDULE_ACTION, RESCHEDULE_CAUSES, cause_text,
)
from bot.handlers.user.user_reports_add_new_system.flows.endoscopy import (
    ENDOSCOPY_PROCEDURE_OPTIONS, ENDOSCOPY_TYPES,
)

# موعد العودة وسببه إلزاميان — كمسار المحادثة (سبب العودة ≥ 3 أحرف)
_FOLLOWUP = {"key": "followup", "label": "📅 موعد العودة", "type": "datetime", "required": True}
_FOLLOWUP_REASON = {"key": "followup_reason", "label": "✍️ سبب العودة", "type": "text",
                    "required": True, "min": 3}


def _f(key, label, type_="textarea", required=True, **extra) -> dict:
    return {"key": key, "label": label, "type": type_, "required": required, **extra}


def _opts(pairs) -> list[dict]:
    return [{"value": v, "label": lbl} for v, lbl in pairs]


CONSULT, ADMISSION = "🩺 الاستشارات", "🏥 الترقيد والعمليات"
APPOINTMENTS, SESSIONS, OTHER = "📅 المواعيد", "💉 الجلسات", "📋 إجراءات أخرى"
GROUPS = [CONSULT, ADMISSION, APPOINTMENTS, SESSIONS, OTHER]

# ── جلسات الأورام: (المفتاح، العنوان، اسم الإجراء المحفوظ، الوحدة، الجمع)
ONCOLOGY = [
    ("chemo", "💉 الكيماوي", "العلاج الكيماوي", "الدورة", "الدورات"),
    ("immuno", "🧬 المناعي", "العلاج المناعي", "الجلسة", "الجلسات"),
    ("targeted", "🎯 الموجّه", "العلاج الموجه", "الجلسة", "الجلسات"),
    ("radiation", "☢️ الإشعاعي", "جلسة إشعاعي", "الجلسة", "الجلسات"),
]
_DRUGS = ["chemo", "immuno", "targeted"]
MAX_COUNT = 100
MAX_PER_CYCLE = 30


def _oncology_fields() -> list[dict]:
    out = [_f("types", "🎗️ نوع الجلسة (يمكن اختيار أكثر من نوع)", "multi",
              options=_opts((k, lbl) for k, lbl, *_ in ONCOLOGY)),
           _f("radiation_therapy_type", "☢️ نوع الإشعاعي", "text",
              show_if={"key": "types", "only": "radiation"})]
    for key, label, _action, the, plural in ONCOLOGY:
        on = {"key": "types", "in": [key]}
        out += [
            _f(f"{key}_head", label, "head", False, show_if=on, plan=key),
            _f(f"{key}_new", "اكتملت الخطة السابقة", "multi", False, show_if=on,
               options=_opts([("yes", "🆕 بدء خطة جديدة")]), plan=key, plan_if="complete"),
            _f(f"{key}_total", f"عدد {plural} الكلي", "number", show_if=on, max=MAX_COUNT, plan=key),
            _f(f"{key}_reason", "سبب تعديل العدد الكلي", "text", False, show_if=on,
               plan=key, plan_if="changed"),
            _f(f"{key}_current", f"رقم {the} الحالية", "number", show_if=on, max=MAX_COUNT, plan=key),
        ]
        if key == "chemo":
            out += [
                _f("chemo_per_cycle", "عدد الجلسات في كل دورة", "number", show_if=on,
                   max=MAX_PER_CYCLE, plan=key),
                _f("chemo_session_number", "رقم الجلسة ضمن هذه الدورة", "number", False,
                   show_if=on, max=MAX_PER_CYCLE, when="chemo_multi"),
            ]
    drugs = {"key": "types", "in": _DRUGS}
    rad = {"key": "types", "only": "radiation"}
    return out + [
        _f("delivery", "🏥 طريقة الإعطاء هذه المرة", "choice", show_if=drugs,
           options=_opts([("outpatient", "🏠 عيادة يومية"), ("admission", "🛏️ رقود")])),
        _f("delivery_days", "🛏️ عدد أيام الرقود المتوقعة", "number", max=365,
           show_if={"key": "delivery", "in": ["admission"]}),
        _f("complaint", "💬 شكوى المريض", show_if=drugs),
        _f("notes", "📝 ملاحظات الطبيب", required=False, show_if=drugs),
        _f("radiation_therapy_recommendations", "📝 ملاحظات أو توصيات", required=False, show_if=rad),
        _f("radiation_therapy_final_notes", "📝 ملاحظات نهائية عن اكتمال العلاج", required=False,
           show_if=rad, when="rad_done"),
        {**_FOLLOWUP, "optional_when": "rad_done"},
        {**_FOLLOWUP_REASON, "unless": "rad_done"},
    ]


def _case(key, value):
    return {"key": key, "in": [value]}


ACTIONS: dict[str, dict] = {
    "new_consult": {
        "label": "استشارة جديدة", "group": CONSULT, "flow": "new_consult", "medical_action": "استشارة جديدة",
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
        "label": "مراجعة / عودة دورية", "group": CONSULT, "flow": "periodic_followup",
        "medical_action": "مراجعة / عودة دورية", "gate": True,
        "fields": [
            {"key": "complaint", "label": "💬 شكوى المريض", "type": "textarea", "required": True},
            {"key": "diagnosis", "label": "🔬 التشخيص الطبي", "type": "textarea", "required": True},
            {"key": "decision", "label": "📝 قرار الطبيب", "type": "textarea", "required": True},
            _FOLLOWUP, _FOLLOWUP_REASON,
        ],
    },
    "appointment_reschedule": {
        "label": "تأجيل موعد", "group": APPOINTMENTS, "flow": "appointment_reschedule",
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
        "label": "حجز موعد", "group": APPOINTMENTS, "flow": "appointment_reschedule",
        "medical_action": BOOKING_ACTION, "gate": False,
        "fields": [
            {"key": "booking_reason", "label": "📝 سبب الموعد", "type": "text", "required": True},
            {"key": "followup", "label": "🗓️ الموعد المحجوز", "type": "datetime", "required": True},
        ],
    },
    "final_consult": {
        "label": "استشارة أخيرة", "group": CONSULT, "flow": "final_consult",
        "medical_action": "استشارة أخيرة", "gate": True,
        "fields": [
            _f("diagnosis", "🔬 التشخيص النهائي"),
            _f("decision", "📝 تفاصيل قرار الطبيب"),
            _f("recommendations", "💡 التوصيات الطبية"),
        ],
    },
    "surgery_consult": {
        "label": "استشارة مع قرار عملية", "group": CONSULT, "flow": "surgery_consult",
        "medical_action": "استشارة مع قرار عملية", "gate": True,
        "fields": [
            _f("diagnosis", "🔬 التشخيص الطبي"),
            _f("decision", "📝 قرار الطبيب وتفاصيل العملية"),
            _f("operation_name_en", "🔤 اسم العملية بالإنجليزي", "text"),
            _f("success_rate", "📊 نسبة نجاح العملية", "text"),
            _f("benefit_rate", "💡 نسبة الاستفادة من العملية", "text"),
            _f("tests", "🧪 الفحوصات والأشعة المطلوبة", required=False, empty="لا يوجد"),
            _FOLLOWUP, _FOLLOWUP_REASON,
        ],
    },
    "anesthesia_consult": {
        "label": "استشارة التخدير", "group": CONSULT, "flow": "anesthesia_consult",
        "medical_action": "استشارة التخدير", "gate": True,
        "fields": [
            _f("decision", "📝 قرار الطبيب"),
            _f("notes", "📝 ملاحظات"),
            _f("tests", "🧪 الفحوصات", required=False, empty="لا يوجد"),
            _f("has_followup", "📅 هل يوجد تاريخ عودة؟", "choice",
               options=_opts([("yes", "✅ نعم"), ("no", "❌ لا")])),
            {**_FOLLOWUP, "show_if": _case("has_followup", "yes")},
            {**_FOLLOWUP_REASON, "show_if": _case("has_followup", "yes")},
        ],
    },
    "admission": {
        "label": "ترقيد", "group": ADMISSION, "flow": "admission",
        "medical_action": "ترقيد", "gate": True,
        "fields": [
            _f("admission_reason", "🛏️ سبب الرقود"),
            _f("room_number", "🚪 رقم الغرفة والطابق", "text", False, empty="لم يتم التحديد"),
            _f("notes", "📝 ملاحظات", required=False, empty="لا يوجد"),
            _FOLLOWUP, _FOLLOWUP_REASON,
        ],
    },
    "operation": {
        "label": "عملية", "group": ADMISSION, "flow": "operation",
        "medical_action": "عملية", "gate": True,
        "fields": [
            _f("operation_details", "⚕️ تفاصيل العملية بالعربي"),
            _f("operation_name_en", "🔤 اسم العملية بالإنجليزي", "text"),
            _f("notes", "📝 ملاحظات", required=False, empty="لا يوجد"),
            _FOLLOWUP, _FOLLOWUP_REASON,
        ],
    },
    "inpatient_followup": {
        "label": "متابعة في الرقود", "group": ADMISSION, "flow": "followup",
        "medical_action": "متابعة في الرقود", "gate": True,
        "fields": [
            _f("complaint", "🛏️ حالة المريض اليومية"),
            _f("decision", "📝 قرار الطبيب اليومي"),
            _f("room_number", "🏥 رقم الغرفة والطابق", "text"),
            _FOLLOWUP, _FOLLOWUP_REASON,
        ],
    },
    "discharge": {
        "label": "خروج من المستشفى", "group": ADMISSION, "flow": "discharge",
        "medical_action": "خروج من المستشفى", "gate": True,
        "fields": [
            _f("discharge_type", "🏠 نوع الخروج", "choice", options=_opts([
                ("admission", "🛏️ بعد رقود طبي"), ("operation", "⚕️ بعد عملية")])),
            _f("admission_summary", "📋 أبرز ما تم للحالة أثناء الرقود",
               show_if=_case("discharge_type", "admission")),
            _f("operation_details", "⚕️ تفاصيل العملية التي تمت",
               show_if=_case("discharge_type", "operation")),
            _f("operation_name_en", "🔤 اسم العملية بالإنجليزي", "text",
               show_if=_case("discharge_type", "operation")),
            _FOLLOWUP, _FOLLOWUP_REASON,
        ],
    },
    "oncology": {
        "label": "جلسات الأورام", "group": SESSIONS, "flow": "treatment_combined",
        "medical_action": "", "gate": True,
        "fields": _oncology_fields(),
    },
    "dialysis": {
        "label": "جلسات غسيل الكلى", "group": SESSIONS, "flow": "treatment_dialysis",
        "medical_action": "جلسات غسيل الكلى", "gate": False,
        "fields": [
            _f("session", "🔢 رقم الجلسة الحالية", "number", max=9999),
            _f("followup", "📅 تاريخ الجلسة القادمة", "date"),
        ],
    },
    "emergency": {
        "label": "طوارئ", "group": OTHER, "flow": "emergency",
        "medical_action": "طوارئ", "gate": True,
        "fields": [
            _f("complaint", "💬 شكوى المريض"),
            _f("diagnosis", "🔬 التشخيص الطبي"),
            _f("decision", "📝 قرار الطبيب وماذا تم في الطوارئ"),
            _f("status", "🏥 وضع الحالة", "choice", options=_opts([
                ("تم الخروج من الطوارئ", "🏠 تم الخروج"), ("تم الترقيد", "🛏️ تم الترقيد"),
                ("تم إجراء عملية", "⚕️ تم إجراء عملية")])),
            _f("admission_notes", "📝 ماذا تم وما هي خطة الرقود", show_if=_case("status", "تم الترقيد")),
            _f("admission_type", "أين تم الترقيد؟", "choice", show_if=_case("status", "تم الترقيد"),
               options=_opts([("العناية المركزة", "🏥 العناية المركزة"), ("الرقود", "🛏️ الرقود")])),
            _f("room_number", "🚪 رقم الغرفة والطابق", "text", show_if=_case("admission_type", "الرقود")),
            _f("operation_details", "⚕️ تفاصيل العملية", show_if=_case("status", "تم إجراء عملية")),
            _FOLLOWUP, _FOLLOWUP_REASON,
        ],
    },
    "radiology": {
        "label": "أشعة وفحوصات", "group": OTHER, "flow": "radiology",
        "medical_action": "أشعة وفحوصات", "gate": True,
        "fields": [
            _f("radiology_type", "🔬 نوع الأشعة والفحوصات"),
            _f("followup", "📅 تاريخ تسليم النتائج", "date"),
        ],
    },
    "endoscopy": {
        "label": "المناظير", "group": OTHER, "flow": "endoscopy",
        "medical_action": "المناظير", "gate": True,
        "fields": [
            _f("complaint_text", "💬 شكوى المريض"),
            _f("endoscopy_type", "🔬 نوع المنظار", "choice", options=_opts(ENDOSCOPY_TYPES)),
            _f("endoscopy_result", "📋 نتيجة المنظار / خطة الطبيب"),
            _f("procedures", "🔧 الإجراءات التي تمت (اتركها فارغة إن كان تشخيصياً فقط)", "multi", False,
               options=_opts(ENDOSCOPY_PROCEDURE_OPTIONS)),
            _f("procedures_other", "✍️ الإجراء الآخر", "text", show_if=_case("procedures", "other")),
            _f("notes", "📝 ملاحظات", required=False, empty="لا يوجد"),
            _FOLLOWUP, _FOLLOWUP_REASON,
        ],
    },
    "rehab": {
        "label": "علاج طبيعي وإعادة تأهيل", "group": OTHER, "flow": "rehab_physical",
        "medical_action": "علاج طبيعي", "gate": True,
        "fields": [
            _f("rehab_type", "🏃 النوع", "choice", options=_opts([
                ("physical_therapy", "🏃 علاج طبيعي"), ("device", "🦾 أجهزة تعويضية")])),
            _f("therapy_details", "🏃 تفاصيل جلسة العلاج الطبيعي",
               show_if=_case("rehab_type", "physical_therapy")),
            _f("device_details", "🦾 اسم الجهاز والتفاصيل", show_if=_case("rehab_type", "device")),
            _FOLLOWUP, _FOLLOWUP_REASON,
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
    """ما تحتاجه الصفحة لرسم النماذج — الأنواع مرتّبة بمجموعاتها."""
    ordered = sorted(ACTIONS.items(), key=lambda kv: GROUPS.index(kv[1]["group"]))
    return {
        "actions": [{"key": k, **{kk: v for kk, v in a.items() if kk != "flow"}}
                    for k, a in ordered],
        "gate": GATE_OPTIONS,
    }


def action_key_of(medical_action: str) -> str | None:
    """نوع البطاقة المقابل لاسم إجراء محفوظ في تقرير (لقائمة «الأكثر معك»)."""
    name = (medical_action or "").strip()
    if {p.strip() for p in name.split("+")} & {o[2] for o in ONCOLOGY}:
        return "oncology"
    if name == "أجهزة تعويضية":
        return "rehab"
    return next((k for k, a in ACTIONS.items()
                 if name and name in (a["medical_action"], a["label"])), None)


def _clean(v) -> str:
    return str(v or "").strip()[:MAX_TEXT]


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


def _parse_field(f: dict, raw):
    """قيمة نظيفة، أو None/""/[] إذا كان الحقل فارغاً."""
    kind = f["type"]
    if kind in ("date", "datetime"):
        d, t = _parse_datetime(raw)
        return (d, "" if kind == "date" else t) if d else None
    if kind == "multi":
        allowed = [o["value"] for o in f["options"]]
        chosen = raw if isinstance(raw, list) else []
        if any(v not in allowed for v in chosen):
            raise FormError(f"قيمة غير صالحة: {f['label']}")
        return [v for v in allowed if v in chosen]
    v = _clean(raw)
    if not v:
        return None if kind == "number" else ""
    if kind == "number":
        n = int(v) if v.isdecimal() and len(v) < 6 else 0
        if not 1 <= n <= f["max"]:
            raise FormError(f"{f['label']}: أدخل رقماً بين 1 و{f['max']}")
        return n
    if kind == "choice" and v not in {o["value"] for o in f["options"]}:
        raise FormError(f"قيمة غير صالحة: {f['label']}")
    if f.get("min") and len(v) < f["min"]:
        raise FormError(f"{f['label']}: {f['min']} أحرف على الأقل")
    return v


def _flag(name: str, got: dict) -> bool:
    if name == "chemo_multi":
        n = got.get("chemo_per_cycle")
        return n is None or n > 1
    if name == "rad_done":
        cur, total = got.get("radiation_current"), got.get("radiation_total")
        return got.get("types") == ["radiation"] and bool(cur and total and cur >= total)
    raise KeyError(name)


def _visible(f: dict, got: dict) -> bool:
    """got لا يحوي إلا قيم الحقول الظاهرة السابقة، فالإخفاء يتسلسل وحده."""
    cond = f.get("show_if")
    if cond:
        v = got.get(cond["key"])
        have = v if isinstance(v, list) else [v] if v else []
        if "only" in cond and have != [cond["only"]]:
            return False
        if "in" in cond and not set(have) & set(cond["in"]):
            return False
    if f.get("when") and not _flag(f["when"], got):
        return False
    return not (f.get("unless") and _flag(f["unless"], got))


def _usable_plan(plans: dict | None, key: str) -> dict | None:
    """الخطة النشطة بنظام الجلسات فقط — كشاشة الخطة في مسار المحادثة."""
    plan = (plans or {}).get(key)
    if plan and plan.get("mode") == "sessions" and plan.get("total_sessions"):
        return plan
    return None


def public_plans(plans: dict) -> dict:
    """ما تعرضه البطاقة من خطط المريض المحفوظة."""
    out = {}
    for key, *_ in ONCOLOGY:
        plan = _usable_plan(plans, key)
        if plan:
            n = plan.get("cycle_has_sessions")
            out[key] = {"total": plan["total_sessions"], "last": plan.get("current_session") or 0,
                        # 0 = جلسة واحدة، ≥2 = العدد، 1 = خطة قديمة «عدة جلسات» بلا عدد
                        "per_cycle": 1 if n == 0 else n if n and n >= 2 else None}
    return out


def build_action_fields(action_key: str, values: dict, plans: dict | None = None,
                        lenient=()) -> dict:
    """يحوّل قيم النموذج إلى مفاتيح report_tmp كما تكتبها مسارات المحادثة.

    plans: خطط العلاج النشطة للمريض من قاعدة البيانات (لا من المتصفح).
    lenient: حقول إلزامية يُقبل فراغها لأنها فارغة أصلاً في التقرير المُعدَّل."""
    action = ACTIONS.get(action_key)
    if not action:
        raise FormError("نوع إجراء غير مدعوم")
    values = values if isinstance(values, dict) else {}
    got: dict = {}
    missing = []
    for f in action["fields"]:
        if f["type"] == "head" or not _visible(f, got):
            continue
        v = _parse_field(f, values.get(f["key"]))
        required = f["required"] and not (f.get("optional_when") and _flag(f["optional_when"], got))
        if f["key"] == "chemo_per_cycle" and _usable_plan(plans, "chemo") and not got.get("chemo_new"):
            required = False             # الخطة المحفوظة تحمل العدد أصلاً
        if required and not v and f["key"] not in lenient:
            missing.append(f["label"])
        got[f["key"]] = v if v else f.get("empty", v)
    if missing:
        raise FormError("حقول ناقصة: " + "، ".join(missing))

    out: dict = {"current_flow": action["flow"], "medical_action": action["medical_action"]}
    d, t = got.pop("followup", None) or (None, "")
    out["followup_date"] = d
    out["followup_time"] = t or ("" if d else None)
    if got.get("followup_reason"):
        out["followup_reason"] = got["followup_reason"]
    special = _SPECIAL.get(action_key)
    if special:
        special(got, out, plans)
    else:
        out.update({k: v for k, v in got.items() if v is not None})
    return out


# ── أنواع لها مفاتيح أو نصوص خاصة في مسار المحادثة ───────────────────────────
def _new_consult(got, out, plans):
    out.update(got, tests=got.get("tests") or "لا يوجد")


def _reschedule(got, out, plans):
    details = got.get("cause_details")
    # بلا سبب: تقرير قديم سببه نص حر (تعديل فقط)
    cause = cause_text(dict(RESCHEDULE_CAUSES)[got["cause"]]) if got["cause"] else ""
    out["app_reschedule_cause"] = cause
    out["app_reschedule_reason"] = " — ".join(x for x in (cause, details) if x)
    out["app_reschedule_return_date"] = out["followup_date"]
    out["app_reschedule_return_reason"] = got["followup_reason"]


def _booking(got, out, plans):
    out["app_reschedule_reason"] = got["booking_reason"]
    out["app_reschedule_return_date"] = out["followup_date"]


def _final_consult(got, out, plans):
    out.update(got, complaint_text="", followup_reason="استشارة أخيرة - لا يوجد عودة")


def _anesthesia(got, out, plans):
    if got.pop("has_followup") == "no":
        out.update(followup_time=None, followup_reason="لا يوجد")
    out.update(got)


def _radiology(got, out, plans):
    out.update(got, radiology_delivery_date=out["followup_date"],
               followup_reason="تسليم نتائج الأشعة والفحوصات")


def _endoscopy(got, out, plans):
    chosen, other = got.pop("procedures"), got.pop("procedures_other", None)
    out.update(got, endoscopy_type=dict(ENDOSCOPY_TYPES)[got["endoscopy_type"]])
    from bot.handlers.user.user_reports_add_new_system.flows.endoscopy import _finalize_procedures
    out["_endoscopy_selected"] = chosen
    _finalize_procedures(out, other)


def _rehab(got, out, plans):
    out.update(got)
    if got["rehab_type"] == "device":
        out.update(current_flow="rehab_device", medical_action="أجهزة تعويضية")


def _dialysis(got, out, plans):
    out["followup_time"] = None
    out["treatment_plan_summary"] = f"🩸 **جلسات غسيل الكلى**\n\nرقم الجلسة الحالية: {got['session']}"


def _pending_plan(key: str, label: str, got: dict, plan: dict | None) -> dict:
    """نفس القاموس الذي تجمعه شاشات الخطة؛ يُطبَّق في commit_pending_plans بعد الحفظ."""
    total, cur = got[f"{key}_total"], got[f"{key}_current"]
    if cur and total and cur > total:
        raise FormError(f"{label}: الرقم الحالي ({cur}) أكبر من العدد الكلي ({total}) — عدّل أحدهما")
    p = {"total": total, "current": cur, "done": True}
    if plan and got.get(f"{key}_new") and (plan.get("current_session") or 0) >= plan["total_sessions"]:
        p["new"] = True
        plan = None
    if plan:
        p.update(plan_id=plan["id"], last=plan.get("current_session") or 0)
        if plan["total_sessions"] != total:
            p.update(old_total=plan["total_sessions"], edit_reason=got.get(f"{key}_reason") or None)
    if key == "chemo":
        n = got.get("chemo_per_cycle")
        old = plan.get("cycle_has_sessions") if plan else None
        p["has_sessions"] = old if n is None else 0 if n == 1 else n
        if plan and p["has_sessions"] != old:
            p["old_has_sessions"] = old
    return p


def _oncology(got, out, plans):
    from bot.handlers.user.user_reports_add_new_system.flows.oncology_plan import build_summary
    from services.treatment_plan_service import format_progress_text
    chosen = [o for o in ONCOLOGY if o[0] in got["types"]]
    pending, summaries = {}, {}
    for key, label, *_ in chosen:
        p = pending[key] = _pending_plan(key, label, got, _usable_plan(plans, key))
        summaries[key] = build_summary(key, p) if key != "radiation" else format_progress_text(
            {"mode": "sessions", "treatment_key": key,
             "total_sessions": p["total"], "current_session": p["current"]})
    out["_plan_pending"] = pending

    if got["types"] == ["radiation"]:
        p, d = pending["radiation"], out["followup_date"]
        done = p["current"] >= p["total"]
        when = f"{d} {out['followup_time']}".strip() if d else None
        out.update(
            current_flow="radiation_therapy", medical_action="جلسة إشعاعي",
            radiation_therapy_type=got["radiation_therapy_type"],
            radiation_therapy_session_number=str(p["current"]),
            radiation_therapy_remaining=str(p["total"] - p["current"]),
            radiation_therapy_completed=done,
            radiation_therapy_recommendations=got.get("radiation_therapy_recommendations") or "",
            radiation_therapy_return_date=when)
        if done:
            final = got.get("radiation_therapy_final_notes") or ""
            out["radiation_therapy_final_notes"] = final
            out["followup_reason"] = "اكتمال العلاج الإشعاعي" + (f". ملاحظات: {final}" if final else "")
        else:
            out["radiation_therapy_return_reason"] = got["followup_reason"]
        return

    out["complaint"] = got["complaint"]
    out["notes"] = got.get("notes") or "لا يوجد"
    session = got.get("chemo_session_number")
    if session and "chemo" in pending:
        per = pending["chemo"].get("has_sessions")
        if per and per >= 2 and session > per:
            raise FormError(f"رقم الجلسة ضمن الدورة ({session}) أكبر من عدد جلساتها ({per})")
        if per != 0:
            out["chemo_session_number"] = session
    days = got.get("delivery_days")
    stay = f"🛏️ رقود ({days} أيام متوقعة)" if days else ""
    if len(chosen) == 1:
        key, _label, name, *_ = chosen[0]
        out.update(current_flow=f"treatment_{key}", medical_action=name, _treatment_key=key,
                   treatment_plan_summary=summaries[key] + (f"\n{stay}" if stay else ""))
        return
    out.update(current_flow="treatment_combined", _treatment_key="combined",
               medical_action=" + ".join(o[2] for o in chosen))
    parts = ["🎗️ **العلاج:** " + " + ".join(o[1].split(" ", 1)[1] for o in chosen)]
    for key, label, *_ in chosen:
        icon, short = label.split(" ", 1)
        parts.append(f"{icon} **{short}**\n{summaries[key]}")
    out["treatment_plan_summary"] = "\n\n".join(parts + ([stay] if stay else []))


_SPECIAL = {
    "new_consult": _new_consult, "appointment_reschedule": _reschedule,
    "appointment_booking": _booking, "final_consult": _final_consult, "radiology": _radiology,
    "anesthesia_consult": _anesthesia,
    "endoscopy": _endoscopy, "rehab": _rehab, "dialysis": _dialysis, "oncology": _oncology,
}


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
