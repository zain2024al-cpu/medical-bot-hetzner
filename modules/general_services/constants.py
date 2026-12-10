# modules/general_services/constants.py

from shared.multiselect import Option

# ── Staff (specialist) ────────────────────────────────────────────────────────
# ✅ لم تعد قائمة ثابتة هنا. قائمة المختصين تُشتَقّ الآن من **الصلاحيات**
# (من مُنح وحدة "general_services" من إدارة الوصول) — انظر
# modules/general_services/staff.py::get_staff_map.
#
# كانت `STAFF_MAP` قاموساً باسمين مكتوبين في الكود ("رضاء"، "علي صالح")،
# فأي موظف جديد يستلزم تعديل الكود ونشراً، وأي موظف يغادر يبقى اسمه
# ظاهراً. الآن: الموافقة على الطلب + كتابة الاسم + فتح صلاحية الخدمات
# العامة ⇒ يظهر الاسم تلقائياً، وسحب الصلاحية يُخفيه.

# ── Escort entity ("الجهة الموصلة") options ──────────────────────────────────
# الجهة التي أوصلت المريض/المرافق. تُستخدَم في **الواصلين والمغادرين معاً**
# (مصدر واحد لكليهما) بعد حذف HOSPITAL_MAP العربية القديمة التي كانت خاصة
# بالمغادرين — كان لكل شاشة قائمة مستقلة بتسميات مختلفة لنفس المستشفيات.
#
# خيار "أخرى" يُبقي مسار الكتابة اليدوية عاملاً لأي جهة خارج القائمة.
ESCORT_ENTITY_MAP: dict[str, str] = {
    "ee_manipal": "Manipal Hospital",
    "ee_aster":   "Aster Hospital",
    "ee_fortis":  "Fortis Hospital",
    "ee_sakra":   "Sakra Hospital",
    "ee_sparsh":  "Sparsh Hospital",
    "ee_apollo":  "Apollo Hospital",
    "ee_kims":    "Kims Hospital",
}

# مُعرّف خيار "أخرى" — يفتح شاشة الكتابة اليدوية بدل الحفظ المباشر.
ESCORT_ENTITY_OTHER_ID = "ee_other"

# ── City ("المدينة") options ─────────────────────────────────────────────────
# مدينة إقامة المريض — تُسأل في الواصلين بعد تاريخ الوصول، ويرثها المرافقون
# والمغادرة. تُحفَظ **التسمية** نفسها (لا المعرِّف) في ArrivalPatient.city
# ليظهر النص كما هو في التقارير بلا جدول ترجمة. "أخرى" ⇒ كتابة يدوية.
CITY_MAP: dict[str, str] = {
    "city_blr": "بنغالور",
    "city_maa": "تشناي",
}
CITY_OTHER_ID = "city_other"
# تسمية ما لا مدينة له (سجلات أقدم من الحقل، أو تخطٍّ) في التقارير.
CITY_UNKNOWN_LABEL = "غير محددة"

# ── Public service type options (multiselect) ─────────────────────────────────
PUBLIC_SERVICE_OPTIONS: list[Option] = [
    Option(id="ps_visa",      label="معاملة تأشيرة"),
    Option(id="ps_medical",   label="متابعة طبية"),
    Option(id="ps_transport", label="نقل ومواصلات"),
    Option(id="ps_housing",   label="سكن وإقامة"),
    Option(id="ps_financial", label="شؤون مالية"),
    Option(id="ps_insurance", label="تأمين صحي"),
    Option(id="ps_document",  label="معاملة وثيقة"),
    Option(id="ps_other",     label="أخرى"),
]
