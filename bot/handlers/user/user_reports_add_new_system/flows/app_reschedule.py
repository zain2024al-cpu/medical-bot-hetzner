# =============================
# flows/app_reschedule.py
# مسار تأجيل موعد - APPOINTMENT RESCHEDULE FLOW
# =============================

import logging
import calendar
from datetime import datetime, date
from zoneinfo import ZoneInfo
from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.ext import ContextTypes

from ..states import APP_RESCHEDULE_REASON, APP_RESCHEDULE_RETURN_DATE, APP_RESCHEDULE_RETURN_REASON, APP_RESCHEDULE_TRANSLATOR
from ..utils import _nav_buttons, MONTH_NAMES_AR, WEEKDAYS_AR
from ...user_reports_add_helpers import validate_text_input
from .shared import show_translator_selection

logger = logging.getLogger(__name__)

TIMEZONE = 'Asia/Kolkata'


RESCHEDULE_ACTION = "تأجيل موعد"
BOOKING_ACTION = "حجز موعد"

# 📅 سبب التأجيل — اختيار بزر (يُحصى لاحقاً) + تفاصيل اختيارية
RESCHEDULE_CAUSES = [
    ("doctor",     "👨‍⚕️ الطبيب غير موجود"),
    ("patient",    "🧍 المريض لم ينزل / لم يتجاوب"),
    ("translator", "⏰ تأخير من المترجم"),
    ("other",      "✍️ سبب آخر"),
]
_CAUSE_LABEL = dict(RESCHEDULE_CAUSES)


def cause_text(label: str) -> str:
    """التسمية بلا الإيموجي في أولها (للحفظ والنشر)."""
    return label.split(" ", 1)[1] if " " in label else label


def is_booking(context) -> bool:
    return (context.user_data.get("report_tmp") or {}).get("medical_action") == BOOKING_ACTION


def reason_prompt(context):
    """(النص، الأزرار) لخطوة السبب — تُستعمل عند البدء وعند الرجوع (🔙)."""
    if is_booking(context):
        return ("🗓️ **حجز موعد**\n\n📝 ما سبب/غرض الموعد؟\n"
                "(مثال: مراجعة، فحوصات، استشارة، استلام نتائج…)",
                _nav_buttons(show_back=True))
    rows = [[InlineKeyboardButton(lbl, callback_data=f"resch_cause:{key}")]
            for key, lbl in RESCHEDULE_CAUSES]
    rows.append([InlineKeyboardButton("🔙 رجوع", callback_data="nav:back"),
                 InlineKeyboardButton("❌ إلغاء", callback_data="nav:cancel")])
    return ("🔁 **تأجيل موعد**\n\n❓ ما سبب تأجيل الموعد؟", InlineKeyboardMarkup(rows))


async def start_appointment_reschedule_flow(message, context):
    """بدء مسار المواعيد: «تأجيل موعد» (سبب بزر) أو «حجز موعد» (غرض نصّي).
    كلاهما على نفس flow_type=appointment_reschedule — يختلفان بـ medical_action."""
    rt = context.user_data.setdefault("report_tmp", {})
    if rt.get("medical_action") != BOOKING_ACTION:
        rt["medical_action"] = RESCHEDULE_ACTION
    rt["current_flow"] = "appointment_reschedule"
    # بدء جديد (قد يكون تبديلاً بين تأجيل/حجز بنفس flow_type فلا تمسحها
    # آلية _STALE_CONTENT_KEYS) ⇒ لا نُبقي سبباً من المحاولة السابقة.
    for k in ("app_reschedule_cause", "app_reschedule_reason", "app_reschedule_return_reason"):
        rt.pop(k, None)
    context.user_data['_conversation_state'] = APP_RESCHEDULE_REASON

    text, kb = reason_prompt(context)
    await message.reply_text(text, reply_markup=kb, parse_mode="Markdown")
    return APP_RESCHEDULE_REASON


async def handle_reschedule_cause(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """اختيار سبب التأجيل بزر ⇒ تفاصيل اختيارية (أو إلزامية لـ «سبب آخر»)."""
    query = update.callback_query
    await query.answer()
    key = query.data.split(":", 1)[1]
    rt = context.user_data.setdefault("report_tmp", {})
    if key == "skip":
        cause = rt.get("app_reschedule_cause")
        if not cause:
            text, kb = reason_prompt(context)
            await query.edit_message_text(text, reply_markup=kb, parse_mode="Markdown")
            return APP_RESCHEDULE_REASON
        rt["app_reschedule_reason"] = cause
        await query.edit_message_text(f"✅ **سبب التأجيل:** {cause}", parse_mode="Markdown")
        await _show_reschedule_calendar(query.message, context)
        context.user_data['_conversation_state'] = APP_RESCHEDULE_RETURN_DATE
        return APP_RESCHEDULE_RETURN_DATE
    if key not in _CAUSE_LABEL:
        return APP_RESCHEDULE_REASON
    rt["app_reschedule_cause"] = cause_text(_CAUSE_LABEL[key]) if key != "other" else ""
    if key == "other":
        msg = "✍️ **سبب آخر**\n\nاكتب سبب تأجيل الموعد:"
        kb = _nav_buttons(show_back=True)
    else:
        msg = (f"✅ **السبب:** {_CAUSE_LABEL[key]}\n\n"
               f"📝 اكتب تفاصيل إضافية إن وُجدت، أو اضغط «تخطي»:")
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("⏭️ تخطي", callback_data="resch_cause:skip")],
            [InlineKeyboardButton("🔙 تغيير السبب", callback_data="resch_cause:change"),
             InlineKeyboardButton("❌ إلغاء", callback_data="nav:cancel")],
        ])
    await query.edit_message_text(msg, reply_markup=kb, parse_mode="Markdown")
    return APP_RESCHEDULE_REASON


async def handle_reschedule_cause_change(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    context.user_data.setdefault("report_tmp", {}).pop("app_reschedule_cause", None)
    text, kb = reason_prompt(context)
    await query.edit_message_text(text, reply_markup=kb, parse_mode="Markdown")
    return APP_RESCHEDULE_REASON


async def handle_app_reschedule_reason(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """نص في خطوة السبب: غرض الحجز، أو تفاصيل/سبب التأجيل."""
    text = update.message.text.strip()
    rt = context.user_data.setdefault("report_tmp", {})
    booking = is_booking(context)
    cause = rt.get("app_reschedule_cause")

    # تأجيل بلا اختيار سبب بعد ⇒ أعِد عرض الأزرار (السبب بالزر أولاً)
    if not booking and cause is None:
        t, kb = reason_prompt(context)
        await update.message.reply_text("⚠️ اختر السبب من الأزرار أولاً:\n\n" + t,
                                        reply_markup=kb, parse_mode="Markdown")
        return APP_RESCHEDULE_REASON

    valid, msg = validate_text_input(text, min_length=3)
    if not valid:
        await update.message.reply_text(
            f"⚠️ **خطأ: {msg}**\n\n"
            + ("يرجى إدخال سبب/غرض الموعد:" if booking else "يرجى إدخال السبب:"),
            reply_markup=_nav_buttons(show_back=True),
            parse_mode="Markdown"
        )
        return APP_RESCHEDULE_REASON

    reason = text if (booking or not cause) else f"{cause} — {text}"
    rt["app_reschedule_reason"] = reason
    rt["current_flow"] = "appointment_reschedule"
    rt["medical_action"] = BOOKING_ACTION if booking else RESCHEDULE_ACTION

    logger.info(f"💾 تم حفظ app_reschedule_reason: {reason}")

    await update.message.reply_text("✅ تم الحفظ")
    await _show_reschedule_calendar(update.message, context)

    context.user_data['_conversation_state'] = APP_RESCHEDULE_RETURN_DATE
    return APP_RESCHEDULE_RETURN_DATE


async def finish_booking_after_time(message, context):
    """حجز موعد: بعد التاريخ والوقت لا توجد خطوة «سبب العودة» (الغرض أُدخل
    أولاً) ⇒ مباشرة لاختيار المترجم."""
    rt = context.user_data.setdefault("report_tmp", {})
    rt.setdefault("app_reschedule_return_reason", "")
    await show_translator_selection(message, context, "appointment_reschedule")
    context.user_data['_conversation_state'] = APP_RESCHEDULE_TRANSLATOR
    return APP_RESCHEDULE_TRANSLATOR


async def _show_reschedule_calendar(message, context, year=None, month=None):
    """عرض تقويم لاختيار تاريخ العودة — ✅ شكل موحَّد تماماً مع بقية شاشات
    "تاريخ العودة" في كل المسارات (نفس رأس الشهر بالأسهم، نفس مسمّيات أيام
    الأسبوع، علامة 📍 لليوم، أرقام بصفر، إخفاء الأيام الماضية). مُعرّفات
    الاستدعاء (reschedule_cal_day / reschedule_cal_nav) لم تتغيّر إطلاقاً."""
    now = datetime.now(ZoneInfo(TIMEZONE))
    today = now.date()
    year = year or now.year
    month = month or now.month

    cal = calendar.Calendar(firstweekday=calendar.SATURDAY)
    weeks = cal.monthdayscalendar(year, month)

    prev_month = month - 1 if month > 1 else 12
    prev_year = year if month > 1 else year - 1
    next_month = month + 1 if month < 12 else 1
    next_year = year if month < 12 else year + 1

    keyboard = []
    keyboard.append([
        InlineKeyboardButton("⬅️", callback_data=f"reschedule_cal_nav:prev:{prev_year}:{prev_month}"),
        InlineKeyboardButton(f"{MONTH_NAMES_AR.get(month, month)} {year}", callback_data="noop"),
        InlineKeyboardButton("➡️", callback_data=f"reschedule_cal_nav:next:{next_year}:{next_month}"),
    ])
    keyboard.append([InlineKeyboardButton(d, callback_data="noop") for d in WEEKDAYS_AR])

    for week in weeks:
        row = []
        for day in week:
            if day == 0:
                row.append(InlineKeyboardButton(" ", callback_data="noop"))
            else:
                current_date = date(year, month, day)
                date_str = f"{year}-{month:02d}-{day:02d}"
                if current_date < today:
                    row.append(InlineKeyboardButton(" ", callback_data="noop"))
                elif current_date == today:
                    row.append(InlineKeyboardButton(f"📍{day:02d}", callback_data=f"reschedule_cal_day:{date_str}"))
                else:
                    row.append(InlineKeyboardButton(f"{day:02d}", callback_data=f"reschedule_cal_day:{date_str}"))
        keyboard.append(row)

    keyboard.append([
        InlineKeyboardButton("🔙 رجوع", callback_data="nav:back"),
        InlineKeyboardButton("❌ إلغاء", callback_data="nav:cancel"),
    ])

    title = "📅 **تاريخ الموعد**" if is_booking(context) else "📅 **تاريخ الموعد الجديد**"
    text = f"{title}\n\n{MONTH_NAMES_AR.get(month, str(month))} {year}\n\nاختر التاريخ من التقويم:"
    await message.reply_text(
        text,
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode="Markdown"
    )


async def handle_reschedule_calendar_nav(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """معالج التنقل في تقويم تأجيل الموعد"""
    query = update.callback_query
    await query.answer()

    parts = query.data.split(":")
    direction = parts[1]
    year = int(parts[2])
    month = int(parts[3])

    await query.delete_message()
    await _show_reschedule_calendar(query.message, context, year, month)

    return APP_RESCHEDULE_RETURN_DATE


async def handle_reschedule_calendar_day(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """معالج اختيار تاريخ العودة - يعرض اختيار الوقت بعد التاريخ"""
    query = update.callback_query
    await query.answer()

    date_str = query.data.split(":", 1)[1]
    try:
        return_date = datetime.strptime(date_str, "%Y-%m-%d").date()
        context.user_data["report_tmp"]["app_reschedule_return_date"] = return_date
        context.user_data["report_tmp"]["followup_date"] = return_date
        context.user_data["report_tmp"]["_pending_followup_date"] = return_date

        keyboard = []
        common_morning = [
            ("🌅 8:00 صباحاً", "08"),
            ("🌅 9:00 صباحاً", "09"),
            ("🌅 10:00 صباحاً", "10"),
            ("🌅 11:00 صباحاً", "11"),
        ]
        keyboard.append([InlineKeyboardButton(label,
            callback_data=f"followup_time_hour:{val}") for label, val in common_morning])

        keyboard.append([InlineKeyboardButton("☀️ 12:00 ظهراً", callback_data="followup_time_hour:12")])

        common_afternoon = [
            ("🌆 1:00 مساءً", "13"),
            ("🌆 2:00 مساءً", "14"),
            ("🌆 3:00 مساءً", "15"),
            ("🌆 4:00 مساءً", "16"),
        ]
        keyboard.append([InlineKeyboardButton(label,
            callback_data=f"followup_time_hour:{val}") for label, val in common_afternoon])

        keyboard.append([InlineKeyboardButton("🕐 أوقات أخرى", callback_data="followup_time_hour:more")])
        keyboard.append([
            InlineKeyboardButton("🔙 رجوع", callback_data="nav:back"),
            InlineKeyboardButton("❌ إلغاء", callback_data="nav:cancel")
        ])

        await query.edit_message_text(
            f"✅ **تم اختيار التاريخ**\n\n"
            f"📅 **التاريخ:**\n"
            f"{date_str}\n\n"
            f"🕐 **الوقت** (اختياري)\n\n"
            f"اختر الساعة:",
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode="Markdown"
        )

        context.user_data['_conversation_state'] = APP_RESCHEDULE_RETURN_DATE
        return APP_RESCHEDULE_RETURN_DATE

    except ValueError:
        await query.answer("صيغة غير صالحة", show_alert=True)
        return APP_RESCHEDULE_RETURN_DATE


async def handle_app_reschedule_return_reason(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """معالج سبب العودة"""
    text = update.message.text.strip()
    valid, msg = validate_text_input(text, min_length=3)

    if not valid:
        await update.message.reply_text(
            f"⚠️ **خطأ: {msg}**\n\n"
            f"يرجى إدخال سبب العودة:",
            reply_markup=_nav_buttons(show_back=True),
            parse_mode="Markdown"
        )
        return APP_RESCHEDULE_RETURN_REASON

    context.user_data["report_tmp"]["app_reschedule_return_reason"] = text
    context.user_data["report_tmp"]["followup_reason"] = text

    await update.message.reply_text("✅ تم الحفظ")
    await show_translator_selection(update.message, context, "appointment_reschedule")

    context.user_data['_conversation_state'] = APP_RESCHEDULE_TRANSLATOR
    return APP_RESCHEDULE_TRANSLATOR


__all__ = [
    'start_appointment_reschedule_flow',
    'handle_app_reschedule_reason',
    '_show_reschedule_calendar',
    'handle_reschedule_calendar_nav',
    'handle_reschedule_calendar_day',
    'handle_app_reschedule_return_reason',
    'handle_reschedule_cause',
    'handle_reschedule_cause_change',
    'finish_booking_after_time',
    'reason_prompt',
    'is_booking',
    'RESCHEDULE_ACTION',
    'BOOKING_ACTION',
    'RESCHEDULE_CAUSES',
]


async def handle_view_reschedule_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """عرض سبب تأجيل الموعد عند الضغط على الزر في مجموعة البث."""
    import logging as _logging
    _logger = _logging.getLogger(__name__)
    try:
        query = update.callback_query
        if not query or not query.data:
            return

        # 🔒 حارس هوية: `view_reschedule:<id>` نصّ ظاهر في بطاقة المجموعة،
        # فأي شخص يستطيع إرساله للبوت بأي رقم تقرير ويقرأ سبب تأجيل موعد
        # مريض لا يخصّه. الزر للطاقم المعتمد وحده.
        _uid = update.effective_user.id if update.effective_user else 0
        try:
            from bot.shared_auth import is_admin, is_user_approved
            _ok = bool(_uid) and (is_admin(_uid) or is_user_approved(_uid))
        except Exception:
            _logger.warning("[view_reschedule] تعذّر التحقّق — رُفِض احتياطاً",
                            exc_info=True)
            _ok = False
        if not _ok:
            _logger.warning(f"[view_reschedule] blocked user={_uid} data={query.data!r}")
            await query.answer("🚫 هذه الميزة مخصصة للطاقم المعتمد.", show_alert=True)
            return

        await query.answer()
        parts = query.data.split(':', 1)
        if len(parts) < 2:
            await query.message.reply_text("⚠️ لم يتم تحديد التقرير.")
            return
        try:
            report_id = int(parts[1])
        except Exception:
            await query.message.reply_text("⚠️ معرف تقرير غير صالح.")
            return

        from db.session import SessionLocal as _SL
        from db.models import Report as _Report

        with _SL() as s:
            report = s.query(_Report).filter_by(id=report_id).first()
            if not report:
                await query.message.reply_text("⚠️ لم يتم العثور على التقرير.")
                return
            reason = (
                getattr(report, 'app_reschedule_reason', None)
                or getattr(report, 'followup_reason', None)
            )
            if not reason or not str(reason).strip():
                await query.message.reply_text("ℹ️ لا يوجد سبب تأجيل مسجل لهذا التقرير.")
                return
            text = f"📅 **سبب تأجيل الموعد للتقرير #{report_id}:**\n\n{reason}"
            return_date = getattr(report, 'app_reschedule_return_date', None) or getattr(report, 'followup_date', None)
            if return_date:
                date_str = return_date.strftime('%Y-%m-%d') if hasattr(return_date, 'strftime') else str(return_date)
                text += f"\n\n📅 **موعد العودة:** {date_str}"
            return_reason = getattr(report, 'app_reschedule_return_reason', None)
            if return_reason and str(return_reason).strip():
                text += f"\n\n✍️ **سبب العودة:** {return_reason}"
            await query.message.reply_text(text, parse_mode="Markdown")
    except Exception as e:
        _logger.exception(f"خطأ في handle_view_reschedule_callback: {e}")
        try:
            await update.callback_query.message.reply_text("⚠️ حدث خطأ أثناء جلب بيانات التأجيل.")
        except Exception:
            logger.debug("تم تجاهل استثناء في handle_view_reschedule_callback", exc_info=True)
