# ================================================
# bot/handlers/admin/admin_schedule_management.py
# 🔹 إدارة جدول المترجمين الجديد
# ================================================

from bot.handlers.admin.decorators import require_admin
from bot.handlers.admin.admin_name_search import search_button as _search_btn
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes, ConversationHandler, MessageHandler, CallbackQueryHandler, filters, CommandHandler
from telegram.constants import ParseMode
from telegram.error import BadRequest
import os
import logging
from datetime import datetime, date
from db.session import SessionLocal
from db.models import (
    ScheduleImage, TranslatorSchedule, DailyReportTracking, 
    TranslatorNotification, Translator, DailySchedule
)
from bot.shared_auth import is_admin
from bot.keyboards import admin_main_kb

logger = logging.getLogger(__name__)

# حالات المحادثة
UPLOAD_SCHEDULE, CONFIRM_SCHEDULE, VIEW_SCHEDULE = range(3)

def _schedule_menu_kb() -> InlineKeyboardMarkup:
    """لوحة مفاتيح قائمة إدارة الجدول (مشتركة بين نقطة الدخول وزر 'العودة').

    ✅ تقتصر الآن على رفع/عرض الجدول فقط. أزرار "تتبع التقارير اليومية"
    و"إرسال تنبيهات" أُزيلت من هذه القائمة (بقرار صريح)، وأزرار
    "أسماء المرضى"/"إدارة المستشفيات" انتقلت إلى قائمة "🛠️ إدارة النظام"
    الجديدة (admin_system_menu.py) — الدوال والـ callbacks الخاصة بكل
    هذه الأزرار لا تزال موجودة وتعمل، فقط لم تعد أزراراً هنا.
    """
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📤 رفع جدول جديد", callback_data="upload_schedule")],
        [InlineKeyboardButton("📋 عرض الجدول الحالي", callback_data="view_schedule")],
        # ✅ يعود لقائمة "🛠️ إدارة النظام" (الأب الفعلي لهذه الشاشة الآن)
        # بدل القفز مباشرة للقائمة الرئيسية للأدمن.
        [InlineKeyboardButton("🔙 العودة لإدارة النظام", callback_data="sys_menu:back")]
    ])


async def start_schedule_management(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """بدء إدارة الجدول.

    ✅ يدعم الاستدعاء من زر نصي (update.message) ومن زر inline
    (update.callback_query) على حدٍ سواء — بنفس الأسلوب المُستخدم في
    admin_admins.py::start_admin_management — لإتاحة الدخول من قائمة
    "🛠️ إدارة النظام" الجديدة دون كسر المسار النصي القديم.
    """
    user = update.effective_user

    # التحقق من أن المستخدم أدمن
    if not is_admin(user.id):
        if update.callback_query:
            await update.callback_query.answer("🚫 هذه الخاصية مخصصة للإدمن فقط.", show_alert=True)
        elif update.message:
            await update.message.reply_text("🚫 هذه الخاصية مخصصة للإدمن فقط.")
        return ConversationHandler.END

    text = "📅 **إدارة جدول المترجمين**\n\nاختر العملية المطلوبة:"
    keyboard = _schedule_menu_kb()

    if update.callback_query:
        query = update.callback_query
        await query.answer()
        try:
            await query.edit_message_text(text, reply_markup=keyboard, parse_mode=ParseMode.MARKDOWN)
        except Exception:
            await query.message.reply_text(text, reply_markup=keyboard, parse_mode=ParseMode.MARKDOWN)
    elif update.message:
        await update.message.reply_text(text, reply_markup=keyboard, parse_mode=ParseMode.MARKDOWN)

@require_admin
async def handle_schedule_choice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """معالجة اختيار العملية"""
    query = update.callback_query
    await query.answer()
    
    choice = query.data
    
    if choice == "upload_schedule":
        await query.edit_message_text(
            "📤 **رفع جدول جديد**\n\n"
            "أرسل صورة الجدول الآن:",
            parse_mode=ParseMode.MARKDOWN
        )
        return UPLOAD_SCHEDULE
    
    elif choice == "view_schedule":
        return await view_current_schedule(update, context)
    
    elif choice == "track_reports":
        return await track_daily_reports(update, context)
    
    elif choice == "send_notifications":
        return await send_notifications_menu(update, context)
    
    elif choice == "manage_patients":
        # استخدام معالج إدارة الأسماء الجديد الذي تم إنشاؤه في نهاية الملف
        return await handle_manage_patients(update, context)
    
    elif choice == "manage_hospitals":
        # إدارة المستشفيات
        return await handle_manage_hospitals(update, context)
    
    elif choice == "back_to_main":
        # ✅ تيليجرام لا يسمح بإرفاق ReplyKeyboardMarkup عبر edit_message_text
        # (فقط InlineKeyboardMarkup مسموح هناك) — كان هذا يسبب
        # "BadRequest: Inline keyboard expected". الحل: تعديل الرسالة
        # الحالية بدون لوحة مفاتيح، ثم إرسال رسالة جديدة منفصلة تحمل
        # admin_main_kb() — نفس النمط المستخدم في admin_delete_reports.py.
        try:
            await query.edit_message_text("🔙 تم الرجوع للقائمة الرئيسية.")
        except Exception:
            logger.debug("تم تجاهل استثناء في handle_schedule_choice", exc_info=True)
        try:
            await query.message.reply_text(
                "اختر من القائمة الرئيسية:",
                reply_markup=admin_main_kb()
            )
        except Exception:
            logger.debug("تم تجاهل استثناء في handle_schedule_choice", exc_info=True)
        return ConversationHandler.END

async def upload_schedule_image(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """رفع صورة الجدول"""
    if not update.message.photo:
        await update.message.reply_text("⚠️ يرجى إرسال صورة الجدول.\n\n❌ أو اكتب 'إلغاء' لإنهاء العملية")
        return UPLOAD_SCHEDULE
    
    # حفظ الصورة
    photo = update.message.photo[-1]  # أعلى دقة
    file = await context.bot.get_file(photo.file_id)
    
    # إنشاء مجلد للصور إذا لم يكن موجوداً
    os.makedirs("uploads/schedules", exist_ok=True)
    
    # اسم الملف
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"schedule_{timestamp}.jpg"
    file_path = f"uploads/schedules/{filename}"
    
    # تحميل الصورة
    await file.download_to_drive(file_path)
    
    # حفظ في قاعدة البيانات
    with SessionLocal() as s:
        schedule_image = ScheduleImage(
            file_id=photo.file_id,
            file_path=file_path,
            uploader_id=update.effective_user.id
        )
        s.add(schedule_image)
        s.commit()
        s.refresh(schedule_image)
        
        context.user_data["schedule_image_id"] = schedule_image.id
        context.user_data["file_path"] = file_path
        context.user_data["photo_file_id"] = photo.file_id
    
    # تأكيد الرفع
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ تأكيد وحفظ الجدول", callback_data="confirm_schedule")],
        [InlineKeyboardButton("❌ إلغاء", callback_data="cancel_upload")]
    ])
    
    await update.message.reply_text(
        f"✅ **تم رفع الجدول بنجاح!**\n\n"
        f"📁 اسم الملف: {filename}\n"
        f"📅 التاريخ: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n\n"
        f"هل تريد حفظ الجدول في النظام؟",
        reply_markup=keyboard,
        parse_mode=ParseMode.MARKDOWN
    )
    
    return CONFIRM_SCHEDULE

@require_admin
async def confirm_schedule_save(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """تأكيد حفظ الجدول"""
    query = update.callback_query
    await query.answer()
    
    if query.data == "confirm_schedule":
        # حفظ الجدول في DailySchedule لجعله متاحاً للمستخدمين
        file_path = context.user_data.get("file_path")
        if file_path:
            with SessionLocal() as s:
                ds = DailySchedule(
                    date=datetime.now(),  # استخدام التوقيت المحلي بدلاً من UTC
                    photo_path=file_path,
                    photo_file_id=context.user_data.get("photo_file_id"),
                    uploaded_by=update.effective_user.id
                )
                s.add(ds)
                s.commit()
                logger.info(f"تم حفظ الجدول في DailySchedule: {file_path}")
            
            # بث الجدول لجميع المستخدمين
            try:
                from services.broadcast_service import broadcast_schedule
                
                # إعداد بيانات الجدول
                days_ar = {0: 'الاثنين', 1: 'الثلاثاء', 2: 'الأربعاء', 3: 'الخميس', 4: 'الجمعة', 5: 'السبت', 6: 'الأحد'}
                now = datetime.now()
                day_name = days_ar.get(now.weekday(), '')
                
                schedule_data = {
                    'date': now.strftime('%Y-%m-%d'),
                    'day_name': day_name,
                    'upload_time': now.strftime('%H:%M')
                }
                
                photo_source = context.user_data.get("photo_file_id") or file_path
                use_file_id = bool(context.user_data.get("photo_file_id"))
                await broadcast_schedule(context.bot, photo_source, schedule_data, use_file_id=use_file_id)
                logger.info("تم بث الجدول لجميع المستخدمين")
            except Exception as e:
                logger.error(f"خطأ في بث الجدول: {e}")
        
        # رسالة التأكيد
        await query.edit_message_text(
            "✅ **تم حفظ الجدول بنجاح!**\n\n"
            "📋 الجدول متاح الآن للمترجمين\n"
            "📊 سيتم تتبع التقارير تلقائياً\n"
            "📢 تم إرسال الجدول لجميع المستخدمين\n\n"
            "💡 **ملاحظة:** يمكنك الآن إضافة تفاصيل المترجمين يدوياً أو استخدام OCR لاستخراج البيانات تلقائياً.",
            parse_mode=ParseMode.MARKDOWN
        )
        
        # إضافة سجل تتبع للمترجمين (مثال)
        await create_daily_tracking_records(update, context)
        
    else:  # cancel_upload
        await query.edit_message_text("❌ تم إلغاء رفع الجدول.")
    
    return ConversationHandler.END

async def create_daily_tracking_records(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """إنشاء سجلات تتبع يومية للمترجمين"""
    try:
        # هذا مثال - يمكن تحسينه لاستخراج أسماء المترجمين من الجدول
        sample_translators = [
            "اكرم محمد العزي يحيى المروني",
            "مطهر محمد محمد شمس الدين الحكيم", 
            "محمد علي يحيى احمد القاسمي",
            "ایمان اسماعیل محمد حسن راويه",
            "موسى محمد علي مسعد احمد الظفاري"
        ]
        
        today = date.today()
        
        with SessionLocal() as s:
            # إنشاء الجداول إذا لم تكن موجودة
            try:
                from db.models import Base
                Base.metadata.create_all(bind=s.bind)
            except Exception as e:
                logger.warning(f"تحذير في إنشاء الجداول: {e}")
            
            for translator_name in sample_translators:
                try:
                    # التحقق من وجود سجل اليوم
                    existing = s.query(DailyReportTracking).filter_by(
                        date=today,
                        translator_name=translator_name
                    ).first()
                    
                    if not existing:
                        tracking = DailyReportTracking(
                            date=today,
                            translator_name=translator_name,
                            expected_reports=1,  # افتراضياً تقرير واحد لكل مترجم
                            actual_reports=0
                        )
                        s.add(tracking)
                except Exception as e:
                    logger.warning(f"خطأ في إنشاء سجل للمترجم {translator_name}: {e}")
                    continue
            
            s.commit()
            logger.info("تم إنشاء سجلات التتبع بنجاح")
            
    except Exception as e:
        logger.error(f"خطأ في إنشاء سجلات التتبع: {e}")

async def view_current_schedule(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """عرض الجدول الحالي"""
    query = update.callback_query
    await query.answer()
    
    try:
        with SessionLocal() as s:
            # البحث عن آخر جدول تم رفعه في DailySchedule
            daily_schedule = s.query(DailySchedule).order_by(DailySchedule.date.desc()).first()
            
            if not daily_schedule:
                await query.edit_message_text(
                    "⚠️ **لا يوجد جدول متاح حالياً**\n\n"
                    "لم يتم رفع أي جدول بعد.\n"
                    "استخدم 'رفع جدول جديد' لرفع جدول.",
                    parse_mode=ParseMode.MARKDOWN
                )
            elif (
                not daily_schedule.photo_file_id
                and (not daily_schedule.photo_path or not os.path.exists(daily_schedule.photo_path))
            ):
                await query.edit_message_text(
                    "⚠️ **خطأ في الملف**\n\n"
                    "لا يوجد مرجع للصورة في السحابة أو على الخادم.\n"
                    "يرجى رفع جدول جديد.",
                    parse_mode=ParseMode.MARKDOWN
                )
            else:
                # معلومات الجدول
                days_ar = {0: 'الاثنين', 1: 'الثلاثاء', 2: 'الأربعاء', 3: 'الخميس', 4: 'الجمعة', 5: 'السبت', 6: 'الأحد'}
                schedule_date = daily_schedule.date or datetime.utcnow()
                day_name = days_ar.get(schedule_date.weekday(), '')
                date_str = schedule_date.strftime('%Y-%m-%d')
                time_str = daily_schedule.created_at.strftime('%H:%M') if daily_schedule.created_at else "غير محدد"
                
                # عرض الجدول
                try:
                    await query.edit_message_text("📋 **الجدول الحالي:**")
                except BadRequest as e:
                    if "Message is not modified" not in str(e):
                        raise
                
                # إرسال الصورة
                if daily_schedule.photo_file_id:
                    await context.bot.send_photo(
                        chat_id=query.message.chat_id,
                        photo=daily_schedule.photo_file_id,
                        caption=f"📅 **جدول اليوم**\n\n"
                                f"📆 التاريخ: {date_str} ({day_name})\n"
                                f"🕐 آخر تحديث: {time_str}\n"
                                f"👤 رافع الجدول: Admin ID {daily_schedule.uploaded_by}",
                        parse_mode=ParseMode.MARKDOWN
                    )
                else:
                    with open(daily_schedule.photo_path, 'rb') as photo_file:
                        await context.bot.send_photo(
                            chat_id=query.message.chat_id,
                            photo=photo_file,
                            caption=f"📅 **جدول اليوم**\n\n"
                                    f"📆 التاريخ: {date_str} ({day_name})\n"
                                    f"🕐 آخر تحديث: {time_str}\n"
                                    f"👤 رافع الجدول: Admin ID {daily_schedule.uploaded_by}",
                            parse_mode=ParseMode.MARKDOWN
                        )
                
                # عرض إحصائيات التتبع
                try:
                    today = date.today()
                    tracking_records = s.query(DailyReportTracking).filter_by(date=today).all()
                    
                    if tracking_records:
                        stats_text = "📊 **إحصائيات التتبع اليومية:**\n\n"
                        for record in tracking_records:
                            status = "✅" if record.is_completed else "⏳"
                            stats_text += f"{status} **{record.translator_name}**\n"
                            stats_text += f"   📝 التقارير: {record.actual_reports}/{record.expected_reports}\n\n"
                        
                        await context.bot.send_message(
                            chat_id=query.message.chat_id,
                            text=stats_text,
                            parse_mode=ParseMode.MARKDOWN
                        )
                except Exception as e:
                    logger.warning(f"خطأ في عرض إحصائيات التتبع: {e}")
                
    except Exception as e:
        logger.error(f"خطأ في عرض الجدول: {e}")
        import traceback
        traceback.print_exc()
        await query.edit_message_text(
            f"❌ **حدث خطأ في عرض الجدول**\n\n{str(e)}",
            parse_mode=ParseMode.MARKDOWN
        )
    
    return ConversationHandler.END

@require_admin
async def track_daily_reports(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """تتبع التقارير اليومية"""
    query = update.callback_query
    await query.answer()
    
    today = date.today()
    
    with SessionLocal() as s:
        # جلب سجلات التتبع
        tracking_records = s.query(DailyReportTracking).filter_by(date=today).all()
        
        if not tracking_records:
            await query.edit_message_text("⚠️ لا توجد سجلات تتبع لهذا اليوم.")
            return
        
        # عرض الإحصائيات
        completed = sum(1 for r in tracking_records if r.is_completed)
        total = len(tracking_records)
        
        stats_text = f"📊 **تقرير التتبع اليومي**\n\n"
        stats_text += f"📅 التاريخ: {today.strftime('%Y-%m-%d')}\n"
        stats_text += f"✅ مكتمل: {completed}/{total}\n"
        stats_text += f"⏳ متبقي: {total - completed}\n\n"
        
        # تفاصيل كل مترجم
        for record in tracking_records:
            status = "✅" if record.is_completed else "⏳"
            stats_text += f"{status} **{record.translator_name}**\n"
            stats_text += f"   📝 التقارير: {record.actual_reports}/{record.expected_reports}\n"
            if record.reminder_sent:
                stats_text += f"   🔔 تم إرسال تذكير\n"
            stats_text += "\n"
        
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("🔄 تحديث الإحصائيات", callback_data="refresh_tracking")],
            [InlineKeyboardButton("🔔 إرسال تذكيرات", callback_data="send_reminders")],
            [InlineKeyboardButton("🔙 العودة", callback_data="back_to_schedule")]
        ])
        
        await query.edit_message_text(
            stats_text,
            reply_markup=keyboard,
            parse_mode=ParseMode.MARKDOWN
        )

@require_admin
async def send_notifications_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """قائمة إرسال التنبيهات"""
    query = update.callback_query
    await query.answer()
    
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("🔔 تذكير للمترجمين المتأخرين", callback_data="remind_late")],
        [InlineKeyboardButton("📢 إشعار عام للمترجمين", callback_data="general_notification")],
        [InlineKeyboardButton("📊 تقرير يومي للمترجمين", callback_data="daily_report")],
        [InlineKeyboardButton("🔙 العودة", callback_data="back_to_schedule")]
    ])
    
    await query.edit_message_text(
        "🔔 **إرسال التنبيهات**\n\n"
        "اختر نوع التنبيه:",
        reply_markup=keyboard,
        parse_mode=ParseMode.MARKDOWN
    )

@require_admin
async def send_reminders_to_late_translators(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """إرسال تذكيرات للمترجمين المتأخرين"""
    query = update.callback_query
    await query.answer()
    
    today = date.today()
    
    with SessionLocal() as s:
        # البحث عن المترجمين المتأخرين
        late_translators = s.query(DailyReportTracking).filter(
            DailyReportTracking.date == today,
            DailyReportTracking.is_completed == False,
            DailyReportTracking.reminder_sent == False
        ).all()
        
        if not late_translators:
            await query.edit_message_text("✅ جميع المترجمين مكتملون أو تم إرسال التذكيرات لهم.")
            return
        
        sent_count = 0
        for record in late_translators:
            # البحث عن المترجم في النظام
            translator = s.query(Translator).filter_by(full_name=record.translator_name).first()
            
            if translator:
                # ⚠️ الحقول أسماؤها `notification_text` لا `message`، ولا وجود
                # لـ`is_sent`/`sent_at` في الموديل إطلاقاً. تمريرها كان يرفع
                # TypeError **قبل** أي حفظ، فيموت المعالِج صامتاً: الأدمن يضغط
                # الزر فلا رسالة ولا تذكير ولا خطأ ظاهر.
                notification = TranslatorNotification(
                    translator_name=record.translator_name,
                    notification_type="reminder",
                    notification_text=f"تذكير: لم يتم رفع التقارير المطلوبة لليوم {today.strftime('%Y-%m-%d')}",
                )
                s.add(notification)
                
                # تحديث سجل التتبع
                record.reminder_sent = True
                sent_count += 1
        
        s.commit()
        
        await query.edit_message_text(
            f"✅ **تم إرسال {sent_count} تذكير للمترجمين المتأخرين**\n\n"
            f"📅 التاريخ: {today.strftime('%Y-%m-%d')}",
            parse_mode=ParseMode.MARKDOWN
        )

@require_admin
async def cancel_upload(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """إلغاء رفع الجدول"""
    context.user_data.clear()
    await update.callback_query.edit_message_text("❌ تم إلغاء رفع الجدول.")
    return ConversationHandler.END

@require_admin
async def back_to_schedule_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """العودة لقائمة إدارة الجدول"""
    query = update.callback_query
    await query.answer()

    await query.edit_message_text(
        "📅 **إدارة جدول المترجمين**\n\n"
        "اختر العملية المطلوبة:",
        reply_markup=_schedule_menu_kb(),
        parse_mode=ParseMode.MARKDOWN
    )

@require_admin
async def start_daily_patients_from_schedule(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """فتح إدارة أسماء المرضى اليومية من داخل إدارة الجدول"""
    query = update.callback_query
    await query.answer()
    
    today = date.today()
    
    # عرض القائمة الرئيسية لإدارة أسماء المرضى
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ إضافة أسماء مرضى اليوم", callback_data="dp_add_from_schedule")],
        [InlineKeyboardButton("👀 عرض أسماء مرضى اليوم", callback_data="dp_view_from_schedule")],
        [InlineKeyboardButton("🗑️ حذف جميع أسماء اليوم", callback_data="dp_delete_from_schedule")],
        [InlineKeyboardButton("🔙 العودة لإدارة الجدول", callback_data="back_to_schedule")],
        [InlineKeyboardButton("🔙 العودة لإدارة النظام", callback_data="sys_menu:back")]
    ])
    
    text = "🧍‍♂️ **إدارة أسماء المرضى اليومية**\n\n"
    text += f"📅 **التاريخ:** {today.strftime('%Y-%m-%d')}\n\n"
    text += "اختر العملية المطلوبة:"
    
    await query.edit_message_text(
        text,
        reply_markup=keyboard,
        parse_mode=ParseMode.MARKDOWN
    )
    
    # حفظ معلومة أننا جئنا من إدارة الجدول
    context.user_data['from_schedule'] = True
    
    return ConversationHandler.END

# ================================================
# إدارة أسماء المرضى (نظام الملف)
# ================================================

@require_admin
async def handle_manage_patients(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """إدارة أسماء المرضى من قاعدة البيانات الموحدة"""
    query = update.callback_query
    await query.answer()

    # ✅ هذه الشاشة تُستخدم كـfallback عام لزر "🔙 رجوع" — قد تُستدعى منتصف
    # تدفق إضافة مريض/مرافقين، فنمسح أي حالة معلّقة حتى لا تتسرب لمحاولة لاحقة.
    _clear_patient_companion_state(context)

    # استخدام الخدمة الموحدة
    try:
        from services.patients_service import get_patients_count, get_archived_patients_count
        count = get_patients_count()
        archived_count = get_archived_patients_count()
    except Exception as e:
        logger.error(f"❌ خطأ في تحميل عدد المرضى: {e}")
        count = 0
        archived_count = 0

    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ إضافة اسم جديد", callback_data="add_patient_name")],
        # ✅ زر منفصل تماماً عن "➕ إضافة اسم جديد" — مخصص للمرضى الجدد
        # المرتبطين بمرافقين (الخدمات العامة/الإقامة). اسم المريض هنا يظهر
        # في كل الشاشات كالمعتاد؛ المرافقون فقط مخفيون إلا في تلك الوحدتين.
        [InlineKeyboardButton("🤝 مريض جديد مع مرافقين", callback_data="add_patient_with_companions")],
        [InlineKeyboardButton("📋 عرض جميع الأسماء", callback_data="view_patient_names")],
        [InlineKeyboardButton(f"🚪 سفر / وفاة ({archived_count})", callback_data="parch:menu")],
        # ✅ إدخال المرضى القدامى لبوتَي الخدمات والإقامة (مهمة مؤقتة —
        # انظر admin_legacy_onboarding.py)
        # 🧊 مُجمَّد بطلب المستخدم 2026-12-12 — المعالِج ما زال مسجَّلاً؛ لإرجاعه أزل #
        # [InlineKeyboardButton("🏠 الحالات الموجودة", callback_data="lego:menu")],
        # ✅ حذف كامل لاسم أُضيف عبر "🤝 مريض جديد مع مرافقين" — يزيله من
        # سجلّ المرضى ووحدة الإقامة وجدول الوصول معاً (تنظيف الأسماء
        # التجريبية التي بقيت ظاهرة في البوتين).
        # 🧊 مُجمَّد بطلب المستخدم 2026-12-12 — المعالِج ما زال مسجَّلاً
        # [InlineKeyboardButton("🗑️ حذف اسم نهائياً", callback_data="pcdel:menu")],
        [InlineKeyboardButton("✏️ تعديل اسم", callback_data="edit_patient_name")],
        # ✅ نوع ظهور المريض (عام/صيدلية فقط/تشناي) كان يُحدَّد عند الإضافة
        # فقط بلا أي طريقة لتغييره لاحقاً — مريض أُضيف بالخطأ "تشناي" يبقى
        # حبيس شاشات تشناي وحدها للأبد. نفس خيارات "➕ إضافة اسم جديد"
        # الثلاثة بالضبط (ptype:general/pharmacy/chennai).
        [InlineKeyboardButton("🔄 تغيير النوع", callback_data="edit_patient_type")],
        # 🧊 مُجمَّد بطلب المستخدم 2026-12-12 — المعالِج ما زال مسجَّلاً
        # [InlineKeyboardButton("🗑️ حذف اسم", callback_data="delete_patient_name")],
        [InlineKeyboardButton("🔙 رجوع", callback_data="sys_menu:back")]
    ])

    await query.edit_message_text(
        f"📝 **إدارة أسماء المرضى**\n\n"
        f"📊 **الأسماء النشطة:** {count}\n"
        f"🧳 **المسافرون (مؤرشفون):** {archived_count}\n\n"
        f"اختر العملية:",
        reply_markup=keyboard,
        parse_mode=ParseMode.MARKDOWN
    )
    return ConversationHandler.END


# =============================================================================
# 🗑️ حذف كامل لاسم أُضيف عبر "🤝 مريض جديد مع مرافقين"
# =============================================================================
# ⚠️ الفرق عن "🗑️ حذف اسم" العادي: ذاك يحذف صفوف سجلّ المرضى فقط وينظّف
# أشخاص الإقامة **غير المُستكمَلين** حصراً — فتبقى أشخاص الإقامة المكتملة
# وصفوف الوصول ظاهرة في بوتَي الإقامة والمغادرين بلا أي مريض يشير إليها
# (وهذا بالضبط ما شكا منه المستخدم: أسماء تجريبية بقيت في البوتين).
# هذه الشاشة تحذف الاسم من **الأنظمة الثلاثة** دفعة واحدة.
#
# ✅ توسعة: كانت تُدرِج أسماء زر المرافقين وحدها، فبقيت أسماء لا تصلها
# الأداة إطلاقاً (مريض "الحالات الموجودة" الظاهر في 🔧 الخدمات العامة،
# و**شخص إقامة يتيم** بلا صف مريض مطابق الظاهر في "🔴 معلّق انتهاء
# الإقامة"). صار المُعرِّف مفتاحاً نصّياً بمصدره (`p-<id>` / `r-<id>`)
# بدل `patient_id`، ويُعرَض المصدر بجانب كل اسم.
#
# 🔒 حارس: يُمنَع الحذف نهائياً إن وُجد أي تقرير طبي مرتبط بالاسم — يُوجَّه
# الأدمن حينها لأرشيف المسافرين (إخفاء بلا فقدان بيانات).

_PCDEL_PER_PAGE = 8


@require_admin
async def handle_pcdel_list(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """قائمة كل الأسماء القابلة للحذف من الأنظمة الثلاثة."""
    query = update.callback_query
    await query.answer()
    try:
        page = int(query.data.split(":")[2])
    except Exception:
        page = 0
    await _render_pcdel_list(query, page)


async def _render_pcdel_list(query, page: int):
    from services.patients_service import get_deletable_families
    rows, total, pages = get_deletable_families(page, _PCDEL_PER_PAGE)

    kb = []
    if not rows:
        text = (
            "🗑️ **حذف اسم نهائياً**\n\n"
            "✅ لا توجد أسماء قابلة للحذف."
        )
    else:
        text = (
            "🗑️ **حذف اسم نهائياً**\n\n"
            f"📊 **العدد:** {total}   •   📄 **صفحة:** {page + 1} من {pages}\n\n"
            "يُحذَف الاسم من سجلّ المرضى ووحدة الإقامة وجدول الوصول معاً.\n"
            "اختر الاسم لعرض ما سيُحذَف قبل التأكيد:"
        )
        for r in rows:
            suffix = f" (+{r['companions']} مرافق)" if r["companions"] else ""
            kb.append([InlineKeyboardButton(
                f"{r['source']} • {r['name']}{suffix}",
                callback_data=f"pcdel:pick:{r['key']}:{page}",
            )])

    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("◀️ السابق", callback_data=f"pcdel:menu:{page-1}"))
    if page < pages - 1:
        nav.append(InlineKeyboardButton("التالي ▶️", callback_data=f"pcdel:menu:{page+1}"))
    if nav:
        kb.append(nav)
    kb.append([InlineKeyboardButton("🔙 رجوع", callback_data="manage_patients")])

    await query.edit_message_text(
        text, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.MARKDOWN,
    )


@require_admin
async def handle_pcdel_pick(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """يعرض بالضبط ما سيُحذَف (وما يمنع الحذف) قبل أي تأكيد."""
    query = update.callback_query
    await query.answer()
    parts = query.data.split(":")
    try:
        key, page = parts[2], int(parts[3])
    except Exception:
        await query.answer("⚠️ بيانات غير صالحة", show_alert=True)
        return

    from services.patients_service import get_deletable_family_impact
    impact = get_deletable_family_impact(key)
    if impact is None:
        await query.answer("⚠️ لم يُعثر على الاسم", show_alert=True)
        await _render_pcdel_list(query, page)
        return

    lines = [
        "🗑️ **تأكيد الحذف**",
        "",
        f"👤 **{impact['name']}**",
    ]
    if impact["companions"]:
        lines.append(f"🤝 المرافقون ({len(impact['companions'])}):")
        for c in impact["companions"]:
            lines.append(f"   • {c}")
    lines += [
        "",
        "**سيُحذَف من:**",
        f"   📋 سجلّ المرضى: {impact['patients']} اسم",
        f"   🪪 وحدة الإقامة: {impact['residency']} شخص",
        f"   🛬 جدول الوصول: {impact['arrivals']} صف "
        f"(+{impact['arrival_companions']} مرافق)",
    ]

    if impact["reports"]:
        lines += [
            "",
            f"🚫 **الحذف ممنوع** — لهذا الاسم **{impact['reports']}** تقرير طبي.",
            "حذفه يفقد بيانات التقارير والإحصائيات.",
            "",
            "💡 استخدم **🧳 أرشيف المسافرين** لإخفائه من القوائم بلا حذف.",
        ]
        kb = [[InlineKeyboardButton("🔙 رجوع", callback_data=f"pcdel:menu:{page}")]]
    else:
        lines += ["", "⚠️ **لا يمكن التراجع عن الحذف.**"]
        kb = [
            [InlineKeyboardButton("🗑️ نعم، احذف نهائياً",
                                  callback_data=f"pcdel:go:{key}:{page}")],
            [InlineKeyboardButton("🔙 إلغاء", callback_data=f"pcdel:menu:{page}")],
        ]

    await query.edit_message_text(
        "\n".join(lines), reply_markup=InlineKeyboardMarkup(kb),
        parse_mode=ParseMode.MARKDOWN,
    )


@require_admin
async def handle_pcdel_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    parts = query.data.split(":")
    try:
        key, page = parts[2], int(parts[3])
    except Exception:
        await query.answer("⚠️ بيانات غير صالحة", show_alert=True)
        return

    from services.patients_service import purge_deletable_family
    ok, info = purge_deletable_family(key)
    if ok:
        await query.answer(f"🗑️ حُذِف {info}", show_alert=False)
    else:
        await query.answer(f"⚠️ {info}", show_alert=True)
    await _render_pcdel_list(query, page)


# =============================================================================
# 🧳 أرشيف المسافرين — إخفاء أسماء من سافروا عن قوائم المستخدمين
# =============================================================================
# ⚠️ لا حذف إطلاقاً: يُضبَط `Patient.archived_at` فقط، فيختفي الاسم من كل
# قوائم **اختيار** المرضى (عبر مصدرَي الحقيقة الوحيدين
# `report_flow_patient_visible`/`_type_visible` في patient_selector/_data.py)
# بينما تبقى كل بياناته التاريخية سليمة تماماً للتقارير والإحصائيات.
# العملية عكوسة بالكامل: زر "↩️ عاد" يُعيد الاسم للقوائم فوراً.

_ARCHIVE_PER_PAGE = 8


def _archive_nav_row(prefix: str, page: int, total_pages: int) -> list:
    """صف تنقّل الصفحات لشاشتَي الأرشيف (نفس نمط بقية شاشات هذا الملف)."""
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("◀️ السابق", callback_data=f"{prefix}:{page - 1}"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton("التالي ▶️", callback_data=f"{prefix}:{page + 1}"))
    return nav


@require_admin
async def handle_patient_archive_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """الشاشة الرئيسية لأرشيف المسافرين."""
    query = update.callback_query
    await query.answer()

    try:
        from services.patients_service import (
            get_archived_patients_count, get_patients_paginated_by_archive,
        )
        active_count = get_patients_paginated_by_archive(per_page=1)[1]
        archived_count = get_archived_patients_count()
    except Exception as e:
        logger.error(f"❌ [parch] خطأ في تحميل الأعداد: {e}", exc_info=True)
        active_count = archived_count = 0

    context.user_data.pop("_pex", None)   # إلغاء أي معالج خروج مفتوح
    try:
        from services.patient_exit_service import pending_documentation
        pending_count = len(pending_documentation())
    except Exception:
        pending_count = 0

    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton(f"🚪 تسجيل سفر أو وفاة ({active_count})", callback_data="parch:pick:0")],
        [InlineKeyboardButton(f"📦 المسافرون والمتوفون ({archived_count})", callback_data="parch:list:0")],
        [InlineKeyboardButton("🔙 رجوع", callback_data="manage_patients")],
    ])

    await query.edit_message_text(
        "🚪 **سفر / وفاة**\n\n"
        "✈️ **السفر:**\n"
        "• يُنشر في قروب المغادرين، ويظهر لمختص الخدمات لتوثيق المغادرة\n"
        "• يبقى المريض ظاهراً في كل القوائم\n"
        "• يختفي من الإقامات فقط، بعد توثيق الخدمات للمغادرة\n\n"
        "🕊️ **الوفاة:** يختفي من قوائم المترجمين والإقامات مباشرة\n\n"
        "✅ **لا يُحذف أي شيء** — تقاريره السابقة تبقى في الإحصائيات.\n"
        "↩️ يمكن إرجاعه في أي وقت إن عاد.\n\n"
        f"⏳ **بانتظار توثيق الخدمات:** {pending_count}",
        reply_markup=keyboard,
        parse_mode=ParseMode.MARKDOWN,
    )


@require_admin
async def handle_patient_archive_pick(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """قائمة المرضى النشطين — الضغط على اسم يحدّده كمسافر."""
    query = update.callback_query
    await query.answer()
    try:
        page = int(query.data.split(":")[2])
    except Exception:
        page = 0
    await _render_archive_pick(query, page)


async def _render_archive_pick(query, page: int):
    """يرسم شاشة "تحديد مسافر" لصفحة محدَّدة.

    ⚠️ منفصلة عن المعالِج عمداً ولا تستدعي `query.answer()`: تُستدعى أيضاً
    من `handle_patient_archive_toggle` بعد تنفيذ الأرشفة، وتيليجرام يسمح
    بالرد على الاستعلام **مرة واحدة فقط** (والرد الثاني يسقط باستثناء).
    كما أن `CallbackQuery` كائن غير قابل للتعديل في PTB v20، فلا يصحّ
    تمرير الصفحة بإعادة كتابة `query.data`."""
    from services.patients_service import get_patients_paginated_by_archive
    patients, total_count, total_pages = get_patients_paginated_by_archive(
        page=page, per_page=_ARCHIVE_PER_PAGE, archived=False,
    )

    keyboard = []
    if not patients:
        text = "🚪 **تسجيل سفر أو وفاة**\n\n⚠️ لا توجد أسماء نشطة."
    else:
        text = (
            "🚪 **تسجيل سفر أو وفاة**\n\n"
            f"📊 **النشطون:** {total_count}   •   "
            f"📄 **صفحة:** {page + 1} من {total_pages}\n\n"
            "اختر المريض:"
        )
        for p in patients:
            marker = " 💊" if p.get("patient_type") == "pharmacy_only" else ""
            keyboard.append([InlineKeyboardButton(
                f"👤 {p['name']}{marker}", callback_data=f"pex:start:{p['id']}:{page}"
            )])

    if patients:
        keyboard.insert(0, [_search_btn("pexit")])
    nav = _archive_nav_row("parch:pick", page, total_pages)
    if nav:
        keyboard.append(nav)
    keyboard.append([InlineKeyboardButton("🔙 رجوع", callback_data="parch:menu")])

    await query.edit_message_text(
        text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.MARKDOWN,
    )


@require_admin
async def handle_patient_archive_list(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """قائمة المسافرين المؤرشفين — الضغط على اسم يُعيده للقوائم."""
    query = update.callback_query
    await query.answer()
    try:
        page = int(query.data.split(":")[2])
    except Exception:
        page = 0
    await _render_archive_list(query, page)


async def _render_archive_list(query, page: int):
    """يرسم شاشة "المسافرون المؤرشفون" — انظر شرح الفصل في _render_archive_pick."""
    from services.patients_service import get_patients_paginated_by_archive
    patients, total_count, total_pages = get_patients_paginated_by_archive(
        page=page, per_page=_ARCHIVE_PER_PAGE, archived=True,
    )

    keyboard = []
    if not patients:
        text = (
            "📦 **المسافرون والمتوفون**\n\n"
            "لا يوجد أي مريض مسجَّل خروجه حالياً."
        )
    else:
        text = (
            "📦 **المسافرون والمتوفون**\n\n"
            f"📊 **العدد:** {total_count}   •   "
            f"📄 **صفحة:** {page + 1} من {total_pages}\n\n"
            "✈️ سافر  •  🕊️ توفي  •  ⏳ لم توثّقه الخدمات بعد\n"
            "اضغط على اسم مريض **عاد** لإرجاعه:"
        )
        for p in patients:
            when = p.get("exit_date") or (
                p["archived_at"].strftime('%Y-%m-%d') if p.get("archived_at") else "")
            when_txt = f" — {when}" if when else ""
            icon = {"traveled": "✈️", "deceased": "🕊️"}.get(p.get("exit_type"), "🧳")
            wait = " ⏳" if p.get("exit_type") and not p.get("exit_documented") else ""
            keyboard.append([InlineKeyboardButton(
                f"{icon} {p['name']}{when_txt}{wait}", callback_data=f"pex:undoask:{p['id']}:{page}"
            )])

    if patients:
        keyboard.insert(0, [_search_btn("parch")])
    nav = _archive_nav_row("parch:list", page, total_pages)
    if nav:
        keyboard.append(nav)
    keyboard.append([InlineKeyboardButton("🔙 رجوع", callback_data="parch:menu")])

    await query.edit_message_text(
        text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.MARKDOWN,
    )


@require_admin
async def handle_patient_archive_toggle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """ينفّذ الأرشفة (parch:do) أو الإرجاع (parch:undo) ثم يعيد عرض نفس القائمة
    والصفحة — حتى يستطيع الأدمن تحديد عدة مسافرين متتاليين بلا رجوع يدوي."""
    query = update.callback_query

    parts = query.data.split(":")
    action = parts[1]                      # "do" | "undo"
    try:
        patient_id = int(parts[2])
        page = int(parts[3]) if len(parts) > 3 else 0
    except Exception:
        await query.answer("⚠️ بيانات غير صالحة", show_alert=True)
        return

    archiving = (action == "do")

    if archiving:
        from services.patients_service import set_patient_archived
        name = set_patient_archived(patient_id, archived=True)
    else:
        # ↩️ عاد: إرجاع موحّد (المترجمون + المرافقون + الإقامة + الخدمات)
        from services.patient_exit_service import revert_exit
        name = revert_exit(patient_id, by_id=query.from_user.id if query.from_user else None)

    if name is None:
        await query.answer("⚠️ لم يتم العثور على المريض", show_alert=True)
    elif archiving:
        # ✅ escape_md_v1 غير لازم هنا: query.answer نص خام بلا parse_mode
        await query.answer(f"✈️ {name} — أصبح مخفياً عن المستخدمين", show_alert=False)
    else:
        await query.answer(f"↩️ {name} — عاد للقوائم", show_alert=False)

    # إعادة عرض نفس الشاشة والصفحة بعد التغيير (بلا رد ثانٍ على الاستعلام)
    if archiving:
        await _render_archive_pick(query, page)
    else:
        await _render_archive_list(query, page)

@require_admin
async def handle_view_patient_names(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """عرض أسماء المرضى مع التصفح بالصفحات"""
    query = update.callback_query
    await query.answer()
    
    # استخراج رقم الصفحة من callback_data
    page = 0
    if query.data.startswith("sched_patient_page:"):
        try:
            page = int(query.data.split(":")[1])
        except Exception:
            page = 0
    
    ITEMS_PER_PAGE = 10
    
    # استخدام الخدمة الموحدة
    try:
        from services.patients_service import get_patients_paginated
        patients, total_count, total_pages = get_patients_paginated(page=page, per_page=ITEMS_PER_PAGE)
    except Exception as e:
        logger.error(f"❌ خطأ في تحميل المرضى: {e}")
        patients, total_count, total_pages = [], 0, 0
    
    if not patients:
        text = "📋 **قائمة أسماء المرضى**\n\n⚠️ لا توجد أسماء مسجلة"
    else:
        start_num = page * ITEMS_PER_PAGE + 1
        text = f"📋 **قائمة أسماء المرضى**\n\n"
        text += f"📊 **العدد الكلي:** {total_count}\n"
        text += f"📄 **الصفحة:** {page + 1} من {total_pages}\n\n"
        
        for i, patient in enumerate(patients, start_num):
            # ✅ وسم مرضى صرف الأدوية/المستلزمات حتى يميّزهم الأدمن في القائمة
            marker = " 💊" if patient.get('patient_type') == "pharmacy_only" else ""
            text += f"{i}. {patient['name']}{marker}\n"
    
    # أزرار التنقل
    nav_buttons = []
    if page > 0:
        nav_buttons.append(InlineKeyboardButton("◀️ السابق", callback_data=f"sched_patient_page:{page - 1}"))
    if page < total_pages - 1:
        nav_buttons.append(InlineKeyboardButton("التالي ▶️", callback_data=f"sched_patient_page:{page + 1}"))
    
    keyboard = []
    if patients:
        keyboard.append([_search_btn("pview")])
    if nav_buttons:
        keyboard.append(nav_buttons)
    keyboard.append([InlineKeyboardButton("🔙 رجوع", callback_data="manage_patients")])
    
    await query.edit_message_text(
        text,
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode=ParseMode.MARKDOWN
    )

async def handle_add_patient_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """بدء إضافة اسم مريض جديد — أولاً اختيار نوع ظهور المريض"""
    query = update.callback_query
    await query.answer()

    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("🌍 جميع المستخدمين", callback_data="ptype:general")],
        [InlineKeyboardButton("💊 مرضى صرف الأدوية والمستلزمات الطبية", callback_data="ptype:pharmacy")],
        [InlineKeyboardButton("🏙️ مرضى تشناي", callback_data="ptype:chennai")],
        [InlineKeyboardButton("🔙 رجوع", callback_data="manage_patients")],
        [InlineKeyboardButton("❌ إلغاء", callback_data="cancel_patient_input")]
    ])

    await query.edit_message_text(
        "➕ **إضافة مريض جديد**\n\n"
        "👁️ **أين يظهر اسم هذا المريض؟**\n\n"
        "🌍 **جميع المستخدمين** — يظهر في كل الأقسام والتقارير (كالمعتاد).\n\n"
        "💊 **مرضى صرف الأدوية والمستلزمات الطبية** — يظهر فقط داخل "
        "💊 صرف الأدوية و🩺 المستلزمات الطبية، ولا يظهر لأي قسم آخر.\n\n"
        "🏙️ **مرضى تشناي** — يظهر في قسم «🏙️ تقارير تشناي» حصراً ولا يظهر "
        "في تقارير المترجمين الاعتيادية، وتُنشَر تقاريره ومرفقاتها الورقية "
        "في مجموعة تشناي الخاصة. يبقى ظاهراً بشكل طبيعي في الرعاية الصحية "
        "والصيدلية.",
        reply_markup=keyboard,
        parse_mode=ParseMode.MARKDOWN
    )
    return "ADD_PATIENT_TYPE"


@require_admin
async def handle_patient_type_choice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """معالجة اختيار نوع ظهور المريض ثم طلب الاسم"""
    query = update.callback_query
    await query.answer()

    choice = (query.data or "").split(":", 1)[-1]
    if choice == "pharmacy":
        context.user_data['new_patient_type'] = "pharmacy_only"
        type_label = "💊 مرضى صرف الأدوية والمستلزمات الطبية"
    elif choice == "chennai":
        context.user_data['new_patient_type'] = "chennai"
        type_label = "🏙️ مرضى تشناي"
    else:
        context.user_data['new_patient_type'] = None  # general — الافتراضي
        type_label = "🌍 جميع المستخدمين"

    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("🔙 رجوع", callback_data="add_patient_name")],
        [InlineKeyboardButton("❌ إلغاء", callback_data="cancel_patient_input")]
    ])

    await query.edit_message_text(
        f"➕ **إضافة اسم مريض جديد**\n\n"
        f"👁️ **النوع:** {type_label}\n\n"
        f"📝 اكتب الاسم الكامل للمريض:\n"
        f"مثال: أحمد محمد",
        reply_markup=keyboard,
        parse_mode=ParseMode.MARKDOWN
    )
    return "ADD_PATIENT_NAME"

def _clear_patient_companion_state(context: ContextTypes.DEFAULT_TYPE) -> None:
    """يمسح كل مفاتيح إضافة المريض/المرافقين — يمنع تسرّب حالة قديمة لمحاولة لاحقة."""
    for key in ('new_patient_type', 'new_patient_id', 'new_patient_name',
                'new_patient_type_label', 'companion_count', 'companion_index',
                'companion_names'):
        context.user_data.pop(key, None)


async def handle_cancel_patient_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if query:
        await query.answer()
    _clear_patient_companion_state(context)
    await handle_manage_patients(update, context)
    return ConversationHandler.END

async def handle_patient_name_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """معالجة إدخال اسم المريض الجديد - يستخدم الخدمة الموحدة"""
    name = update.message.text.strip()
    
    if not name or len(name) < 2:
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("🔙 رجوع", callback_data="manage_patients")],
            [InlineKeyboardButton("❌ إلغاء", callback_data="cancel_patient_input")]
        ])
        await update.message.reply_text(
            "⚠️ **خطأ:** الاسم قصير جداً\n\n"
            "يرجى إدخال اسم صحيح:",
            reply_markup=keyboard,
            parse_mode=ParseMode.MARKDOWN
        )
        return "ADD_PATIENT_NAME"
    
    # إضافة الاسم باستخدام الخدمة الموحدة
    try:
        from services.patients_service import add_patient, get_patient_by_name

        # ✅ نوع ظهور المريض المُختار في الخطوة السابقة (None = general)
        patient_type = context.user_data.pop('new_patient_type', None)
        type_label = (
            "💊 مرضى صرف الأدوية والمستلزمات الطبية"
            if patient_type == "pharmacy_only"
            else "🌍 جميع المستخدمين"
        )

        # التحقق من عدم التكرار
        existing = get_patient_by_name(name)
        if existing:
            keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 رجوع", callback_data="manage_patients")]])
            await update.message.reply_text(
                f"⚠️ **الاسم موجود مسبقاً:** {name}",
                reply_markup=keyboard,
                parse_mode=ParseMode.MARKDOWN
            )
            return ConversationHandler.END

        patient_id = add_patient(name, patient_type=patient_type)

        if patient_id:
            keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 رجوع", callback_data="manage_patients")]])
            await update.message.reply_text(
                f"✅ **تم إضافة الاسم:** {name}\n"
                f"👁️ **النوع:** {type_label}\n\n"
                f"📝 يمكنك إضافة المزيد أو الرجوع للقائمة",
                reply_markup=keyboard,
                parse_mode=ParseMode.MARKDOWN
            )
        else:
            await update.message.reply_text(
                f"❌ **خطأ في الإضافة**",
                parse_mode=ParseMode.MARKDOWN
            )
        return ConversationHandler.END
    except Exception as e:
        logger.error(f"Error adding patient: {e}")
        await update.message.reply_text(
            f"❌ **خطأ في الحفظ:** {str(e)}",
            parse_mode=ParseMode.MARKDOWN
        )
        return ConversationHandler.END



@require_admin
async def handle_start_patient_with_companions(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """بدء تدفق منفصل تماماً: مريض جديد مرتبط بمرافقين (خدمات عامة/إقامة).

    ✅ منفصل عمداً عن "➕ إضافة اسم جديد" (بقرار المستخدم) — لا شاشة اختيار
    نوع هنا: المريض يبقى ظاهراً بشكل طبيعي كأي مريض "عام" في كل الشاشات
    الأخرى (تقارير طبية...)، لكنه يُميَّز بنوع "companion_parent" ليظهر
    أيضاً حصراً في 🔧 الخدمات العامة و🪪 الإقامة مع مرافقيه — والمرافقون
    أنفسهم بنوع "companion" كالمعتاد (مخفيّون في كل مكان آخر).
    """
    query = update.callback_query
    await query.answer()

    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("🔙 رجوع", callback_data="manage_patients")],
        [InlineKeyboardButton("❌ إلغاء", callback_data="cancel_patient_input")]
    ])

    await query.edit_message_text(
        "🤝 **إضافة مريض جديد مع مرافقين**\n\n"
        "🌍 اسم المريض سيظهر في جميع الشاشات كالمعتاد.\n"
        "👥 أسماء المرافقين ستظهر فقط داخل 🔧 الخدمات العامة و🪪 الإقامة.\n\n"
        "📝 اكتب اسم المريض:",
        reply_markup=keyboard,
        parse_mode=ParseMode.MARKDOWN
    )
    return "PWC_PATIENT_NAME"


async def handle_pwc_patient_name_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """معالجة اسم المريض في تدفق 'مريض جديد مع مرافقين' — النوع دائماً عام"""
    name = update.message.text.strip()

    if not name or len(name) < 2:
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("🔙 رجوع", callback_data="manage_patients")],
            [InlineKeyboardButton("❌ إلغاء", callback_data="cancel_patient_input")]
        ])
        await update.message.reply_text(
            "⚠️ **خطأ:** الاسم قصير جداً\n\nيرجى إدخال اسم صحيح:",
            reply_markup=keyboard,
            parse_mode=ParseMode.MARKDOWN
        )
        return "PWC_PATIENT_NAME"

    try:
        from services.patients_service import add_patient, get_patient_by_name

        existing = get_patient_by_name(name)
        if existing:
            keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 رجوع", callback_data="manage_patients")]])
            await update.message.reply_text(
                f"⚠️ **الاسم موجود مسبقاً:** {name}",
                reply_markup=keyboard,
                parse_mode=ParseMode.MARKDOWN
            )
            return ConversationHandler.END

        # ✅ "companion_parent" يبقى ظاهراً كـ"general" في كل الشاشات الأخرى
        # (نفس معاملة None سابقاً)، مع تمييزه إضافياً ليظهر حصراً أيضاً في
        # 🔧 الخدمات العامة و🪪 الإقامة (انظر shared/selectors/patient_selector).
        #
        # ⚠️ لا يُنشَأ أي ResidencyProfile هنا — كان يُنشَأ سابقاً فوراً عبر
        # _create_residency_profile_for_companion_flow() (محذوفة الآن)، فيظهر
        # الاسم في "🪪 الإقامة" و"📋 الأسماء المعلّقة" (الوصول) معاً في آنٍ
        # واحد، بما فيها اسم المرافق داخل تفاصيل الملف — قبل أن يُستخدَم الاسم
        # فعلياً في "🛬 الوصول" حتى. بطلب المستخدم: مرحلتان منفصلتان لا تتداخلان
        # — الملف السكني يُنشأ الآن فقط عند تأكيد "🛬 الوصول"
        # (create_profiles_from_arrival_batch في modules/general_services/
        # arrivals/flow.py)، فيختفي الاسم من "الأسماء المعلّقة" ويظهر في
        # "الإقامة" في نفس اللحظة بالضبط — لا تداخل.
        patient_id = add_patient(name, patient_type="companion_parent", pending_arrival=True)

        if not patient_id:
            await update.message.reply_text("❌ **خطأ في الإضافة**", parse_mode=ParseMode.MARKDOWN)
            return ConversationHandler.END

        context.user_data['new_patient_id'] = patient_id
        context.user_data['new_patient_name'] = name
        context.user_data['new_patient_type_label'] = "🌍 جميع المستخدمين"

        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("✅ نعم", callback_data="pcomp:yes")],
            [InlineKeyboardButton("❌ لا", callback_data="pcomp:no")],
        ])
        await update.message.reply_text(
            f"✅ **تم إضافة المريض:** {name}\n\n"
            f"👥 هل يوجد مرافق (مرافقون) لهذا المريض؟",
            reply_markup=keyboard,
            parse_mode=ParseMode.MARKDOWN
        )
        return "ADD_PATIENT_COMPANION_ASK"
    except Exception as e:
        logger.error(f"Error adding patient with companions: {e}")
        await update.message.reply_text(
            f"❌ **خطأ في الحفظ:** {str(e)}",
            parse_mode=ParseMode.MARKDOWN
        )
        return ConversationHandler.END


async def handle_companion_ask_choice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """معالجة الإجابة على سؤال 'هل يوجد مرافق؟'"""
    query = update.callback_query
    await query.answer()

    choice = (query.data or "").split(":", 1)[-1]
    patient_name = context.user_data.get('new_patient_name', '')

    if choice == "no":
        context.user_data.pop('new_patient_id', None)
        context.user_data.pop('new_patient_name', None)
        context.user_data.pop('new_patient_type_label', None)

        keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 رجوع", callback_data="manage_patients")]])
        await query.edit_message_text(
            f"✅ **تم إضافة الاسم:** {patient_name}\n\n"
            f"📝 يمكنك إضافة المزيد أو الرجوع للقائمة",
            reply_markup=keyboard,
            parse_mode=ParseMode.MARKDOWN
        )
        return ConversationHandler.END

    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("❌ إلغاء", callback_data="cancel_patient_input")]
    ])
    await query.edit_message_text(
        f"👥 **إضافة مرافقين لـ:** {patient_name}\n\n"
        f"🔢 كم عدد المرافقين؟ (اكتب رقماً)",
        reply_markup=keyboard,
        parse_mode=ParseMode.MARKDOWN
    )
    return "ADD_PATIENT_COMPANION_COUNT"


async def handle_companion_count_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """معالجة إدخال عدد المرافقين"""
    text = update.message.text.strip()

    if not text.isdigit() or not (1 <= int(text) <= 20):
        await update.message.reply_text(
            "⚠️ **خطأ:** يرجى إدخال رقم صحيح بين 1 و20.",
            parse_mode=ParseMode.MARKDOWN
        )
        return "ADD_PATIENT_COMPANION_COUNT"

    count = int(text)
    context.user_data['companion_count'] = count
    context.user_data['companion_index'] = 1
    context.user_data['companion_names'] = []

    await update.message.reply_text(
        f"📝 اكتب اسم المرافق رقم 1 من {count}:",
        parse_mode=ParseMode.MARKDOWN
    )
    return "ADD_PATIENT_COMPANION_NAME"


async def handle_companion_name_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """معالجة إدخال اسم مرافق واحد ثم الانتقال للتالي أو الإنهاء"""
    name = update.message.text.strip()

    if not name or len(name) < 2:
        await update.message.reply_text(
            "⚠️ **خطأ:** الاسم قصير جداً\n\nيرجى إدخال اسم صحيح:",
            parse_mode=ParseMode.MARKDOWN
        )
        return "ADD_PATIENT_COMPANION_NAME"

    try:
        from services.patients_service import add_patient
        # ✅ أسماء المرافقين لا تُفحص للتكرار عمداً — قد يتكرر نفس الاسم
        # لمرافقين مختلفين لمرضى مختلفين، وهذا مقبول (راجع الخطة المعتمدة).
        # ⚠️ skip_dedup=True ضروري فعلياً لتحقيق هذا — بدونه، إن تطابق اسم
        # المرافق صدفة مع أي مريض موجود مسبقاً (مريض عادي من تقرير طبي
        # مثلاً)، كانت add_patient تُعيد id ذلك المريض بلا تحديث
        # patient_type/companion_of_id إطلاقاً (خلل حقيقي مُبلَّغ عنه: زر
        # حذف المرافقين لا يظهر لذلك المرافق تحديداً، وحذف المريض لا
        # يحذفه معه — لأنه لم يُربَط بمريضه أصلاً).
        # ✅ الربط بالمريض: بدونه كانت معلومة "مرافقو هذا المريض" غير موجودة
        # في القاعدة إطلاقاً رغم إدخالهما معاً هنا — فيضطر تدفق الواصلين
        # لسؤال "هل يوجد مرافق؟" ثم اختيار كل مرافق يدوياً من قائمة الجميع.
        add_patient(
            name,
            patient_type="companion",
            companion_of_id=context.user_data.get("new_patient_id"),
            pending_arrival=True,
            skip_dedup=True,
        )
    except Exception as e:
        logger.error(f"Error adding companion: {e}")
        await update.message.reply_text(
            f"❌ **خطأ في الحفظ:** {str(e)}",
            parse_mode=ParseMode.MARKDOWN
        )
        return "ADD_PATIENT_COMPANION_NAME"

    context.user_data.setdefault('companion_names', []).append(name)
    index = context.user_data.get('companion_index', 1)
    count = context.user_data.get('companion_count', 0)

    if index < count:
        context.user_data['companion_index'] = index + 1
        await update.message.reply_text(
            f"📝 اكتب اسم المرافق رقم {index + 1} من {count}:",
            parse_mode=ParseMode.MARKDOWN
        )
        return "ADD_PATIENT_COMPANION_NAME"

    # ✅ اكتملت كل أسماء المرافقين — رسالة نجاح واحدة مجمَّعة
    patient_name = context.user_data.get('new_patient_name', '')
    companion_names = context.user_data.get('companion_names', [])
    summary = "\n".join(f"👤 {n}" for n in companion_names)

    for key in ('new_patient_id', 'new_patient_name', 'new_patient_type_label',
                'companion_count', 'companion_index', 'companion_names'):
        context.user_data.pop(key, None)

    keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 رجوع", callback_data="manage_patients")]])
    await update.message.reply_text(
        f"✅ **تم إضافة المريض والمرافقين بنجاح**\n\n"
        f"🧍 **المريض:** {patient_name}\n"
        f"👥 **المرافقون ({len(companion_names)}):**\n{summary}",
        reply_markup=keyboard,
        parse_mode=ParseMode.MARKDOWN
    )
    return ConversationHandler.END

@require_admin
async def handle_delete_patient_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """واجهة حذف اسم مريض مع التصفح بالصفحات"""
    query = update.callback_query
    await query.answer()
    
    # استخراج رقم الصفحة
    page = 0
    if query.data.startswith("delete_patient_page:"):
        try:
            page = int(query.data.split(":")[1])
        except Exception:
            page = 0
    
    ITEMS_PER_PAGE = 8
    
    # استخدام الخدمة الموحدة
    try:
        from services.patients_service import get_patients_paginated
        patients, total_count, total_pages = get_patients_paginated(page=page, per_page=ITEMS_PER_PAGE)
    except Exception as e:
        logger.error(f"❌ خطأ في تحميل المرضى: {e}")
        patients, total_count, total_pages = [], 0, 0
    
    if not patients:
        await query.edit_message_text(
            "⚠️ **لا توجد أسماء لحذفها**",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 رجوع", callback_data="manage_patients")]]),
            parse_mode=ParseMode.MARKDOWN
        )
        return
    
    # عرض الأسماء مع أزرار حذف
    # ✅ المرافقون (patient_type="companion") مستبعَدون عمداً من
    # get_patients_paginated نفسها (قرار سابق — لا يظهرون كصفوف مستقلة في
    # هذه الشاشة). لكن هذا كان يترك مرافقي "companion_parent" بلا أي طريقة
    # للوصول إليهم لحذفهم بمفردهم، وبلا حذف تلقائي معهم عند حذف المريض —
    # يُعرَضون الآن كأزرار فرعية تحت كل "مريض جديد مع مرافقين" مباشرة.
    from services.patients_service import get_companions_for_patient
    keyboard = []
    for patient in patients:
        # حفظ الأسماء في context للوصول إليها لاحقاً
        context.user_data.setdefault('patient_names_cache', {})[patient['id']] = patient['name']
        keyboard.append([InlineKeyboardButton(
            f"🗑️ {patient['name']}",
            callback_data=f"del_patient:{patient['id']}"  # تقصير callback_data
        )])
        if patient.get('patient_type') == 'companion_parent':
            for comp in get_companions_for_patient(patient['id']):
                context.user_data.setdefault('patient_names_cache', {})[comp['id']] = comp['name']
                keyboard.append([InlineKeyboardButton(
                    f"   └ 🗑️ {comp['name']} (مرافق)",
                    callback_data=f"del_patient:{comp['id']}"
                )])

    # أزرار التنقل
    nav_buttons = []
    if page > 0:
        nav_buttons.append(InlineKeyboardButton("◀️ السابق", callback_data=f"delete_patient_page:{page - 1}"))
    if page < total_pages - 1:
        nav_buttons.append(InlineKeyboardButton("التالي ▶️", callback_data=f"delete_patient_page:{page + 1}"))
    
    if nav_buttons:
        keyboard.append(nav_buttons)
    keyboard.append([InlineKeyboardButton("🔙 رجوع", callback_data="manage_patients")])
    
    await query.edit_message_text(
        f"🗑️ **حذف اسم مريض**\n\n"
        f"📊 **العدد:** {total_count} | 📄 الصفحة: {page + 1}/{total_pages}\n\n"
        f"اختر الاسم المراد حذفه:",
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode=ParseMode.MARKDOWN
    )

@require_admin
async def handle_confirm_delete(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """تأكيد حذف اسم مريض - يستخدم الخدمة الموحدة"""
    query = update.callback_query
    await query.answer()
    
    # استخراج البيانات (del_patient:id)
    parts = query.data.split(':')
    if len(parts) < 2 or not parts[1].isdigit():
        logger.warning(f"Received invalid delete confirmation: {query.data}")
        await query.edit_message_text("❌ خطأ: طلب حذف غير صالح.")
        return ConversationHandler.END
    
    patient_id = int(parts[1])
    # جلب الاسم من الكاش أو من قاعدة البيانات
    name_to_delete = context.user_data.get('patient_names_cache', {}).get(patient_id, '')
    if not name_to_delete:
        try:
            from services.patients_service import get_patient_by_id
            patient = get_patient_by_id(patient_id)
            if patient:
                name_to_delete = patient.get('name', f'مريض #{patient_id}')
        except Exception:
            name_to_delete = f'مريض #{patient_id}'
    
    # حذف المريض باستخدام الخدمة الموحدة
    try:
        from services.patients_service import delete_patient, get_patients_count
        
        success = delete_patient(patient_id)
        
        if success:
            remaining_count = get_patients_count()
            await query.edit_message_text(
                f"✅ **تم حذف الاسم:** {name_to_delete}\n\n"
                f"📊 **عدد الأسماء المتبقية:** {remaining_count}",
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 رجوع", callback_data="manage_patients")]]),
                parse_mode=ParseMode.MARKDOWN
            )
        else:
            await query.edit_message_text(
                f"❌ **فشل حذف الاسم:** {name_to_delete}",
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 رجوع", callback_data="manage_patients")]]),
                parse_mode=ParseMode.MARKDOWN
            )
    except Exception as e:
        logger.error(f"Error deleting patient: {e}")
        await query.edit_message_text(
            f"❌ **خطأ في الحذف:** {str(e)}",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 رجوع", callback_data="manage_patients")]]),
            parse_mode=ParseMode.MARKDOWN
        )

@require_admin
async def handle_edit_patient_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """واجهة تعديل اسم مريض مع التصفح بالصفحات"""
    query = update.callback_query
    await query.answer()
    
    # استخراج رقم الصفحة
    page = 0
    if query.data.startswith("edit_patient_page:"):
        try:
            page = int(query.data.split(":")[1])
        except Exception:
            page = 0
    
    ITEMS_PER_PAGE = 8
    
    # استخدام الخدمة الموحدة
    try:
        from services.patients_service import get_patients_paginated
        patients, total_count, total_pages = get_patients_paginated(page=page, per_page=ITEMS_PER_PAGE)
    except Exception as e:
        logger.error(f"❌ خطأ في تحميل المرضى: {e}")
        patients, total_count, total_pages = [], 0, 0
    
    if not patients:
        await query.edit_message_text(
            "⚠️ **لا توجد أسماء لتعديلها**",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 رجوع", callback_data="manage_patients")]]),
            parse_mode=ParseMode.MARKDOWN
        )
        return
    
    # عرض الأسماء مع أزرار تعديل
    keyboard = []
    for patient in patients:
        # حفظ الأسماء في context للوصول إليها لاحقاً
        context.user_data.setdefault('patient_names_cache', {})[patient['id']] = patient['name']
        keyboard.append([InlineKeyboardButton(
            f"✏️ {patient['name']}",
            callback_data=f"edit_patient:{patient['id']}"  # تقصير callback_data
        )])
    
    # أزرار التنقل
    nav_buttons = []
    if page > 0:
        nav_buttons.append(InlineKeyboardButton("◀️ السابق", callback_data=f"edit_patient_page:{page - 1}"))
    if page < total_pages - 1:
        nav_buttons.append(InlineKeyboardButton("التالي ▶️", callback_data=f"edit_patient_page:{page + 1}"))
    
    keyboard.insert(0, [_search_btn("pedit")])
    if nav_buttons:
        keyboard.append(nav_buttons)
    keyboard.append([InlineKeyboardButton("🔙 رجوع", callback_data="manage_patients")])
    
    await query.edit_message_text(
        f"✏️ **تعديل اسم مريض**\n\n"
        f"📊 **العدد:** {total_count} | 📄 الصفحة: {page + 1}/{total_pages}\n\n"
        f"اختر الاسم المراد تعديله:",
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode=ParseMode.MARKDOWN
    )

@require_admin
async def handle_select_edit(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """معالجة اختيار اسم للتعديل - يستخدم ID بدل الindex"""
    query = update.callback_query
    await query.answer()
    
    # استخراج البيانات (edit_patient:id)
    parts = query.data.split(':')
    if len(parts) < 2 or not parts[1].isdigit():
        await query.edit_message_text("❌ خطأ في البيانات")
        return ConversationHandler.END
    
    patient_id = int(parts[1])
    # جلب الاسم من الكاش أو من قاعدة البيانات
    old_name = context.user_data.get('patient_names_cache', {}).get(patient_id, '')
    if not old_name:
        try:
            from services.patients_service import get_patient_by_id
            patient = get_patient_by_id(patient_id)
            if patient:
                old_name = patient.get('name', f'مريض #{patient_id}')
        except Exception:
            old_name = f'مريض #{patient_id}'
    
    # حفظ في context
    context.user_data['edit_patient_id'] = patient_id
    context.user_data['edit_patient_old_name'] = old_name
    
    await query.edit_message_text(
        f"✏️ **تعديل اسم المريض**\n\n"
        f"📝 **الاسم الحالي:** {old_name}\n\n"
        f"اكتب الاسم الجديد:",
        parse_mode=ParseMode.MARKDOWN
    )
    
    return "EDIT_NAME_INPUT"

async def handle_edit_name_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """معالجة إدخال الاسم الجديد للتعديل - يستخدم الخدمة الموحدة"""
    new_name = update.message.text.strip()
    
    if not new_name or len(new_name) < 2:
        await update.message.reply_text(
            "⚠️ **خطأ:** الاسم قصير جداً\n\n"
            "يرجى إدخال اسم صحيح:",
            parse_mode=ParseMode.MARKDOWN
        )
        return "EDIT_NAME_INPUT"
    
    # الحصول على البيانات المحفوظة
    patient_id = context.user_data.get('edit_patient_id')
    old_name = context.user_data.get('edit_patient_old_name')
    
    if patient_id is None or old_name is None:
        await update.message.reply_text("❌ **خطأ:** لم يتم اختيار اسم للتعديل", parse_mode=ParseMode.MARKDOWN)
        return ConversationHandler.END
    
    # تعديل الاسم باستخدام الخدمة الموحدة
    try:
        from services.patients_service import update_patient
        
        success = update_patient(patient_id, new_name)
        
        # مسح البيانات المحفوظة
        context.user_data.pop('edit_patient_id', None)
        context.user_data.pop('edit_patient_old_name', None)
        
        keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 رجوع", callback_data="manage_patients")]])
        
        if success:
            await update.message.reply_text(
                f"✅ **تم تعديل الاسم بنجاح**\n\n"
                f"📝 **من:** {old_name}\n"
                f"📝 **إلى:** {new_name}",
                reply_markup=keyboard,
                parse_mode=ParseMode.MARKDOWN
            )
        else:
            await update.message.reply_text(
                f"❌ **فشل تعديل الاسم**",
                reply_markup=keyboard,
                parse_mode=ParseMode.MARKDOWN
            )
        return ConversationHandler.END
    except Exception as e:
        logger.error(f"Error updating patient: {e}")
        await update.message.reply_text(
            f"❌ **خطأ في الحفظ:** {str(e)}",
            parse_mode=ParseMode.MARKDOWN
        )
        return ConversationHandler.END


# =============================================================================
# 🔄 تغيير نوع ظهور مريض موجود (عام / صيدلية فقط / تشناي)
# =============================================================================
# ⚠️ بلا أي خطوة إدخال نصّي (اختيار أزرار فقط) — معالِجات مستقلة عن
# patient_names_conv عمداً، نفس اتفاقية parch:/pcdel: أدناه، لا حاجة
# لإقحامها في آلة حالات التعديل/الإضافة الأكبر.

_PTYPE_LABELS = {
    None: "🌍 جميع المستخدمين",
    "general": "🌍 جميع المستخدمين",
    "pharmacy_only": "💊 مرضى صرف الأدوية والمستلزمات الطبية",
    "chennai": "🏙️ مرضى تشناي",
}


def _ptype_label(t) -> str:
    return _PTYPE_LABELS.get(t, f"❓ {t}")


@require_admin
async def handle_edit_patient_type_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """قائمة مرضى مُصفّحة لاختيار من سيتغيّر نوعه — نفس تصفّح '✏️ تعديل اسم'."""
    query = update.callback_query
    await query.answer()

    page = 0
    if query.data.startswith("edit_patient_type_page:"):
        try:
            page = int(query.data.split(":")[1])
        except Exception:
            page = 0

    ITEMS_PER_PAGE = 8
    try:
        from services.patients_service import get_patients_paginated
        patients, total_count, total_pages = get_patients_paginated(page=page, per_page=ITEMS_PER_PAGE)
    except Exception as e:
        logger.error(f"❌ خطأ في تحميل المرضى: {e}")
        patients, total_count, total_pages = [], 0, 0

    # ⚠️ "companion" مستبعَد أصلاً من get_patients_paginated. "companion_parent"
    # يُستبعَد هنا أيضاً: نوعه يُستخدَم لتجميع مرافقيه في شاشات أخرى (شاشة
    # الحذف) — تغييره هنا كان سيُفقِد ذلك التجميع بصمت بلا فائدة موازية
    # (هذه الشاشة لعلاج "نوع ظهور" خاطئ، لا لمرضى المرافقين البنيويين).
    patients = [p for p in patients if p.get('patient_type') != 'companion_parent']

    if not patients:
        await query.edit_message_text(
            "⚠️ **لا توجد أسماء لتغيير نوعها**",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 رجوع", callback_data="manage_patients")]]),
            parse_mode=ParseMode.MARKDOWN
        )
        return

    keyboard = []
    for patient in patients:
        context.user_data.setdefault('patient_names_cache', {})[patient['id']] = patient['name']
        label = _ptype_label(patient.get('patient_type'))
        keyboard.append([InlineKeyboardButton(
            f"🔄 {patient['name']} — {label}",
            callback_data=f"sel_ptype:{patient['id']}"
        )])

    nav_buttons = []
    if page > 0:
        nav_buttons.append(InlineKeyboardButton("◀️ السابق", callback_data=f"edit_patient_type_page:{page - 1}"))
    if page < total_pages - 1:
        nav_buttons.append(InlineKeyboardButton("التالي ▶️", callback_data=f"edit_patient_type_page:{page + 1}"))
    keyboard.insert(0, [_search_btn("ptype")])
    if nav_buttons:
        keyboard.append(nav_buttons)
    keyboard.append([InlineKeyboardButton("🔙 رجوع", callback_data="manage_patients")])

    await query.edit_message_text(
        f"🔄 **تغيير نوع ظهور مريض**\n\n"
        f"📊 **العدد:** {total_count} | 📄 الصفحة: {page + 1}/{total_pages}\n\n"
        f"اختر الاسم المراد تغيير نوعه:",
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode=ParseMode.MARKDOWN
    )


@require_admin
async def handle_select_patient_type(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """عرض النوع الحالي + أزرار الأنواع الثلاثة (نفس خيارات الإضافة)."""
    query = update.callback_query
    await query.answer()

    parts = query.data.split(':')
    if len(parts) < 2 or not parts[1].isdigit():
        await query.edit_message_text("❌ خطأ في البيانات")
        return
    patient_id = int(parts[1])

    name = context.user_data.get('patient_names_cache', {}).get(patient_id, '')
    current_type = None
    try:
        from services.patients_service import get_patient_by_id
        patient = get_patient_by_id(patient_id)
        if patient:
            name = name or patient.get('name', f'مريض #{patient_id}')
            current_type = patient.get('patient_type')
    except Exception:
        pass
    name = name or f'مريض #{patient_id}'

    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("🌍 جميع المستخدمين", callback_data=f"set_ptype:{patient_id}:general")],
        [InlineKeyboardButton("💊 صيدلية فقط", callback_data=f"set_ptype:{patient_id}:pharmacy")],
        [InlineKeyboardButton("🏙️ مرضى تشناي", callback_data=f"set_ptype:{patient_id}:chennai")],
        [InlineKeyboardButton("🔙 رجوع", callback_data="edit_patient_type")],
    ])
    await query.edit_message_text(
        f"🔄 **تغيير نوع ظهور المريض**\n\n"
        f"📝 **الاسم:** {name}\n"
        f"👁️ **النوع الحالي:** {_ptype_label(current_type)}\n\n"
        f"اختر النوع الجديد:",
        reply_markup=keyboard,
        parse_mode=ParseMode.MARKDOWN
    )


@require_admin
async def handle_set_patient_type(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """تنفيذ التغيير الفعلي عبر update_patient_type()."""
    query = update.callback_query
    await query.answer()

    parts = query.data.split(':')
    if len(parts) < 3 or not parts[1].isdigit():
        await query.edit_message_text("❌ خطأ في البيانات")
        return
    patient_id = int(parts[1])
    choice = parts[2]

    new_type = {"pharmacy": "pharmacy_only", "chennai": "chennai"}.get(choice)  # general → None
    new_label = _ptype_label(new_type)

    name = context.user_data.get('patient_names_cache', {}).get(patient_id, f'مريض #{patient_id}')
    old_type = None
    try:
        from services.patients_service import get_patient_by_id
        existing = get_patient_by_id(patient_id)
        if existing:
            old_type = existing.get('patient_type')
    except Exception:
        pass

    keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 رجوع", callback_data="manage_patients")]])
    try:
        from services.patients_service import update_patient_type
        success = update_patient_type(patient_id, new_type)
        if success:
            await query.edit_message_text(
                f"✅ **تم تغيير النوع بنجاح**\n\n"
                f"📝 **الاسم:** {name}\n"
                f"📝 **من:** {_ptype_label(old_type)}\n"
                f"📝 **إلى:** {new_label}",
                reply_markup=keyboard,
                parse_mode=ParseMode.MARKDOWN
            )
        else:
            await query.edit_message_text("❌ **فشل تغيير النوع**", reply_markup=keyboard, parse_mode=ParseMode.MARKDOWN)
    except Exception as e:
        logger.error(f"Error updating patient type: {e}")
        await query.edit_message_text(f"❌ **خطأ في الحفظ:** {str(e)}", reply_markup=keyboard, parse_mode=ParseMode.MARKDOWN)


# ================================================
# إدارة المستشفيات
# ================================================

HOSPITALS_PER_PAGE = 10

async def handle_manage_hospitals(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """إدارة المستشفيات"""
    query = update.callback_query
    await query.answer()
    
    from services.hospitals_service import get_all_hospitals
    hospitals = get_all_hospitals()
    
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("📋 عرض جميع المستشفيات", callback_data="view_hospitals:0")],
        [InlineKeyboardButton("➕ إضافة مستشفى جديد", callback_data="add_hospital")],
        [InlineKeyboardButton("✏️ تعديل مستشفى", callback_data="edit_hospital:0")],
        [InlineKeyboardButton("🗑️ حذف مستشفى", callback_data="delete_hospital:0")],
        [InlineKeyboardButton("🔙 رجوع", callback_data="sys_menu:back")]
    ])
    
    await query.edit_message_text(
        f"🏥 **إدارة المستشفيات**\n\n"
        f"📊 **عدد المستشفيات:** {len(hospitals)}\n\n"
        f"اختر العملية:",
        reply_markup=keyboard,
        parse_mode=ParseMode.MARKDOWN
    )
    return ConversationHandler.END


async def handle_view_hospitals(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """عرض المستشفيات مع صفحات"""
    query = update.callback_query
    await query.answer()
    
    # استخراج رقم الصفحة
    page = 0
    if ":" in query.data:
        try:
            page = int(query.data.split(":")[1])
        except Exception:
            page = 0
    
    from services.hospitals_service import get_all_hospitals
    hospitals = get_all_hospitals()
    
    if not hospitals:
        keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 رجوع", callback_data="manage_hospitals")]])
        await query.edit_message_text(
            "📋 **قائمة المستشفيات**\n\n⚠️ لا توجد مستشفيات مسجلة",
            reply_markup=keyboard,
            parse_mode=ParseMode.MARKDOWN
        )
        return
    
    # حساب الصفحات
    total_pages = (len(hospitals) + HOSPITALS_PER_PAGE - 1) // HOSPITALS_PER_PAGE
    start_idx = page * HOSPITALS_PER_PAGE
    end_idx = min(start_idx + HOSPITALS_PER_PAGE, len(hospitals))
    
    # بناء النص
    text = f"📋 **قائمة المستشفيات** (صفحة {page + 1}/{total_pages})\n\n"
    text += f"📊 **الإجمالي:** {len(hospitals)} مستشفى\n\n"
    
    for i, hospital in enumerate(hospitals[start_idx:end_idx], start_idx + 1):
        text += f"{i}. {hospital}\n"
    
    # أزرار التنقل
    nav_buttons = []
    if page > 0:
        nav_buttons.append(InlineKeyboardButton("◀️ السابق", callback_data=f"view_hospitals:{page-1}"))
    if page < total_pages - 1:
        nav_buttons.append(InlineKeyboardButton("التالي ▶️", callback_data=f"view_hospitals:{page+1}"))
    
    keyboard = []
    if nav_buttons:
        keyboard.append(nav_buttons)
    keyboard.append([InlineKeyboardButton("🔙 رجوع", callback_data="manage_hospitals")])
    
    try:
        await query.edit_message_text(
            text,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode=ParseMode.MARKDOWN
        )
    except Exception:
        await query.message.reply_text(
            text,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode=ParseMode.MARKDOWN
        )


async def handle_add_hospital(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """بدء إضافة مستشفى جديد"""
    query = update.callback_query
    await query.answer()

    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("🔙 رجوع", callback_data="manage_hospitals")],
        [InlineKeyboardButton("❌ إلغاء", callback_data="cancel_hospital_input")]
    ])

    await query.edit_message_text(
        "➕ **إضافة مستشفى جديد**\n\n"
        "🏥 اكتب اسم المستشفى بالإنجليزي:\n"
        "مثال: Apollo Hospital, Bangalore",
        reply_markup=keyboard,
        parse_mode=ParseMode.MARKDOWN
    )
    return "ADD_HOSPITAL"

async def handle_cancel_hospital_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if query:
        await query.answer()
    await handle_manage_hospitals(update, context)
    return ConversationHandler.END


async def handle_hospital_name_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """معالجة إدخال اسم المستشفى الجديد"""
    name = update.message.text.strip()
    
    if not name or len(name) < 3:
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("🔙 رجوع", callback_data="manage_hospitals")],
            [InlineKeyboardButton("❌ إلغاء", callback_data="cancel_hospital_input")]
        ])
        await update.message.reply_text(
            "⚠️ **خطأ:** الاسم قصير جداً\n\n"
            "يرجى إدخال اسم صحيح:",
            reply_markup=keyboard,
            parse_mode=ParseMode.MARKDOWN
        )
        return "ADD_HOSPITAL"
    
    from services.hospitals_service import add_hospital, get_all_hospitals
    
    # التحقق من عدم التكرار
    existing = get_all_hospitals()
    if name.lower().strip() in [h.lower().strip() for h in existing]:
        await update.message.reply_text(
            f"⚠️ **المستشفى موجود بالفعل:** {name}",
            parse_mode=ParseMode.MARKDOWN
        )
        return "ADD_HOSPITAL"
    
    # إضافة المستشفى
    if add_hospital(name):
        keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 رجوع", callback_data="manage_hospitals")]])
        await update.message.reply_text(
            f"✅ **تم إضافة المستشفى:** {name}",
            reply_markup=keyboard,
            parse_mode=ParseMode.MARKDOWN
        )
        return ConversationHandler.END
    else:
        await update.message.reply_text(
            "❌ **خطأ في الحفظ**",
            parse_mode=ParseMode.MARKDOWN
        )
        return ConversationHandler.END


async def handle_delete_hospital_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """عرض قائمة المستشفيات للحذف"""
    query = update.callback_query
    await query.answer()
    
    # استخراج رقم الصفحة
    page = 0
    if ":" in query.data:
        try:
            page = int(query.data.split(":")[1])
        except Exception:
            page = 0
    
    from services.hospitals_service import get_all_hospitals
    hospitals = get_all_hospitals()
    
    if not hospitals:
        keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 رجوع", callback_data="manage_hospitals")]])
        await query.edit_message_text(
            "⚠️ **لا توجد مستشفيات للحذف**",
            reply_markup=keyboard,
            parse_mode=ParseMode.MARKDOWN
        )
        return
    
    # حساب الصفحات
    total_pages = (len(hospitals) + HOSPITALS_PER_PAGE - 1) // HOSPITALS_PER_PAGE
    start_idx = page * HOSPITALS_PER_PAGE
    end_idx = min(start_idx + HOSPITALS_PER_PAGE, len(hospitals))
    
    # أزرار الحذف
    keyboard = []
    for i, hospital in enumerate(hospitals[start_idx:end_idx], start_idx):
        short_name = hospital[:30] + "..." if len(hospital) > 30 else hospital
        keyboard.append([InlineKeyboardButton(
            f"🗑️ {short_name}",
            callback_data=f"confirm_del_hosp:{i}"
        )])
    
    # أزرار التنقل
    nav_buttons = []
    if page > 0:
        nav_buttons.append(InlineKeyboardButton("◀️", callback_data=f"delete_hospital:{page-1}"))
    if page < total_pages - 1:
        nav_buttons.append(InlineKeyboardButton("▶️", callback_data=f"delete_hospital:{page+1}"))
    
    if nav_buttons:
        keyboard.append(nav_buttons)
    keyboard.append([InlineKeyboardButton("🔙 رجوع", callback_data="manage_hospitals")])
    
    await query.edit_message_text(
        f"🗑️ **حذف مستشفى** (صفحة {page + 1}/{total_pages})\n\n"
        f"اختر المستشفى المراد حذفه:",
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode=ParseMode.MARKDOWN
    )


async def handle_confirm_delete_hospital(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """تأكيد حذف مستشفى"""
    query = update.callback_query
    await query.answer()
    
    # استخراج index المستشفى
    try:
        idx = int(query.data.split(":")[1])
    except Exception:
        await query.edit_message_text("❌ خطأ في البيانات")
        return
    
    from services.hospitals_service import get_all_hospitals
    hospitals = get_all_hospitals()
    
    if idx >= len(hospitals):
        await query.edit_message_text("❌ المستشفى غير موجود")
        return
    
    hospital_name = hospitals[idx]
    
    # حفظ في context للتأكيد
    context.user_data['delete_hospital_name'] = hospital_name
    
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ نعم، احذف", callback_data="do_delete_hospital")],
        [InlineKeyboardButton("❌ إلغاء", callback_data="manage_hospitals")]
    ])
    
    await query.edit_message_text(
        f"⚠️ **تأكيد الحذف**\n\n"
        f"هل أنت متأكد من حذف:\n\n"
        f"🏥 **{hospital_name}**",
        reply_markup=keyboard,
        parse_mode=ParseMode.MARKDOWN
    )


async def handle_do_delete_hospital(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """تنفيذ حذف المستشفى"""
    query = update.callback_query
    await query.answer()
    
    hospital_name = context.user_data.get('delete_hospital_name')
    if not hospital_name:
        await query.edit_message_text("❌ خطأ: لم يتم تحديد المستشفى")
        return
    
    from services.hospitals_service import delete_hospital
    
    if delete_hospital(hospital_name):
        keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 رجوع", callback_data="manage_hospitals")]])
        await query.edit_message_text(
            f"✅ **تم حذف المستشفى:** {hospital_name}",
            reply_markup=keyboard,
            parse_mode=ParseMode.MARKDOWN
        )
    else:
        keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 رجوع", callback_data="manage_hospitals")]])
        await query.edit_message_text(
            f"❌ **فشل حذف المستشفى:** {hospital_name}",
            reply_markup=keyboard,
            parse_mode=ParseMode.MARKDOWN
        )
    
    context.user_data.pop('delete_hospital_name', None)


async def handle_edit_hospital_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """عرض قائمة المستشفيات للتعديل"""
    query = update.callback_query
    await query.answer()
    
    # استخراج رقم الصفحة
    page = 0
    if ":" in query.data:
        try:
            page = int(query.data.split(":")[1])
        except Exception:
            page = 0
    
    from services.hospitals_service import get_all_hospitals
    hospitals = get_all_hospitals()
    
    if not hospitals:
        keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 رجوع", callback_data="manage_hospitals")]])
        await query.edit_message_text(
            "⚠️ **لا توجد مستشفيات للتعديل**",
            reply_markup=keyboard,
            parse_mode=ParseMode.MARKDOWN
        )
        return
    
    # حساب الصفحات
    total_pages = (len(hospitals) + HOSPITALS_PER_PAGE - 1) // HOSPITALS_PER_PAGE
    start_idx = page * HOSPITALS_PER_PAGE
    end_idx = min(start_idx + HOSPITALS_PER_PAGE, len(hospitals))
    
    # أزرار التعديل
    keyboard = []
    for i, hospital in enumerate(hospitals[start_idx:end_idx], start_idx):
        short_name = hospital[:30] + "..." if len(hospital) > 30 else hospital
        keyboard.append([InlineKeyboardButton(
            f"✏️ {short_name}",
            callback_data=f"select_edit_hosp:{i}"
        )])
    
    # أزرار التنقل
    nav_buttons = []
    if page > 0:
        nav_buttons.append(InlineKeyboardButton("◀️", callback_data=f"edit_hospital:{page-1}"))
    if page < total_pages - 1:
        nav_buttons.append(InlineKeyboardButton("▶️", callback_data=f"edit_hospital:{page+1}"))
    
    if nav_buttons:
        keyboard.append(nav_buttons)
    keyboard.append([InlineKeyboardButton("🔙 رجوع", callback_data="manage_hospitals")])
    
    await query.edit_message_text(
        f"✏️ **تعديل مستشفى** (صفحة {page + 1}/{total_pages})\n\n"
        f"اختر المستشفى المراد تعديله:",
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode=ParseMode.MARKDOWN
    )


async def handle_select_edit_hospital(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """اختيار مستشفى للتعديل"""
    query = update.callback_query
    await query.answer()
    
    # استخراج index المستشفى
    try:
        idx = int(query.data.split(":")[1])
    except Exception:
        await query.edit_message_text("❌ خطأ في البيانات")
        return
    
    from services.hospitals_service import get_all_hospitals
    hospitals = get_all_hospitals()
    
    if idx >= len(hospitals):
        await query.edit_message_text("❌ المستشفى غير موجود")
        return
    
    hospital_name = hospitals[idx]
    
    # حفظ في context
    context.user_data['edit_hospital_name'] = hospital_name
    
    await query.edit_message_text(
        f"✏️ **تعديل المستشفى**\n\n"
        f"📍 **الاسم الحالي:**\n{hospital_name}\n\n"
        f"اكتب الاسم الجديد:",
        parse_mode=ParseMode.MARKDOWN
    )
    return "EDIT_HOSPITAL"


async def handle_hospital_edit_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """معالجة إدخال الاسم الجديد للمستشفى"""
    new_name = update.message.text.strip()
    old_name = context.user_data.get('edit_hospital_name')
    
    if not old_name:
        await update.message.reply_text("❌ خطأ: لم يتم تحديد المستشفى")
        return ConversationHandler.END
    
    if not new_name or len(new_name) < 3:
        await update.message.reply_text(
            "⚠️ **خطأ:** الاسم قصير جداً\n\n"
            "يرجى إدخال اسم صحيح:",
            parse_mode=ParseMode.MARKDOWN
        )
        return "EDIT_HOSPITAL"
    
    from services.hospitals_service import update_hospital
    
    if update_hospital(old_name, new_name):
        keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 رجوع", callback_data="manage_hospitals")]])
        await update.message.reply_text(
            f"✅ **تم تعديل المستشفى**\n\n"
            f"📝 **من:** {old_name}\n"
            f"📝 **إلى:** {new_name}",
            reply_markup=keyboard,
            parse_mode=ParseMode.MARKDOWN
        )
    else:
        keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 رجوع", callback_data="manage_hospitals")]])
        await update.message.reply_text(
            f"❌ **فشل تعديل المستشفى**",
            reply_markup=keyboard,
            parse_mode=ParseMode.MARKDOWN
        )
    
    context.user_data.pop('edit_hospital_name', None)
    return ConversationHandler.END


def register(app):
    """تسجيل الهاندلرز"""
    
    # معالج callback منفصل لزر الرجوع من أسماء المرضى (خارج ConversationHandler)
    app.add_handler(CallbackQueryHandler(
        back_to_schedule_menu, 
        pattern="^back_to_schedule$"
    ))
    
    conv = ConversationHandler(
        entry_points=[
            MessageHandler(filters.Regex("^📅 إدارة الجدول$"), start_schedule_management),
            # ✅ نقطة دخول إضافية من قائمة "🛠️ إدارة النظام" الجديدة (admin_system_menu.py)
            CallbackQueryHandler(start_schedule_management, pattern=r"^goto:schedule$"),
            CallbackQueryHandler(handle_schedule_choice, pattern="^upload_schedule$|^view_schedule$|^track_reports$|^send_notifications$|^daily_patients$|^back_to_main$")
        ],
        states={
            UPLOAD_SCHEDULE: [
                MessageHandler(filters.PHOTO, upload_schedule_image),
                CallbackQueryHandler(cancel_upload, pattern="^cancel_upload$"),
            ],
            CONFIRM_SCHEDULE: [
                CallbackQueryHandler(confirm_schedule_save, pattern="^confirm_schedule$|^cancel_upload$"),
            ],
            VIEW_SCHEDULE: [
                CallbackQueryHandler(back_to_schedule_menu, pattern="^back_to_schedule$"),
            ]
        },
        fallbacks=[
            CallbackQueryHandler(send_reminders_to_late_translators, pattern="^remind_late$"),
            CallbackQueryHandler(send_notifications_menu, pattern="^general_notification$|^daily_report$"),
            CallbackQueryHandler(track_daily_reports, pattern="^refresh_tracking$|^send_reminders$"),
            CallbackQueryHandler(start_daily_patients_from_schedule, pattern="^daily_patients$"),
            MessageHandler(filters.Regex("^إلغاء$|^الغاء$|^cancel$"), cancel_upload)
        ],
        name="admin_schedule_management_conv",
        per_chat=True,
        per_user=True,
        per_message=False,
    )
    
    # دالة wrapper لإضافة اسم (لحل مشكلة async)
    @require_admin
    async def start_add_patient_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
        return await handle_add_patient_name(update, context)
    
    # ConversationHandler لإدارة الأسماء (إضافة وتعديل)
    patient_names_conv = ConversationHandler(
        entry_points=[
            CallbackQueryHandler(handle_select_edit, pattern="^edit_patient:\\d+$"),
            CallbackQueryHandler(start_add_patient_name, pattern="^add_patient_name$"),
            # ✅ نقطة دخول منفصلة تماماً: مريض جديد مع مرافقين (خدمات عامة/إقامة)
            CallbackQueryHandler(handle_start_patient_with_companions, pattern="^add_patient_with_companions$"),
        ],
        states={
            "EDIT_NAME_INPUT": [
                MessageHandler(filters.TEXT & ~filters.COMMAND, handle_edit_name_input)
            ],
            # ✅ خطوة جديدة قبل إدخال الاسم: اختيار نوع ظهور المريض
            # (🌍 جميع المستخدمين / 💊 صرف الأدوية والمستلزمات فقط)
            "ADD_PATIENT_TYPE": [
                CallbackQueryHandler(handle_patient_type_choice, pattern="^ptype:(general|pharmacy|chennai)$")
            ],
            "ADD_PATIENT_NAME": [
                MessageHandler(filters.TEXT & ~filters.COMMAND, handle_patient_name_input),
                # 🔙 رجوع من شاشة إدخال الاسم → العودة لشاشة اختيار النوع
                CallbackQueryHandler(start_add_patient_name, pattern="^add_patient_name$")
            ],
            # ✅ اسم المريض في تدفق "مريض جديد مع مرافقين" المنفصل — لا نوع يُختار (عام دائماً)
            "PWC_PATIENT_NAME": [
                MessageHandler(filters.TEXT & ~filters.COMMAND, handle_pwc_patient_name_input),
                CallbackQueryHandler(handle_start_patient_with_companions, pattern="^add_patient_with_companions$")
            ],
            # ✅ حالات سؤال المرافقين — مشتركة بين تدفق "➕ إضافة اسم جديد" (لم يعد
            # يستخدمها) وتدفق "🤝 مريض جديد مع مرافقين" الجديد (المستخدم الفعلي الآن)
            "ADD_PATIENT_COMPANION_ASK": [
                CallbackQueryHandler(handle_companion_ask_choice, pattern="^pcomp:(yes|no)$")
            ],
            "ADD_PATIENT_COMPANION_COUNT": [
                MessageHandler(filters.TEXT & ~filters.COMMAND, handle_companion_count_input)
            ],
            "ADD_PATIENT_COMPANION_NAME": [
                MessageHandler(filters.TEXT & ~filters.COMMAND, handle_companion_name_input)
            ]
        },
        fallbacks=[
            CallbackQueryHandler(handle_manage_patients, pattern="^manage_patients$"),
            CallbackQueryHandler(handle_cancel_patient_input, pattern="^cancel_patient_input$")
        ],
        per_chat=True,
        per_user=True,
        per_message=False,
        name="patient_names_conv"
    )
    
    # إضافة معالجات لأزرار إدارة الأسماء
    app.add_handler(patient_names_conv)  # تسجيل ConversationHandler أولاً
    app.add_handler(CallbackQueryHandler(handle_manage_patients, pattern="^manage_patients$"))
    # عرض المرضى مع التصفح بالصفحات
    app.add_handler(CallbackQueryHandler(handle_view_patient_names, pattern="^view_patient_names$"))
    app.add_handler(CallbackQueryHandler(handle_view_patient_names, pattern="^sched_patient_page:\\d+$"))
    # حذف المرضى مع التصفح
    app.add_handler(CallbackQueryHandler(handle_delete_patient_name, pattern="^delete_patient_name$"))
    app.add_handler(CallbackQueryHandler(handle_delete_patient_name, pattern="^delete_patient_page:\\d+$"))
    app.add_handler(CallbackQueryHandler(handle_confirm_delete, pattern="^del_patient:\\d+$"))
    # تعديل المرضى مع التصفح
    app.add_handler(CallbackQueryHandler(handle_edit_patient_name, pattern="^edit_patient_name$"))
    app.add_handler(CallbackQueryHandler(handle_edit_patient_name, pattern="^edit_patient_page:\\d+$"))
    app.add_handler(CallbackQueryHandler(handle_select_edit, pattern="^edit_patient:\\d+$"))
    # 🔄 تغيير نوع ظهور مريض موجود — أزرار فقط، بلا إدخال نصّي، فمستقلة عن patient_names_conv
    app.add_handler(CallbackQueryHandler(handle_edit_patient_type_menu, pattern="^edit_patient_type$"))
    app.add_handler(CallbackQueryHandler(handle_edit_patient_type_menu, pattern="^edit_patient_type_page:\\d+$"))
    app.add_handler(CallbackQueryHandler(handle_select_patient_type, pattern="^sel_ptype:\\d+$"))
    app.add_handler(CallbackQueryHandler(handle_set_patient_type, pattern="^set_ptype:\\d+:(general|pharmacy|chennai)$"))
    # 🧳 أرشيف المسافرين — إخفاء/إعادة أسماء المرضى عن قوائم المستخدمين
    app.add_handler(CallbackQueryHandler(handle_patient_archive_menu, pattern="^parch:menu$"))
    # 🚪 معالج تسجيل السفر/الوفاة (pex:) — انظر admin_patient_exit.py
    from bot.handlers.admin.admin_patient_exit import register as _register_patient_exit
    _register_patient_exit(app)
    app.add_handler(CallbackQueryHandler(handle_patient_archive_pick, pattern="^parch:pick:\\d+$"))
    app.add_handler(CallbackQueryHandler(handle_patient_archive_list, pattern="^parch:list:\\d+$"))
    app.add_handler(CallbackQueryHandler(handle_patient_archive_toggle, pattern="^parch:(do|undo):\\d+:\\d+$"))
    # 🗑️ حذف كامل لاسم أُضيف عبر "🤝 مريض جديد مع مرافقين"
    app.add_handler(CallbackQueryHandler(handle_pcdel_list, pattern="^pcdel:menu(:\\d+)?$"))
    # ⚠️ المفتاح صار `p-<id>`/`r-<id>` لا رقماً — نمط `\\d+` كان سيرفض
    # الضغطة بصمت (تسقط لمعالِج الاحتياط العام بلا أي أثر ظاهر للأدمن).
    app.add_handler(CallbackQueryHandler(handle_pcdel_pick, pattern="^pcdel:pick:[pr]-\\d+:\\d+$"))
    app.add_handler(CallbackQueryHandler(handle_pcdel_confirm, pattern="^pcdel:go:[pr]-\\d+:\\d+$"))

    # إدارة المستشفيات مسجّلة في admin_hospitals_management.py فقط — لا تسجيل هنا.

    app.add_handler(conv)
