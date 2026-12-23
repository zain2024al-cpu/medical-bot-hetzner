"""ربط أقسام الشاشات (عربية) بأقسام قائمة الأطباء (إنجليزية بمئات الصيغ).

مفتاح القاموس = اسم القسم كما يختاره المترجم. القيمة: نمط يُبحث عنه في الاسم
الإنجليزي، ومعه اختيارياً نمط استبعاد. الطبيب المسجّل بقسم مركّب
(«Nephrology & Urology») يظهر في القسمين.

⚠️ قسم جديد في PREDEFINED_DEPARTMENTS/DIRECT_DEPARTMENTS يجب أن يُضاف هنا، وإلا
ظهر بلا أطباء — tests/test_department_doctors.py يفشل إن نُسي.
"""
import re

_PED = r"pa?ediatric"
_ADULT = r"^(clinical director |consultant )?(pa?ediatric|neonat)"     # أقسام الأطفال لها فروعها
_EYE = r"^ophthalmology|general ophthalm|comprehensive ophthalm|"      # طبيب العيون العام في كل فروعها

_RULES: dict[str, tuple] = {
    # ── الجراحة
    "الجراحة العامة": (r"general surgery|general (&|and) .*(surg|gastro)|minimally invasive|minimal access|bariatric", _ADULT),
    "جراحة العظام": (r"orthop|\bspine|arthroscop|arthroplast|joint|shoulder|hand surgery|sports", _ADULT),
    "جراحة التجميل": (r"\bplastic|cosmetic|aesthetic", _ADULT),
    "جراحة الأورام": (r"surgical\b.*oncolog|oncology surgery|onco-surgery|head & neck|breast|cancer|\buro-? ?onco"
                      r"|gyna?ecolog\w* onco|orthop\w+ onco", _ADULT + r"|^ent\b"),
    "جراحة القلب": (r"cardiac (transplant )?surgery|cardio ?thoracic|cardiovascular|ctvs|heart (&|and) lung|heart-lung", _ADULT),
    "جراحة الصدر": (r"thoracic|ctvs", _ADULT),
    "جراحة المخ والأعصاب": (r"neuro ?surg|neurointerventional|neuro & spine|neuroscience", _ADULT),
    "جراحة المسالك البولية": (r"\burolog|\buro-? ?onco|androlog|renal transplant", _ADULT),
    "جراحة الجهاز الهضمي": (r"surgical gastro|\bgi\b.*surg|colon", _ADULT),
    "جراحة الأوعية الدموية": (r"\bvascular", _ADULT),
    "جراحة الكبد والقنوات الصفراوية": (r"liver|hepatobil|\bhpb\b|\bhbp\b", _ADULT + r"|ana?esth"),
    "جراحة الوجه والفكين": (r"maxillofacial", None),
    # ── الباطنية
    "باطنية عامة": (r"internal medicine|general medicine|family medicine|geriatric|physician / |general physician", _ADULT),
    "باطنية الجهاز الهضمي": (r"gastro|endoscop|\bibd\b", _ADULT + r"|surgical gastro"),
    "باطنية الجهاز التنفسي والصدر": (r"pulmon|respirat|chest|sleep|lung", _ADULT),
    "الغدد الصماء والسكري": (r"endocrin|diabet", _ADULT + r"|gyna?ecolog"),
    "باطنية المخ والأعصاب": (r"neurolog|neuroscience|epilep|stroke", _ADULT),
    "باطنية الأورام": (r"medical\b.*oncolog|^oncology$|ha?emato\w*\b.*oncolog", _ADULT),
    "باطنية الكلى": (r"nephrolog|kidney|renal", _ADULT + r"|patholog"),
    "باطنية القلب": (r"cardiology|cardiac sciences|electrophysiol", _ADULT),
    "باطنية الصدر": (r"pulmon|respirat|chest|sleep|lung", _ADULT),
    "باطنية الكبد": (r"hepatolog|hepato-|liver", _ADULT + r"|ana?esth|surg"),
    "أمراض الدم": (r"ha?emato|bone marrow|\bbmt\b", _ADULT),
    "الأمراض المعدية": (r"infectio", None),
    "الروماتيزم والمناعة": (r"rheumat|immunolog", _ADULT),
    # ── العيون
    "عيون - القرنية وتصحيح النظر": (_EYE + r"cornea|refractive", None),
    "عيون - الشبكية والجسم الزجاجي": (_EYE + r"retin|vitreo|uvea|uveitis|ocular oncology", None),
    "عيون - الجلوكوما وضغط العين": (_EYE + r"glaucoma", None),
    "عيون - المياه البيضاء والعدسات": (_EYE + r"cataract", None),
    "عيون - العصب البصري": (_EYE + r"neuro ophthalm", None),
    "عيون - تجميل": (_EYE + r"oculoplast|orbit|lacrimal", None),
    "عيون - أطفال وحول": (_EYE + _PED + r" ophthalm|strabismus|prematurity", None),
    "عيون - إعادة التأهيل البصري": (_EYE + r"low vision|vision rehab", None),
    # ── الأطفال
    "أطفال - عام": (r"\bpa?ediatrics\b|pa?ediatrician|general pa?ediatric|neonat", r"pa?ediatrics? .*(ortho|surg)"),
    "أطفال - جراحة": (_PED + r".*(surg|ortho|\bent\b)", None),
    "أطفال - مخ وأعصاب": (_PED + r".*neuro|neukids", None),
    "أطفال - قلب": (_PED + r".*cardi", None),
    "أطفال - كلى ومسالك": (_PED + r".*(nephro|\burolog|renal)", None),
    "أطفال - دم وأورام": (_PED + r".*(ha?emat|onco|bone marrow|\bbmt\b)", None),
    "أطفال - غدد": (_PED + r".*endocrin", None),
    "أطفال - جهاز تنفسي وصدر": (_PED + r".*(pulmon|respirat)", None),
    "أطفال - جهاز هضمي": (_PED + r".*(gastro|hepat)", None),
    "أطفال - روماتيزم وأمراض مناعية": (_PED + r".*(rheumat|immunolog)", None),
    "أطفال - أمراض وراثية وجينات": (r"genetic", None),
    "أطفال - طوارئ": (_PED + r".*emergency", None),
    "أطفال - عناية مركزة": (_PED + r".*(intensi|picu|critical)|neonatal intensive", None),
    # ── الأقسام المباشرة
    "الأذن والأنف والحنجرة": (r"\bent\b|head & neck surgery", None),
    "الأمراض الجلدية": (r"dermat|cosmetology", None),
    "النساء والتوليد": (r"obstet|gyna?ecolog|\bobg\b|fetal|\bivf\b|fertil", None),
    "الطب النووي": (r"nuclear", None),
    "طب الأسنان": (r"dental|dentist|maxillofacial", None),
    "العلاج الطبيعي وإعادة التأهيل": (r"physiother|physical medicine|rehab", None),
    "علاج وإدارة الألم": (r"\bpain\b|palliative", None),
    "الطب النفسي": (r"psychiat|psycholog|mental", None),
    "الطوارئ": (r"emergency", _ADULT),
    "التخدير": (r"ana?esthe", None),
    "العناية المركزة": (r"critical care|intensive|\bicu\b", _ADULT),
    "العلاج الإشعاعي": (r"radiation|radiotherap", None),
    "التغذية": (r"nutrition|dietet", None),
}
_COMPILED = {k: (re.compile(i), re.compile(x) if x else None) for k, (i, x) in _RULES.items()}


def _parts(name: str) -> list[str]:
    return [" ".join(p.split()).casefold() for p in (name or "").split("|") if p.strip()]


def is_known(ui_name: str) -> bool:
    return any(p in _COMPILED for p in _parts(ui_name))


def matches(ui_name: str, db_name: str) -> bool:
    """هل قسم الطبيب المسجّل يتبع القسم الذي اختاره المترجم؟"""
    ui, db = _parts(ui_name), _parts(db_name)
    if set(ui) & set(db):
        return True
    for key in ui:
        inc, exc = _COMPILED.get(key, (None, None))
        if inc and any(inc.search(p) and not (exc and exc.search(p)) for p in db):
            return True
    return False
