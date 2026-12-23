# ================================================
# db/models.py
# 🔹 SQLite Database Models - Pure SQLAlchemy
# ================================================

import logging
from datetime import datetime, date, timedelta, timezone
from typing import Optional
from sqlalchemy import Column, Integer, String, Boolean, DateTime, Date, Text, Float, ForeignKey, UniqueConstraint, create_engine
from sqlalchemy.ext.declarative import declarative_base

logger = logging.getLogger(__name__)


def _now_ist_naive():
    """التوقيت المحلي IST (UTC+5:30) بدون tzinfo - لحفظ report_date"""
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("Asia/Kolkata")).replace(tzinfo=None)
    except Exception:
        ist = timezone(timedelta(hours=5, minutes=30))
        return datetime.now(timezone.utc).astimezone(ist).replace(tzinfo=None)

Base = declarative_base()

# ================================================
# User / Translator Model
# ================================================

class User(Base):
    """User/Translator model"""
    __tablename__ = "users"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    tg_user_id = Column(Integer, unique=True, nullable=True, index=True)
    chat_id = Column(Integer, nullable=True)
    first_name = Column(String(255), nullable=True)
    last_name = Column(String(255), nullable=True)
    full_name = Column(String(255), nullable=True)
    username = Column(String(255), nullable=True)
    phone_number = Column(String(50), nullable=True)
    email = Column(String(255), nullable=True)
    role = Column(String(50), default="user", nullable=True)
    status = Column(String(50), default="pending", nullable=True)
    is_approved = Column(Boolean, default=False, index=True, nullable=True)
    is_admin = Column(Boolean, default=False, nullable=True)
    is_active = Column(Boolean, default=True, index=True, nullable=True)
    is_suspended = Column(Boolean, default=False, nullable=True)
    suspension_reason = Column(Text, nullable=True)
    suspended_at = Column(DateTime, nullable=True)
    registration_date = Column(DateTime, default=datetime.utcnow, nullable=True)
    last_active = Column(DateTime, default=datetime.utcnow, nullable=True)
    total_reports = Column(Integer, default=0, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, index=True, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=True)


class TranslatorDirectory(Base):
    __tablename__ = "translators"
    
    translator_id = Column(Integer, primary_key=True)
    name = Column(String(255), nullable=True, index=True)


# ================================================
# Patient Model
# ================================================

class Patient(Base):
    """Patient model"""
    __tablename__ = "patients"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    full_name = Column(String(255), nullable=True, index=True)
    file_number = Column(String(100), nullable=True, index=True)
    phone_number = Column(String(50), nullable=True)
    age = Column(Integer, nullable=True)
    disease = Column(Text, nullable=True)
    nationality = Column(String(100), nullable=True)
    # ✅ نوع ظهور المريض:
    #   NULL أو "general" → يظهر في كل شاشات اختيار المرضى (السلوك الحالي).
    #   "pharmacy_only"   → يظهر فقط داخل 💊 صرف الأدوية و🩺 المستلزمات الطبية.
    # كل المرضى الحاليين NULL تلقائياً = general، فلا يتغيّر أي سلوك قائم.
    patient_type = Column(String(30), nullable=True, index=True)
    # ✅ ربط المرافق بمريضه. كان النوعان "companion"/"companion_parent" يُسجَّلان
    # بلا أي رابط بينهما إطلاقاً — أي أن "مرافقي هذا المريض" معلومة لم تكن
    # موجودة في القاعدة رغم أن الأدمن يُدخلهم معاً في تدفق واحد. بدونها كان
    # تدفق الواصلين مضطراً لسؤال "هل يوجد مرافق؟" ثم اختيار كل مرافق يدوياً
    # من قائمة كل المرافقين في النظام.
    companion_of_id = Column(Integer, nullable=True, index=True)
    # ✅ اسم أضافه الإداري عبر "مريض جديد مع مرافقين" ولم يُستخدَم بعد في
    # تقرير "🛬 الوصول" فعلي — True عند الإنشاء، يُضبَط False تلقائياً عند
    # تأكيد دفعة وصول تستخدم هذا الاسم. يُستخدَم لعرض "📋 الأسماء المعلّقة"
    # في بوت الخدمات العامة. لا علاقة له بـ patient_type="general".
    pending_arrival = Column(Boolean, default=False, nullable=True)
    # ✅ أرشفة "ناعمة" للمريض المسافر: تاريخ تحديده كمسافر عبر شاشة
    # "🧳 أرشيف المسافرين" في الأدمن. NULL = مقيم/نشط (السلوك الافتراضي لكل
    # المرضى الحاليين، فلا يتغيّر أي سلوك قائم).
    #
    # ⚠️ الغرض: إخفاء الاسم من **قوائم اختيار المرضى** فقط، مع الإبقاء على
    # الصف وكل بياناته التاريخية سليمة تماماً (التقارير والإحصائيات تقرأ
    # `Report` و`get_patient_by_id/by_name` ولا تمرّ بفلتر الأرشفة إطلاقاً)
    # — لأن الحذف الفعلي كان سيُفقد بيانات التقارير المرتبطة به.
    #
    # اختير عمود تاريخ لا Boolean عمداً: يحمل معلومة "متى سافر" (مفيدة
    # للإحصائيات لاحقاً) والصدق/الكذب مشتقّ منه مباشرة (NULL = غير مؤرشف).
    archived_at = Column(DateTime, nullable=True, index=True)
    # ✅ مريض **قديم** أُدخِل يدوياً لبوتَي الخدمات والإقامة عبر شاشة
    # "🏠 الحالات الموجودة" في الأدمن (لم يمرّ بتدفق "🛬 الوصول" لأنه كان
    # هنا قبل تفعيل الوحدتين). NULL = لم يُدخَل بعد.
    #
    # ⚠️ لماذا علَم مستقل ولا يُغيَّر `patient_type` إلى "companion_parent":
    # تغيير النوع كان سيكسر تصنيف المرضى الحاليين تصنيفاً حقيقياً — مريض
    # `chennai` مثلاً يختفي من قسم "🏙️ تقارير تشناي" ويظهر خطأً في التقارير
    # الاعتيادية، ومريض `pharmacy_only` يخرج من قصره على الصيدلية. العلَم
    # المستقل يُبقي النوع الأصلي سليماً تماماً ويُضاف إليه الظهور في
    # "🔧 الخدمات العامة" فقط (انظر `_type_visible` في patient_selector).
    gs_onboarded_at = Column(DateTime, nullable=True, index=True)
    # 🚪 خروج المريض (سفر/وفاة) — 2026-12-12. archived_at يبقى علَم «مخفي» (الوفاة فقط)؛
    # هذه تفاصيله: النوع والتاريخ والمرافقون المغادرون معه ومن سجّله، و
    # exit_documented_at = متى وثّق بوت الخدمات المغادرة (NULL = بانتظار التوثيق).
    exit_type = Column(String(20), nullable=True, index=True)   # traveled | deceased
    exit_date = Column(String(20), nullable=True)               # YYYY-MM-DD
    exit_note = Column(Text, nullable=True)
    exit_by = Column(Integer, nullable=True)
    exit_by_name = Column(String(255), nullable=True)
    exit_companions = Column(Text, nullable=True)               # JSON list of names
    exit_documented_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, index=True, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=True)


# ================================================
# Hospital Model
# ================================================

class Hospital(Base):
    """Hospital model"""
    __tablename__ = "hospitals"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255), nullable=True, index=True)
    address = Column(Text, nullable=True)
    # ✅ مدينة المستشفى — تفصل قوائم المستشفيات بين الأقسام:
    #   "chennai" → يظهر في قسم «🏙️ تقارير تشناي» حصراً
    #   NULL/غيرها → القوائم الاعتيادية (بنغالور وغيرها) كما كان
    # الفراغ في السجلات القديمة يُعامَل تلقائياً كـ"غير تشناي"، مع
    # استنتاج احتياطي من الاسم (يحوي "chennai") للسجلات التي أُضيفت
    # قبل وجود هذا العمود.
    city = Column(String(50), nullable=True, index=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=True)


# ================================================
# Department Model
# ================================================

class Department(Base):
    """Department model"""
    __tablename__ = "departments"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255), nullable=True, index=True)
    hospital_id = Column(Integer, ForeignKey("hospitals.id"), nullable=True)
    hospital_name = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=True)


# ================================================
# Doctor Model
# ================================================

class Doctor(Base):
    """Doctor model"""
    __tablename__ = "doctors"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255), nullable=True, index=True)
    full_name = Column(String(255), nullable=True)
    specialty = Column(String(255), nullable=True)
    department_id = Column(Integer, ForeignKey("departments.id"), nullable=True)
    hospital_id = Column(Integer, ForeignKey("hospitals.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=True)


# ================================================
# Report Model
# ================================================

class Report(Base):
    """Medical Report model"""
    __tablename__ = "reports"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    
    # Foreign Keys (all nullable for flexibility)
    translator_id = Column(Integer, nullable=True, index=True)
    patient_id = Column(Integer, nullable=True, index=True)
    hospital_id = Column(Integer, nullable=True)
    department_id = Column(Integer, nullable=True)
    doctor_id = Column(Integer, nullable=True)
    
    # Denormalized fields for fast access (all nullable)
    translator_name = Column(String(255), nullable=True)
    patient_name = Column(String(255), nullable=True, index=True)
    patient_file_number = Column(String(100), nullable=True)
    patient_phone = Column(String(50), nullable=True)
    patient_age = Column(Integer, nullable=True)
    patient_disease = Column(Text, nullable=True)
    patient_nationality = Column(String(100), nullable=True)
    hospital_name = Column(String(255), nullable=True)
    department = Column(String(255), nullable=True, index=True)
    doctor_name = Column(String(255), nullable=True)
    specialty = Column(String(255), nullable=True)
    
    # Report details
    visit_date = Column(DateTime, nullable=True)
    visit_time = Column(String(50), nullable=True)
    report_date = Column(DateTime, default=_now_ist_naive, nullable=True, index=True)
    
    # Medical details
    medical_action = Column(String(255), nullable=True)
    complaint_text = Column(Text, nullable=True)
    doctor_decision = Column(Text, nullable=True)
    case_status = Column(String(255), nullable=True)
    diagnosis = Column(Text, nullable=True)
    treatment_plan = Column(Text, nullable=True)
    medications = Column(Text, nullable=True)
    notes = Column(Text, nullable=True)
    
    # Follow-up
    followup_date = Column(DateTime, nullable=True, index=True)
    followup_time = Column(String(50), nullable=True)
    followup_department = Column(String(255), nullable=True)
    followup_reason = Column(Text, nullable=True)
    # حقول خاصة بتأجيل الموعد
    app_reschedule_reason = Column(Text, nullable=True)
    app_reschedule_return_date = Column(DateTime, nullable=True)
    app_reschedule_return_reason = Column(Text, nullable=True)
    
    # Metadata
    status = Column(String(50), default="active", nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=True, index=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=True)
    
    # ✅ معرف المستخدم الذي أنشأ التقرير (Telegram User ID)
    submitted_by_user_id = Column(Integer, nullable=True, index=True)
    
    # ✅ معرف الرسالة في المجموعة (لحذفها لاحقاً)
    group_message_id = Column(Integer, nullable=True)
    # ✅ **المحادثة** التي نُشِرت فيها البطاقة — معرّفات الرسائل في
    # تيليجرام خاصة بكل محادثة، فبلا هذا العمود يبقى
    # `group_message_id` وحده بلا معنى: كان الكود يخمّن المحادثة من
    # `REPORTS_GROUP_ID` وهي قد تحمل **أكثر من معرّف مفصولة بفواصل**
    # ("-100…388,-100…845") فلا تصلح كـchat_id أصلاً، أو تخصّ مجموعة
    # أخرى تماماً (تشناي). يُملأ وقت النشر ويُستعمل حرفياً عند
    # التعديل/الحذف. فارغ للتقارير القديمة ⇒ يُشتَقّ كما سابقاً.
    group_chat_id = Column(String(64), nullable=True)
    
    # ✅ حقول الأشعة والفحوصات
    radiology_type = Column(String(255), nullable=True)
    radiology_delivery_date = Column(DateTime, nullable=True)
    
    # ✅ حقول العلاج الإشعاعي
    radiation_therapy_type = Column(String(255), nullable=True)
    radiation_therapy_session_number = Column(String(100), nullable=True)
    radiation_therapy_remaining = Column(String(100), nullable=True)
    radiation_therapy_recommendations = Column(Text, nullable=True)  # ملاحظات أو توصيات
    radiation_therapy_return_date = Column(DateTime, nullable=True)
    radiation_therapy_return_reason = Column(Text, nullable=True)
    radiation_therapy_final_notes = Column(Text, nullable=True)
    radiation_therapy_completed = Column(Boolean, default=False, nullable=True)
    
    # ✅ حقل رقم الغرفة والطابق
    room_number = Column(String(255), nullable=True)

    # ✅ حقول التقرير الطبي الورقي — ثلاث حالات:
    #   1 = يوجد تقرير طبي (مرفوع)
    #   2 = لم يجهز بعد (Pending — يظهر في التقارير المعلقة حتى يُرفع)
    #   0 = لا يوجد تقرير (مع سبب في no_paper_report_reason)
    #   None = لم يُسأل (مسارات مستثناة من البوابة / تقارير قديمة)
    has_paper_report = Column(Integer, nullable=True)
    no_paper_report_reason = Column(Text, nullable=True)

    # ✅ حقول وحدة المناظير (endoscopy) — خاصة بمسار "🔬 المناظير":
    #   endoscopy_type       = نوع المنظار (Colonoscopy / Upper GI Endoscopy /
    #                          Endoscopy & Colonoscopy)
    #   endoscopy_result     = نتيجة المنظار / خطة الطبيب (نص حر)
    #   endoscopy_procedures = الإجراءات التي تمت أثناء المنظار — تُخزَّن كـ JSON
    #                          (قائمة الرموز المختارة + نص "أخرى" إن وُجد)، أو
    #                          "منظار تشخيصي — بلا إجراء" عند عدم اختيار أي إجراء.
    # كلها nullable — لا تؤثر على أي مسار أو تقرير قائم.
    endoscopy_type = Column(String(100), nullable=True)
    endoscopy_result = Column(Text, nullable=True)
    endoscopy_procedures = Column(Text, nullable=True)

    # ✅ لقطة ثابتة (immutable snapshot) من حالة "خطة العلاج" وقت نشر هذا
    # التقرير تحديداً — تُستخدَم لعرض تقدُّم الجلسات/الدورات (العلاج
    # الكيماوي/الموجه/المناعي/غسيل الكلى). التعديل اللاحق على الخطة النشطة
    # (TreatmentPlan) لا يغيّر هذه اللقطة، فيبقى كل تقرير قديم يعرض الرقم
    # الصحيح تاريخياً. العلاج الإشعاعي استثناء: يُعاد استخدام أعمدته
    # القديمة (radiation_therapy_session_number/remaining) بدل هذا الحقل،
    # فتبقى بطاقة تقريره كما هي دون أي تعديل.
    treatment_plan_summary = Column(Text, nullable=True)

    # ✅ رقم الجلسة ضمن الدورة الحالية — العلاج الكيماوي فقط. كل دورة
    # كيماوي تحتوي عدة جلسات، وTreatmentPlan.current_session يتتبَّع رقم
    # **الدورة** لا الجلسة (انظر تعليق treatment_plan_summary أعلاه)، فهذا
    # عمود مستقل تماماً: رقم يدوي بلا خطة تتبعه وبلا عدّ كلي لجلسات كل
    # دورة (بطلب المستخدم صراحةً — فقط "كم رقم هذه الجلسة؟" في كل تقرير).
    chemo_session_number = Column(Integer, nullable=True)

    # ✅ 🫁 معاملة الزراعة — نوع إجراء يظهر حصراً في قسم "الرعاية الصحية -
    # تشناي". لا خطة علاجية ولا مريض طبي بالمعنى المعتاد؛ معاملة إدارية/
    # قانونية مرتبطة بزراعة عضو. nullable بالكامل — لا تؤثر على أي مسار آخر.
    #   transplant_type    = "زراعة كبد" / "زراعة كلى"
    #   transplant_parties = الجهات المختارة مدموجة بفاصل، مثال: "المحكمة، المحامي"
    #   transplant_details = تفاصيل المعاملة (نص حر يدوي)
    transplant_type = Column(String(100), nullable=True)
    transplant_parties = Column(Text, nullable=True)
    transplant_details = Column(Text, nullable=True)

    # ✅ أعمدة مستقلة لحقول كانت تُدمَج سابقاً في نص doctor_decision واحد
    # مركّب (بعلامات عربية) لأنواع الإجراءات "القديمة" — عملية/خروج من
    # المستشفى/ترقيد/طوارئ (فرع الترقيد)/علاج طبيعي/أجهزة تعويضية/استشارة
    # مع قرار عملية. الدمج النصي كان يتطلب إعادة تحليل النص عند كل فتح
    # لشاشة التعديل بعد النشر (نمط جذري موثَّق في MAINTENANCE_LOG.md)،
    # وسبَّب أخطاء فعلية (حقول تختفي/تُقرأ من عمود خاطئ). كل حقل الآن
    # عموده الخاص — nullable بالكامل، لا يؤثر على أي مسار أو تقرير قائم.
    operation_details = Column(Text, nullable=True)
    operation_name_en = Column(String(255), nullable=True)
    success_rate = Column(String(50), nullable=True)
    benefit_rate = Column(String(50), nullable=True)
    admission_reason = Column(Text, nullable=True)
    discharge_type = Column(String(100), nullable=True)
    admission_summary = Column(Text, nullable=True)
    therapy_details = Column(Text, nullable=True)
    device_details = Column(Text, nullable=True)
    admission_notes = Column(Text, nullable=True)
    admission_type = Column(String(100), nullable=True)


# ================================================
# Schedule Model
# ================================================

class Schedule(Base):
    """Schedule image tracking"""
    __tablename__ = "schedules"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    translator_id = Column(Integer, nullable=True, index=True)
    translator_name = Column(String(255), nullable=True)
    file_path = Column(String(500), nullable=True)
    upload_date = Column(DateTime, default=datetime.utcnow, nullable=True)
    extracted_text = Column(Text, nullable=True)
    status = Column(String(50), default="active", nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=True)


# ================================================
# Followup Model
# ================================================

class Followup(Base):
    """Follow-up appointment tracking"""
    __tablename__ = "followups"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    report_id = Column(Integer, nullable=True)
    patient_id = Column(Integer, nullable=True)
    patient_name = Column(String(255), nullable=True)
    patient_phone = Column(String(50), nullable=True)
    followup_date = Column(DateTime, nullable=True, index=True)
    department = Column(String(255), nullable=True)
    translator_id = Column(Integer, nullable=True, index=True)
    translator_name = Column(String(255), nullable=True)
    status = Column(String(50), default="pending", nullable=True, index=True)
    reminder_sent = Column(Boolean, default=False, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=True)


# ================================================
# User Activity Model
# ================================================

class UserActivity(Base):
    """User activity tracking"""
    __tablename__ = "user_activity"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, nullable=True, index=True)
    activity_type = Column(String(100), nullable=True, index=True)
    details = Column(Text, nullable=True)
    timestamp = Column(DateTime, default=datetime.utcnow, nullable=True, index=True)


# ================================================
# Healthcare — Wound Care Records
# ================================================

class WoundRecord(Base):
    """Wound care record created by the healthcare module — official 11-step workflow."""
    __tablename__ = "wound_records"

    id                       = Column(Integer, primary_key=True, autoincrement=True)
    patient_id               = Column(Integer, nullable=True, index=True)
    patient_name             = Column(String(255), nullable=True, index=True)
    medical_departments_json = Column(Text, nullable=True)           # JSON list of dept labels
    operation_name           = Column(String(500), nullable=True)    # اسم العملية (free text)
    phase                    = Column(String(100), nullable=True)     # phase key e.g. "phase_pre_op"
    phase_label              = Column(String(255), nullable=True)    # e.g. "قبل العملية"
    condition_description    = Column(Text, nullable=True)           # وصف الحالة
    supplies_json            = Column(Text, nullable=True)           # JSON list of supply labels
    image_file_ids           = Column(Text, nullable=True)           # JSON list of Telegram file_ids
    image_count              = Column(Integer, default=0, nullable=True)
    notes                    = Column(Text, nullable=True)
    specialist_name          = Column(String(255), nullable=True)    # healthcare specialist name
    created_by               = Column(Integer, nullable=True, index=True)  # tg_user_id
    created_at               = Column(DateTime, default=datetime.utcnow, index=True, nullable=True)
    updated_at               = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=True)


# ================================================
# RBAC — Module Access Control
# ================================================

class UserModuleAccess(Base):
    """
    Per-user module activation records.
    One row per (tg_user_id, module_key); soft-delete via is_active.
    """
    __tablename__ = "user_module_access"
    __table_args__ = (
        UniqueConstraint("tg_user_id", "module_key", name="uq_user_module"),
    )

    id         = Column(Integer, primary_key=True, autoincrement=True)
    tg_user_id = Column(Integer, nullable=False, index=True)
    module_key = Column(String(100), nullable=False)
    granted_by = Column(Integer, nullable=True)    # admin tg_user_id who granted
    granted_at = Column(DateTime, default=datetime.utcnow, nullable=True)
    revoked_by = Column(Integer, nullable=True)    # admin tg_user_id who revoked
    revoked_at = Column(DateTime, nullable=True)
    is_active  = Column(Boolean, default=True, nullable=False, index=True)


# ================================================
# Healthcare — Medical Follow-up Records
# ================================================

class MedicalFollowupRecord(Base):
    """Medical follow-up and therapeutic procedure records — official 11-step workflow."""
    __tablename__ = "medical_followup_records"

    id                       = Column(Integer, primary_key=True, autoincrement=True)
    patient_id               = Column(Integer, nullable=True, index=True)
    patient_name             = Column(String(255), nullable=True, index=True)
    medical_departments_json = Column(Text, nullable=True)    # JSON list of dept labels
    procedure_type_json      = Column(Text, nullable=True)    # JSON list of procedure type labels
    complaint_labels_json    = Column(Text, nullable=True)    # JSON list of complaint labels
    vitals_temp              = Column(String(50), nullable=True)   # درجة الحرارة
    vitals_bp                = Column(String(50), nullable=True)   # ضغط الدم
    vitals_pulse             = Column(String(50), nullable=True)   # النبض
    vitals_spo2              = Column(String(50), nullable=True)   # SpO2
    meds_supply_labels_json  = Column(Text, nullable=True)    # JSON list of med/supply labels
    image_file_ids           = Column(Text, nullable=True)    # JSON list of Telegram file_ids
    image_count              = Column(Integer, default=0, nullable=True)
    notes                    = Column(Text, nullable=True)
    specialist_name          = Column(String(255), nullable=True)
    created_by               = Column(Integer, nullable=True, index=True)
    created_at               = Column(DateTime, default=datetime.utcnow, index=True, nullable=True)
    updated_at               = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=True)


# ================================================
# Healthcare — Medication Dispensing Records
# ================================================

class MedicationRecord(Base):
    """Medication dispensing records."""
    __tablename__ = "medication_records"

    id                       = Column(Integer, primary_key=True, autoincrement=True)
    patient_id               = Column(Integer, nullable=True, index=True)
    patient_name             = Column(String(255), nullable=True, index=True)
    medical_departments_json = Column(Text, nullable=True)     # JSON list of medical specialty labels
    # عدد الأصناف — نص حر (رقم و/أو حروف) يسمح بتوضيح كل صنف، مثل: "بنادول 5، شاش 3".
    # SQLite لا يفرض نوعاً صارماً على الأعمدة (type affinity)، فالقيم النصية القديمة
    # والجديدة تُخزَّن وتُقرأ بأمان دون أي ترحيل (migration) للبيانات الحالية.
    item_count               = Column(String(255), default=None, nullable=True)
    dispense_source          = Column(String(50), nullable=True)           # الصيدلية / المخزن
    image_file_ids           = Column(Text, nullable=True)
    image_count              = Column(Integer, default=0, nullable=True)
    notes                    = Column(Text, nullable=True)
    specialist_name          = Column(String(255), nullable=True)
    created_by               = Column(Integer, nullable=True, index=True)
    created_at               = Column(DateTime, default=datetime.utcnow, index=True, nullable=True)
    updated_at               = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=True)


# ================================================
# Healthcare — Medical Supplies Records
# ================================================

class SuppliesRecord(Base):
    """Medical supplies dispensing records (mirrors MedicationRecord structure)."""
    __tablename__ = "supplies_records"

    id                       = Column(Integer, primary_key=True, autoincrement=True)
    patient_id               = Column(Integer, nullable=True, index=True)
    patient_name             = Column(String(255), nullable=True, index=True)
    medical_departments_json = Column(Text, nullable=True)     # JSON list of medical specialty labels
    # عدد الأصناف — نص حر (انظر التعليق في MedicationRecord أعلاه لنفس السبب).
    item_count               = Column(String(255), default=None, nullable=True)
    dispense_source          = Column(String(50), nullable=True)           # الصيدلية / المخزن
    image_file_ids           = Column(Text, nullable=True)
    image_count              = Column(Integer, default=0, nullable=True)
    notes                    = Column(Text, nullable=True)
    specialist_name          = Column(String(255), nullable=True)
    created_by               = Column(Integer, nullable=True, index=True)
    created_at               = Column(DateTime, default=datetime.utcnow, index=True, nullable=True)
    updated_at               = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=True)


# ================================================
# Healthcare — Pharmacy Financial Records
# ================================================

class PharmacyFinancialRecord(Base):
    """
    البيانات المالية المرتبطة 1:1 بعملية صرف محدَّدة (MedicationRecord أو
    SuppliesRecord) كانت جهة صرفها "الصيدلية". بدون ForeignKey (نفس نمط
    المشروع) — source_type/source_record_id يُحلّان عبر استعلام صريح.
    """
    __tablename__ = "pharmacy_financial_records"

    id               = Column(Integer, primary_key=True, autoincrement=True)
    source_type       = Column(String(20), nullable=False, index=True)   # "medication" | "supplies"
    source_record_id  = Column(Integer, nullable=False, index=True)      # MedicationRecord.id / SuppliesRecord.id
    invoice_number    = Column(String(100), nullable=True)               # رقم الفاتورة
    expense_item      = Column(String(255), nullable=True)               # بند الصرف
    invoice_total     = Column(Float, nullable=True)                     # إجمالي الفاتورة
    discount_percent  = Column(Float, nullable=True)                     # نسبة التخفيض %
    discount_amount   = Column(Float, nullable=True)                     # مبلغ الخصم (محسوب في بايثون)
    net_amount        = Column(Float, nullable=True)                     # صافي المبلغ (محسوب في بايثون)
    # ✅ تصنيف المسير عند الطباعة — لا علاقة له بحساب المبلغ:
    #   "A" = نسبة ثابتة (22%) | "B" = نسبة مختلفة | "C" = إخلاء لجهة أخرى
    manifest_type     = Column(String(5), nullable=True)
    created_by        = Column(Integer, nullable=True, index=True)
    created_at        = Column(DateTime, default=datetime.utcnow, index=True, nullable=True)
    updated_at        = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=True)
    # ✅ حذف ناعم للفاتورة: تختفي من مسير الإخلاء عند الطباعة ومن قائمة
    # التقارير المالية، لكن يبقى صفّها في القاعدة للتدقيق (بيانات مالية
    # لا تُمحى فعلياً). بعد الحذف يمكن إدخال فاتورة جديدة لنفس عملية الصرف.
    is_deleted        = Column(Boolean, default=False, nullable=True, index=True)
    deleted_by        = Column(Integer, nullable=True)
    deleted_at        = Column(DateTime, nullable=True)

    def __repr__(self):
        return f"<PharmacyFinancialRecord(id={self.id}, {self.source_type}#{self.source_record_id}, net={self.net_amount})>"


# ================================================
# Healthcare — Other / Miscellaneous Records
# ================================================

class OtherHealthcareRecord(Base):
    """Catch-all healthcare record for miscellaneous actions."""
    __tablename__ = "other_healthcare_records"

    id              = Column(Integer, primary_key=True, autoincrement=True)
    patient_id      = Column(Integer, nullable=True, index=True)
    patient_name    = Column(String(255), nullable=True, index=True)
    action_ids      = Column(Text, nullable=True)       # JSON list of action IDs
    action_labels   = Column(Text, nullable=True)       # JSON list of display labels
    image_file_ids  = Column(Text, nullable=True)
    image_count     = Column(Integer, default=0, nullable=True)
    notes           = Column(Text, nullable=True)
    specialist_name = Column(String(255), nullable=True)
    created_by      = Column(Integer, nullable=True, index=True)
    created_at      = Column(DateTime, default=datetime.utcnow, index=True, nullable=True)
    updated_at      = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=True)


# ================================================
# General Services — Arrival Batches
# ================================================

class ArrivalBatch(Base):
    """Header record for one arrival batch (a group of patients arriving together)."""
    __tablename__ = "gs_arrival_batches"

    id               = Column(Integer, primary_key=True, autoincrement=True)
    hospital_id      = Column(String(50),  nullable=True)
    hospital_label   = Column(String(255), nullable=True)
    specialist_id    = Column(String(50),  nullable=True)
    specialist_label = Column(String(255), nullable=True)
    patient_count    = Column(Integer, default=0, nullable=True)
    created_by       = Column(Integer, nullable=True, index=True)
    created_at       = Column(DateTime, default=datetime.utcnow, index=True, nullable=True)


class ArrivalPatient(Base):
    """One patient within an arrival batch."""
    __tablename__ = "gs_arrival_patients"

    id                  = Column(Integer, primary_key=True, autoincrement=True)
    batch_id            = Column(Integer, nullable=True, index=True)
    name                = Column(String(255), nullable=True, index=True)
    visa_expiry         = Column(String(50),  nullable=True)
    has_companion       = Column(Boolean, default=False, nullable=True)
    passport_file_id    = Column(String(255), nullable=True)
    visa_file_id        = Column(String(255), nullable=True)
    residence_file_id   = Column(String(255), nullable=True)
    residence_expiry    = Column(String(50),  nullable=True)
    notes               = Column(Text, nullable=True)
    arrival_status      = Column(String(20), default="active", nullable=True)
    departure_record_id = Column(Integer, nullable=True)
    created_at          = Column(DateTime, default=datetime.utcnow, nullable=True)
    # ✅ حقول فردية إضافية (جولة توسيع تدفق الواصلين — اختيار إلزامي من السجل)
    arrival_date        = Column(String(50),  nullable=True)
    passport_expiry     = Column(String(50),  nullable=True)
    entry_stamp_file_id = Column(String(255), nullable=True)
    tickets_file_id     = Column(String(255), nullable=True)
    services_provided   = Column(Text, nullable=True)
    escort_entity       = Column(String(255), nullable=True)
    residence_address   = Column(Text, nullable=True)
    # ✅ المختص أصبح لكل مريض (كان عموداً واحداً على ArrivalBatch للدفعة كلها)
    specialist_id       = Column(String(50),  nullable=True)
    specialist_label    = Column(String(255), nullable=True)
    # ✅ مدينة الإقامة (بنغالور/تشناي/نص يدوي) — تُسأل بعد تاريخ الوصول،
    # ومرافقو المريض يتبعونه فيها. المغادرة تقرؤها من هنا عبر
    # arrival_patient_ids (لا سؤال مكرَّر). NULL للسجلات الأقدم من الحقل
    # ⇒ تظهر في تقارير الخدمات العامة "غير محددة".
    city                = Column(String(100), nullable=True, index=True)


class ArrivalCompanion(Base):
    """Companion record attached to one ArrivalPatient."""
    __tablename__ = "gs_arrival_companions"

    id                  = Column(Integer, primary_key=True, autoincrement=True)
    patient_id          = Column(Integer, nullable=True, index=True)
    name                = Column(String(255), nullable=True)
    passport_file_id    = Column(String(255), nullable=True)
    visa_file_id        = Column(String(255), nullable=True)
    residence_file_id   = Column(String(255), nullable=True)
    residence_expiry    = Column(String(50),  nullable=True)
    created_at          = Column(DateTime, default=datetime.utcnow, nullable=True)
    # ✅ نفس الحقول الإضافية للمريض — المرافق يمر بنفس القائمة الكاملة
    arrival_date        = Column(String(50),  nullable=True)
    passport_expiry     = Column(String(50),  nullable=True)
    # ✅ لم يكن للمرافق عمود visa_expiry إطلاقاً رغم أن التدفق يسأل عنه —
    # فكانت القيمة تُكتب في residence_expiry بالخطأ (تضيع الفيزا وتُفسد
    # تاريخ الإقامة معاً). العمود موجود الآن والتدفق يكتب في مكانه الصحيح.
    visa_expiry         = Column(String(50),  nullable=True)
    entry_stamp_file_id = Column(String(255), nullable=True)
    tickets_file_id     = Column(String(255), nullable=True)
    notes               = Column(Text, nullable=True)
    services_provided   = Column(Text, nullable=True)
    escort_entity       = Column(String(255), nullable=True)
    residence_address   = Column(Text, nullable=True)


# ================================================
# General Services — Departure Records
# ================================================

class DepartureRecord(Base):
    """Single departure record — one or more patients leaving together."""
    __tablename__ = "gs_departure_records"

    id               = Column(Integer, primary_key=True, autoincrement=True)
    patients_text    = Column(Text,        nullable=True)
    hospital_id      = Column(String(50),  nullable=True)
    hospital_label   = Column(String(255), nullable=True)
    arrival_patient_ids = Column(Text,       nullable=True)   # JSON list of int
    image_file_ids   = Column(Text,        nullable=True)   # JSON list
    image_count      = Column(Integer, default=0, nullable=True)
    notes            = Column(Text,        nullable=True)
    specialist_id    = Column(String(50),  nullable=True)
    specialist_label = Column(String(255), nullable=True)
    created_by       = Column(Integer, nullable=True, index=True)
    created_at       = Column(DateTime, default=datetime.utcnow, index=True, nullable=True)
    updated_at       = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=True)
    # ✅ تاريخ المغادرة الذي **اختاره المستخدم** (اليوم/التقويم). كان يُستعمَل
    # للنشر فقط ولا يُحفَظ، فـcreated_at (لحظة الحفظ) كان المصدر الوحيد —
    # ويخطئ حين يُسجَّل السفر بأثر رجعي. NULL للسجلات القديمة ⇒ created_at.
    departure_date   = Column(DateTime, nullable=True, index=True)


# ================================================
# General Services — Public Service Records
# ================================================

class PublicServiceRecord(Base):
    """Public / administrative service record for a patient."""
    __tablename__ = "gs_public_service_records"

    id                = Column(Integer, primary_key=True, autoincrement=True)
    patient_id        = Column(Integer, nullable=True, index=True)
    patient_name      = Column(String(255), nullable=True, index=True)
    service_type_json = Column(Text,        nullable=True)   # JSON list of labels
    item_count        = Column(Integer, default=0, nullable=True)
    image_file_ids    = Column(Text,        nullable=True)   # JSON list
    image_count       = Column(Integer, default=0, nullable=True)
    notes             = Column(Text,        nullable=True)
    specialist_id     = Column(String(50),  nullable=True)
    specialist_label  = Column(String(255), nullable=True)
    created_by        = Column(Integer, nullable=True, index=True)
    created_at        = Column(DateTime, default=datetime.utcnow, index=True, nullable=True)
    updated_at        = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=True)


# ================================================
# Healthcare — Custom "أخرى" Options
# ================================================

class CustomOption(Base):
    """
    User-defined values entered via the 'أخرى' button in any healthcare multiselect.
    Saved persistently so they appear as ready-made options the next time the same
    multiselect is opened — no re-typing needed.

    context examples: "hc_department", "wc_supplies", "fu_complaint", "fu_meds_supply"
    """
    __tablename__ = "custom_options"
    __table_args__ = (
        UniqueConstraint("context", "label", name="uq_custom_option"),
    )

    id         = Column(Integer, primary_key=True, autoincrement=True)
    context    = Column(String(100), nullable=False, index=True)
    label      = Column(String(255), nullable=False)
    use_count  = Column(Integer, default=1, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=True)


# ================================================
# Additional Models
# ================================================

class Note(Base):
    """Notes"""
    __tablename__ = "notes"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, nullable=True)
    username = Column(String(255), nullable=True)
    note_text = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=True)


class InitialCase(Base):
    """Initial case tracking"""
    __tablename__ = "initial_cases"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    patient_id = Column(Integer, nullable=True)
    patient_name = Column(String(255), nullable=True)
    patient_age = Column(String(50), nullable=True)
    main_complaint = Column(Text, nullable=True)
    current_history = Column(Text, nullable=True)
    notes = Column(Text, nullable=True)
    previous_procedures = Column(Text, nullable=True)
    test_details = Column(Text, nullable=True)
    case_details = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=True)
    created_by = Column(Integer, nullable=True)
    status = Column(String(50), default="pending", nullable=True)


class Evaluation(Base):
    """Translator evaluation"""
    __tablename__ = "evaluations"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    translator_id = Column(Integer, nullable=True)
    translator_name = Column(String(255), nullable=True)
    period_start = Column(DateTime, nullable=True)
    period_end = Column(DateTime, nullable=True)
    total_reports = Column(Integer, default=0, nullable=True)
    quality_score = Column(Float, default=0.0, nullable=True)
    feedback = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=True)


# Additional models for compatibility
class DailySchedule(Base):
    """Daily schedule tracking"""
    __tablename__ = "daily_schedules"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    translator_id = Column(Integer, nullable=True)
    translator_name = Column(String(255), nullable=True)
    date = Column(DateTime, default=datetime.utcnow, nullable=True, index=True)
    shift_type = Column(String(50), nullable=True)
    notes = Column(Text, nullable=True)
    photo_file_id = Column(String(255), nullable=True)
    photo_path = Column(String(500), nullable=True)
    uploaded_by = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=True)


class DailyPatient(Base):
    """Daily patient tracking"""
    __tablename__ = "daily_patients"

    id = Column(Integer, primary_key=True, autoincrement=True)
    translator_id = Column(Integer, nullable=True)
    translator_name = Column(String(255), nullable=True)
    patient_name = Column(String(255), nullable=True)
    patient_count = Column(Integer, default=0, nullable=True)
    date = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=True)


# ================================================
# Residency — Lifecycle Management
# ================================================

class ResidencyPerson(Base):
    """
    شخص واحد في دورة حياة الإقامة — مريض أو مرافق، كلاهما بنفس الشكل
    وبحالة/صورة/تاريخ تنبيه/تاريخ انتهاء/ملف مستقلّين تماماً.

    ⚠️ نظام كامل (2026-08-15) — يحلّ محلّ ResidencyProfile/ResidencyCompanion
    (المرحلة الأولى المبسَّطة). جدول واحد موحَّد بعلاقة ذاتية بدل جدولين
    منفصلين: parent_id=None ⇒ هذا الشخص هو "المريض" (جذر الطلب)؛
    parent_id=<id> ⇒ مرافق تابع لذلك الجذر. هذا يعطي كل شخص (مريض أو
    مرافق) دورة حياة مستقلة بالكامل (قد تصدر إقامة المرافق بعد المريض
    بأيام دون أي تأثير على البقية) مع بقاء التجميع البصري ممكناً بالاستعلام.

    دورة الحالة: WAITING_ARRIVAL → ACTIVE → EXPIRY_PENDING → SUBMITTED
    → ISSUED → (تأكيد الإصدار) → ACTIVE من جديد (دورة تتكرر).
    """
    __tablename__ = "res_persons"

    id                 = Column(Integer, primary_key=True, autoincrement=True)
    parent_id          = Column(Integer, nullable=True, index=True)   # FK → res_persons.id (نفسه)
    arrival_patient_id = Column(Integer, nullable=True, index=True)
    name               = Column(String(255), nullable=False, index=True)
    status             = Column(String(30), default="WAITING_ARRIVAL", index=True)
    photo_file_id      = Column(String(255), default="")
    # تاريخ التنبيه — يدوي دائماً (لا حساب تلقائي من تاريخ الانتهاء)، لكل
    # شخص على حدة. يُصفَّر عند كل تأكيد إصدار لبدء دورة جديدة يدوياً.
    reminder_date      = Column(String(50),  default="")
    # ✅ تاريخ **آخر إصدار** للإقامة — يُدخَل يدوياً عند معالجة "🏠 معلّقات
    # من الحالات السابقة" (المريض القديم قد يملك إقامة سارية أُصدرت قبل
    # تفعيل الوحدة، فلا سجلّ إصدار لها في النظام). فارغ لمن لم يُدخَل له.
    last_issue_date    = Column(String(50),  default="")
    # يُملآن فقط عند "✅ تأكيد الإصدار"
    expiry_date        = Column(String(50),  default="")
    residency_file_id  = Column(String(255), default="")
    created_by         = Column(Integer, nullable=True, index=True)
    created_at         = Column(DateTime, default=datetime.utcnow, index=True, nullable=True)
    updated_at         = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=True)
    # ✈️ تجميد من سافر — **علامة لا حالة**: الحالة تبقى كما هي فيعود
    # الشخص إليها بالضبط عند إلغاء التجميد. حالةٌ سادسة كانت ستُضيّع
    # موضعه في دورة الحياة وتخلط «متوقّف» بـ«مرحلة عمل».
    frozen_at          = Column(DateTime, nullable=True, index=True)
    frozen_by          = Column(Integer, nullable=True)


class ResidencyStatusLog(Base):
    """سجلّ تدقيق لكل انتقال حالة — يخدم شاشة '📋 سجل الإقامات'."""
    __tablename__ = "res_status_log"

    id           = Column(Integer, primary_key=True, autoincrement=True)
    person_id    = Column(Integer, nullable=False, index=True)   # FK → res_persons.id
    old_status   = Column(String(30), default="")
    new_status   = Column(String(30), default="")
    performed_by = Column(Integer, nullable=True)
    created_at   = Column(DateTime, default=datetime.utcnow, index=True, nullable=True)


class ResidencyDocument(Base):
    """
    وثيقة مستقلة تابعة لشخص واحد (مريض أو مرافق) — Form C أو وثيقة أخرى
    مسمّاة. غير مرتبطة بحالة الإقامة إطلاقاً وتبقى محفوظة عبر كل تغييرات
    الحالة (لا تُحذَف أو تُمَسّ عند أي انتقال حالة).
    """
    __tablename__ = "res_documents"

    id         = Column(Integer, primary_key=True, autoincrement=True)
    person_id  = Column(Integer, nullable=False, index=True)   # FK → res_persons.id
    doc_type   = Column(String(30), default="other")            # "form_c" | "other"
    doc_name   = Column(String(255), default="")                 # "Form C" ثابت، أو الاسم المُدخَل يدوياً لـ"أخرى"
    file_id    = Column(String(255), nullable=False)
    created_by = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, index=True, nullable=True)


class ResidencyIssuance(Base):
    """
    سجلّ كل إصدار سابق لشخص — يُضاف سطر جديد داخل
    modules.residency.models.confirm_issuance() في كل مرة (بجانب تحديث
    ResidencyPerson.expiry_date/residency_file_id الحيّين بالقيمة
    الأحدث)، حفاظاً على الإصدارات القديمة بلا حذف. لا تُقرَأ من شاشة
    "🖨️ طباعة ملف الحالة" (تلك تعرض آخر إصدار من الحقول الحيّة فقط) —
    هذا الجدول للأرشفة الداخلية فقط.
    """
    __tablename__ = "res_issuance_history"

    id          = Column(Integer, primary_key=True, autoincrement=True)
    person_id   = Column(Integer, nullable=False, index=True)   # FK → res_persons.id
    expiry_date = Column(String(50),  default="")
    # ⚠️ يُحفَظ ليكتمل الاسترجاع: بدونه يعود تاريخ الانتهاء والملف ويبقى
    # التنبيه ضائعاً، فتُعاد الحالة ناقصةً وتبدو سليمة.
    reminder_date = Column(String(50), default="", nullable=True)
    file_id     = Column(String(255), default="")
    issued_at   = Column(DateTime, default=datetime.utcnow, index=True, nullable=True)


class DailyReportTracking(Base):
    """Daily report tracking"""
    __tablename__ = "daily_report_tracking"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    translator_id = Column(Integer, nullable=True)
    translator_name = Column(String(255), nullable=True)
    date = Column(Date, default=date.today, nullable=True, index=True)
    expected_reports = Column(Integer, default=0, nullable=True)
    actual_reports = Column(Integer, default=0, nullable=True)
    is_completed = Column(Boolean, default=False, nullable=True)
    reminder_sent = Column(Boolean, default=False, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=True)


class AdminNote(Base):
    """Admin notes"""
    __tablename__ = "admin_notes"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    admin_id = Column(Integer, nullable=True)
    admin_name = Column(String(255), nullable=True)
    note_text = Column(Text, nullable=True)
    target_user_id = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=True)


class ScheduleImage(Base):
    """Schedule image tracking"""
    __tablename__ = "schedule_images"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    translator_id = Column(Integer, nullable=True)
    translator_name = Column(String(255), nullable=True)
    file_id = Column(String(255), nullable=True)  # Telegram file_id for quick access
    file_path = Column(String(500), nullable=True)
    uploader_id = Column(Integer, nullable=True)  # ID of admin who uploaded
    upload_date = Column(DateTime, default=datetime.utcnow, nullable=True)
    uploaded_at = Column(DateTime, default=datetime.utcnow, nullable=True)  # Alias for compatibility
    extracted_text = Column(Text, nullable=True)
    status = Column(String(50), default="active", nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=True)


class TranslatorSchedule(Base):
    """Translator schedule management"""
    __tablename__ = "translator_schedules"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    translator_id = Column(Integer, nullable=True)
    translator_name = Column(String(255), nullable=True)
    schedule_date = Column(DateTime, nullable=True)
    shift_start = Column(String(50), nullable=True)
    shift_end = Column(String(50), nullable=True)
    status = Column(String(50), default="active", nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=True)


class TranslatorNotification(Base):
    """Translator notifications"""
    __tablename__ = "translator_notifications"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    translator_id = Column(Integer, nullable=True)
    translator_name = Column(String(255), nullable=True)
    notification_text = Column(Text, nullable=True)
    notification_type = Column(String(100), nullable=True)
    is_read = Column(Boolean, default=False, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=True)


class TranslatorEvaluation(Base):
    """Translator evaluation"""
    __tablename__ = "translator_evaluations"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    translator_id = Column(Integer, nullable=True)
    translator_name = Column(String(255), nullable=True)
    report_id = Column(Integer, nullable=True)
    evaluation_date = Column(DateTime, nullable=True)
    timing_score = Column(Integer, nullable=True)
    quality_score = Column(Integer, nullable=True)
    regularity_score = Column(Integer, nullable=True)
    total_score = Column(Integer, nullable=True)
    timing_notes = Column(Text, nullable=True)
    quality_notes = Column(Text, nullable=True)
    general_notes = Column(Text, nullable=True)
    evaluator_id = Column(Integer, nullable=True)
    is_manual = Column(Boolean, default=False, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=True)


class MonthlyEvaluation(Base):
    """Monthly evaluation tracking"""
    __tablename__ = "monthly_evaluations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    translator_id = Column(Integer, nullable=True)
    translator_name = Column(String(255), nullable=True)
    month = Column(Integer, nullable=True)
    year = Column(Integer, nullable=True)
    total_reports = Column(Integer, default=0, nullable=True)
    work_days = Column(Integer, default=0, nullable=True)
    # حقول التقييم التفصيلية
    on_time_reports = Column(Integer, default=0, nullable=True)
    late_reports = Column(Integer, default=0, nullable=True)
    timing_points = Column(Float, default=0.0, nullable=True)
    quality_points = Column(Float, default=0.0, nullable=True)
    regularity_points = Column(Float, default=0.0, nullable=True)
    total_points = Column(Float, default=0.0, nullable=True)
    final_rating = Column(Integer, default=0, nullable=True)
    performance_level = Column(String(50), nullable=True)
    monthly_notes = Column(Text, nullable=True)
    recommendations = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=True)


class FollowupTracking(Base):
    """Follow-up tracking"""
    __tablename__ = "followup_tracking"

    id = Column(Integer, primary_key=True, autoincrement=True)
    report_id = Column(Integer, nullable=True)
    patient_id = Column(Integer, nullable=True)
    patient_name = Column(String(255), nullable=True)
    patient_phone = Column(String(50), nullable=True)
    followup_date = Column(DateTime, nullable=True)
    department = Column(String(255), nullable=True)
    translator_id = Column(Integer, nullable=True)
    translator_name = Column(String(255), nullable=True)
    status = Column(String(50), default="pending", nullable=True)
    reminder_sent = Column(Boolean, default=False, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=True)


class PendingReport(Base):
    """تتبع التقارير الطبية المعلقة (التي بدون مرافقات جاهزة)

    عند إرفاق التقرير والمترجم يقول "لا يوجد تقارير طبية"
    نحفظ المعلومات هنا لمتابعتها
    """
    __tablename__ = "pending_reports"

    id = Column(Integer, primary_key=True, autoincrement=True)
    report_id = Column(Integer, nullable=True, index=True)
    patient_id = Column(Integer, nullable=True)
    patient_name = Column(String(255), nullable=True, index=True)
    department = Column(String(255), nullable=True)
    translator_id = Column(Integer, nullable=True)
    translator_name = Column(String(255), nullable=True, index=True)
    no_report_reason = Column(Text, nullable=True)  # السبب لعدم وجود التقرير
    status = Column(String(50), default="pending", nullable=True, index=True)  # pending, completed, cancelled
    created_at = Column(DateTime, default=datetime.utcnow, nullable=True, index=True)
    completed_at = Column(DateTime, nullable=True)  # متى تم إكمال المرافقات
    days_waiting = Column(Integer, default=0, nullable=True)  # عدد الأيام في الانتظار
    # ⚠️ يُحفَظ عند الإغلاق لأن `complete_pending_upload` تضبط
    # `uploaded_count = expected_count`، فبدونه يستحيل إعادة الفتح على
    # التقدّم الحقيقي (١ من ٢ مثلاً) ويعود السجل بـ٢/٢ وهو «معلَّق» —
    # حالة متناقضة. `NULL` تعني «لم يُغلَق يدوياً قطّ».
    uploaded_before_close = Column(Integer, nullable=True)

    # ✅ تتبع الإكمال الجزئي — تقرير واحد قد يمثّل عدة فحوصات (مثال: فحص
    # دم + أشعة صدر) تصل نتائجها منفصلة عبر عدة جلسات رفع في "المرفقات
    # الطبية". لا يُعتبر التقرير مكتملاً (ولا يُخرَج من قائمة المعلقة) إلا
    # عند uploaded_count >= expected_count بالضبط.
    expected_count = Column(Integer, default=1, nullable=True)   # عدد الفحوصات المنتظرة (يحدده المترجم)
    uploaded_count = Column(Integer, default=0, nullable=True)   # عدد جلسات الرفع المكتملة حتى الآن

    def __repr__(self):
        return f"<PendingReport(id={self.id}, patient={self.patient_name}, dept={self.department}, status={self.status})>"


class MedicalAttachmentFile(Base):
    """سجل كل ملف طبي مُرفق بتقرير — لدعم زر "📂 فتح التقارير الطبية".

    يُنشأ سطر واحد لكل ملف عند إرساله الفعلي (بعد الحصول على الـ
    file_id النهائي من رسالة تيليجرام المُرسلة)، وليس عند الرفع
    المؤقت من المستخدم — لأن بعض المسارات (الصور → PDF، المستندات
    المعاد رفعها بعد تنزيلها) تُنتج file_id جديداً مختلفاً عن الأصلي.
    """
    __tablename__ = "medical_attachment_files"

    id = Column(Integer, primary_key=True, autoincrement=True)
    report_id = Column(Integer, nullable=False, index=True)
    file_id = Column(String(255), nullable=False)
    file_type = Column(String(50), nullable=True)       # photo|document|video|audio|voice
    file_name = Column(String(500), nullable=True)
    uploaded_by = Column(String(255), nullable=True)
    uploaded_by_tg_id = Column(Integer, nullable=True)
    source = Column(String(50), nullable=True)          # "creation" | "late_upload"
    upload_order = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=True, index=True)

    def __repr__(self):
        return f"<MedicalAttachmentFile(id={self.id}, report_id={self.report_id}, type={self.file_type})>"


# ================================================
# Treatment Plans — نظام عام لتتبّع خطط الجلسات/الدورات العلاجية
# (العلاج الكيماوي، الموجه، المناعي، غسيل الكلى، وأي برنامج مستقبلي)
# ================================================

class TreatmentPlan(Base):
    """خطة علاجية نشطة لمريض ضمن نوع علاج معيّن (treatment_key).

    مصمَّم ليكون عاماً بالكامل: إضافة نوع علاج جديد مستقبلاً (مثل العلاج
    البيولوجي) لا يحتاج أي عمود أو جدول جديد — فقط قيمة treatment_key
    جديدة + شاشة اختيار في الكود. mode يحدّد أي الحقول تُستخدَم:
      - "sessions":        total_sessions / current_session فقط.
      - "cycles_uniform":  total_cycles / current_cycle / sessions_per_cycle
                           (نفس عدد الجلسات في كل الدورات) + current_session
                           (الجلسة الحالية ضمن الدورة الحالية).
      - "cycles_custom":   total_cycles / current_cycle / custom_cycle_sessions
                           (JSON: قائمة عدد الجلسات لكل دورة على حدة) + current_session.
    """
    __tablename__ = "treatment_plans"

    id = Column(Integer, primary_key=True, autoincrement=True)
    patient_id = Column(Integer, nullable=False, index=True)
    treatment_key = Column(String(50), nullable=False, index=True)  # radiation|chemo|targeted|immuno|dialysis|...
    mode = Column(String(20), nullable=False)  # sessions|cycles_uniform|cycles_custom

    total_sessions = Column(Integer, nullable=True)
    current_session = Column(Integer, nullable=True)

    total_cycles = Column(Integer, nullable=True)
    current_cycle = Column(Integer, nullable=True)
    sessions_per_cycle = Column(Integer, nullable=True)
    custom_cycle_sessions = Column(Text, nullable=True)  # JSON list, e.g. "[1,2,3,4,5,6]"
    # الكيماوي: 1 = عدة جلسات داخل كل دورة، 0 = دورة واحدة فقط بلا جلسات (2026-12-12)
    cycle_has_sessions = Column(Integer, nullable=True)

    status = Column(String(20), default="active", nullable=True)  # active|completed
    created_at = Column(DateTime, default=datetime.utcnow, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=True)
    created_by = Column(Integer, nullable=True)
    created_by_name = Column(String(255), nullable=True)


class TreatmentPlanChangeLog(Base):
    """سجل تدقيق كامل لكل تعديل على خطة علاجية — الخطة السابقة، الجديدة،
    وقت التعديل، من قام به، والسبب (اختياري). سطر واحد لكل عملية تعديل،
    ولا يُحذف أو يُعدَّل أبداً بعد إنشائه (append-only audit trail)."""
    __tablename__ = "treatment_plan_change_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    plan_id = Column(Integer, nullable=False, index=True)
    previous_snapshot = Column(Text, nullable=True)  # JSON لكامل حالة الخطة قبل التعديل
    new_snapshot = Column(Text, nullable=True)        # JSON لكامل حالة الخطة بعد التعديل
    changed_at = Column(DateTime, default=datetime.utcnow, nullable=True)
    changed_by = Column(Integer, nullable=True)
    changed_by_name = Column(String(255), nullable=True)
    reason = Column(Text, nullable=True)


# Helper function for backward compatibility
def desc(field):
    """SQLAlchemy desc() compatibility"""
    from sqlalchemy import desc as sa_desc
    return sa_desc(field)


# ================================================
# 🗓️ دوام المترجمين اليومي (طوارئ / إجازة) — «عمل» يُستنتج من التقارير
# و«غياب» يُحسب: يوم عمل بلا تقرير ولا طوارئ ولا إجازة معتمدة.
# ================================================
class TranslatorAttendanceLink(Base):
    """ربط حساب تيليجرام باسم المترجم كما يظهر في التقارير والتقييم."""
    __tablename__ = "translator_attendance_links"

    tg_user_id = Column(Integer, primary_key=True)
    translator_name = Column(String(255), nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class TranslatorDayStatus(Base):
    """حالة يوم لمترجم: present (حضور) | emergency (طوارئ) | leave (إجازة معتمدة) | absent (غياب)."""
    __tablename__ = "translator_day_status"
    __table_args__ = (UniqueConstraint("tg_user_id", "day", name="uq_translator_day"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    tg_user_id = Column(Integer, nullable=False, index=True)
    translator_name = Column(String(255), nullable=True, index=True)
    day = Column(Date, nullable=False, index=True)
    kind = Column(String(20), nullable=False)            # present | emergency | leave | absent
    by_self = Column(Integer, nullable=True)             # 1 = غياب سجّله المترجم بنفسه؛ فارغ = من الإدارة
    leave_request_id = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class TranslatorLeaveRequest(Base):
    """طلب إجازة يرفعه المترجم ويعتمده/يرفضه الأدمن."""
    __tablename__ = "translator_leave_requests"

    id = Column(Integer, primary_key=True, autoincrement=True)
    tg_user_id = Column(Integer, nullable=False, index=True)
    translator_name = Column(String(255), nullable=True)
    start_day = Column(Date, nullable=False)
    end_day = Column(Date, nullable=False)
    reason = Column(Text, nullable=True)
    attachments = Column(Text, nullable=True)     # JSON: [{"t": "photo"|"doc", "id": file_id}]
    status = Column(String(20), default="pending", index=True)   # pending|approved|rejected|cancelled
    decided_by = Column(Integer, nullable=True)
    decided_by_name = Column(String(255), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


# Alias for backward compatibility
Translator = User

# Export all models
__all__ = [
    'Base',
    'User',
    'Translator',
    'TranslatorDirectory',
    'Patient',
    'Hospital',
    'Department',
    'Doctor',
    'Report',
    'Schedule',
    'Followup',
    'UserActivity',
    'Note',
    'InitialCase',
    'Evaluation',
    'DailyPatient',
    'DailyReportTracking',
    'AdminNote',
    'ScheduleImage',
    'TranslatorSchedule',
    'TranslatorNotification',
    'TranslatorEvaluation',
    'MonthlyEvaluation',
    'FollowupTracking',
    'PendingReport',
    'WoundRecord',
    'MedicalFollowupRecord',
    'MedicationRecord',
    'SuppliesRecord',
    'OtherHealthcareRecord',
    'UserModuleAccess',
    'ArrivalBatch',
    'ArrivalPatient',
    'ArrivalCompanion',
    'DepartureRecord',
    'PublicServiceRecord',
    'TreatmentPlan',
    'TreatmentPlanChangeLog',
    'desc'
]


# 📢 إعلانات تُرسل تلقائياً مرة واحدة لكل مترجم (services/announcements.py)
class SentAnnouncement(Base):
    __tablename__ = "sent_announcements"
    id = Column(Integer, primary_key=True, autoincrement=True)
    key = Column(String(100), nullable=False, index=True)
    tg_user_id = Column(Integer, nullable=False)
    sent_at = Column(DateTime, default=datetime.utcnow, nullable=True)
    __table_args__ = (UniqueConstraint("key", "tg_user_id", name="uq_announcement_user"),)
