# modules/residency/report_flow.py
# 🪪 «تقرير الإقامات» — زر في «🛠️ إدارة النظام» (للأدمن وحده).
#
# المسار:  sys_menu:res_report  →  الفترة  →  الصيغة (PDF / Excel)  →  ملف
#
# Callback data (بادئة "rnrep:" — لا تطابق "^rn:" الخاص بتدفق الإقامة):
#   rnrep:home                         شاشة الفترة
#   rnrep:p:<period>                   فترة جاهزة
#   rnrep:custom                       فترة مخصّصة ⇒ تقويم "من" ثم "إلى"
#   rnrep:cal_prev|cal_next:<y>:<m>    تنقّل التقويم
#   rnrep:cal_pick:<y>:<m>:<d>         اختيار يوم
#   rnrep:cal_noop                     خانة فارغة
#   rnrep:f:<fmt>:<start>:<end>        توليد الملف
#
# ⚠️ is_admin يُفحَص في كل نداء — callback_data نصّ يمكن إرساله مباشرة.

import asyncio
import calendar
import logging
from datetime import date, datetime, timedelta

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, ContextTypes

from bot.shared_auth import is_admin
from shared.calendar_picker import build_calendar

logger = logging.getLogger(__name__)

PFX = "rnrep"
_STATE_KEY = "_rnrep_start"
_IST = timedelta(hours=5, minutes=30)
_DIVIDER = "━━━━━━━━━━━━━━━━━━━━"

# الإقامات تنظر للأمام (من تنتهي إقامته قريباً) وللخلف (من سافر/مُدِّد)
_PERIOD_LABELS = {
    "month":     "📆 هذا الشهر",
    "next":      "⏭️ الشهر القادم",
    "next3":     "🗓️ الأشهر الثلاثة القادمة",
    "lastmonth": "⏪ الشهر الماضي",
    "year":      "📅 هذه السنة",
}


def _today_local() -> date:
    return (datetime.utcnow() + _IST).date()


def _month_end(y: int, m: int) -> date:
    return date(y, m, calendar.monthrange(y, m)[1])


def _add_months(d: date, n: int) -> tuple[int, int]:
    k = d.year * 12 + (d.month - 1) + n
    return k // 12, k % 12 + 1


def period_range(period: str, today: date | None = None) -> tuple[date, date] | None:
    """(البداية، النهاية) شاملتين — أشهر كاملة."""
    t = today or _today_local()
    if period == "month":
        return t.replace(day=1), _month_end(t.year, t.month)
    if period == "next":
        y, m = _add_months(t, 1)
        return date(y, m, 1), _month_end(y, m)
    if period == "next3":
        y, m = _add_months(t, 2)
        return t.replace(day=1), _month_end(y, m)
    if period == "lastmonth":
        y, m = _add_months(t, -1)
        return date(y, m, 1), _month_end(y, m)
    if period == "year":
        return date(t.year, 1, 1), date(t.year, 12, 31)
    return None


def build_period_menu() -> tuple[str, InlineKeyboardMarkup]:
    text = (f"{_DIVIDER}\n🪪  **تقرير الإقامات**\n\n"
            "يشمل: النشطة · المعلّقة · قيد الانتظار · التمديدات الموثَّقة،\n"
            "وشهور انتهاء الإقامات (الأشهر الـ12 القادمة دائماً)،\n"
            "والفترة تحدد: التمديدات الموثَّقة والملغاة (سافروا) مقارنةً بالمغادرين.\n\n"
            "اختر الفترة:")
    rows = [[InlineKeyboardButton(lbl, callback_data=f"{PFX}:p:{p}")]
            for p, lbl in _PERIOD_LABELS.items()]
    rows.append([InlineKeyboardButton("🔎 فترة مخصّصة (من — إلى)", callback_data=f"{PFX}:custom")])
    rows.append([InlineKeyboardButton("⬅️ رجوع", callback_data="sys_menu:back")])
    return text, InlineKeyboardMarkup(rows)


def build_format_menu(start: date, end: date) -> tuple[str, InlineKeyboardMarkup]:
    from services.residency_report import period_label
    text = (f"{_DIVIDER}\n🪪 تقرير الإقامات\n"
            f"🗓️ الفترة: *{period_label(start, end)}*\n\nاختر صيغة الملف:")
    tail = f"{start.isoformat()}:{end.isoformat()}"
    return text, InlineKeyboardMarkup([
        [InlineKeyboardButton("📄 PDF (للقراءة والطباعة)", callback_data=f"{PFX}:f:pdf:{tail}")],
        [InlineKeyboardButton("📊 Excel (للفرز والحساب)",  callback_data=f"{PFX}:f:xlsx:{tail}")],
        [InlineKeyboardButton("⬅️ رجوع", callback_data=f"{PFX}:home")],
    ])


def _calendar_screen(context, y: int, m: int) -> tuple[str, InlineKeyboardMarkup]:
    _, kb = build_calendar(y, m, callback_prefix=PFX, back_callback=f"{PFX}:home")
    start = context.user_data.get(_STATE_KEY)
    if start:
        text = f"{_DIVIDER}\n🪪 تقرير الإقامات\n\n✅ من: *{start}*\n📆 اختر تاريخ **النهاية**:"
    else:
        text = f"{_DIVIDER}\n🪪 تقرير الإقامات\n\n📆 اختر تاريخ **البداية**:"
    return text, kb


async def show_residency_report_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """نقطة الدخول من sys_menu:res_report."""
    query = update.callback_query
    uid = query.from_user.id if query.from_user else 0
    if not is_admin(uid):
        await query.answer("🚫 للأدمن فقط.", show_alert=True)
        return
    context.user_data.pop(_STATE_KEY, None)
    text, kb = build_period_menu()
    await query.edit_message_text(text, reply_markup=kb, parse_mode="Markdown")


async def _dispatch(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    data = query.data or ""
    uid = query.from_user.id if query.from_user else 0
    if not is_admin(uid):
        logger.warning(f"[rn.report] 🚫 blocked non-admin user={uid}  data={data!r}")
        await query.answer("🚫 للأدمن فقط.", show_alert=True)
        return

    parts = data.split(":")
    action = parts[1] if len(parts) > 1 else ""
    try:
        await query.answer()
        if action == "cal_noop":
            return

        async def show(text, kb):
            await query.edit_message_text(text, reply_markup=kb, parse_mode="Markdown")

        if action == "home":
            context.user_data.pop(_STATE_KEY, None)
            await show(*build_period_menu())
            return

        if action == "p" and len(parts) == 3:
            rng = period_range(parts[2])
            if rng:
                await show(*build_format_menu(*rng))
            return

        if action == "custom":
            context.user_data.pop(_STATE_KEY, None)
            t = _today_local()
            await show(*_calendar_screen(context, t.year, t.month))
            return

        if action in ("cal_prev", "cal_next") and len(parts) == 4:
            await show(*_calendar_screen(context, int(parts[2]), int(parts[3])))
            return

        if action == "cal_pick" and len(parts) == 5:
            picked = date(int(parts[2]), int(parts[3]), int(parts[4]))
            start = context.user_data.get(_STATE_KEY)
            if not start:
                context.user_data[_STATE_KEY] = picked.isoformat()
                await show(*_calendar_screen(context, picked.year, picked.month))
                return
            s0 = date.fromisoformat(start)
            context.user_data.pop(_STATE_KEY, None)
            await show(*build_format_menu(min(s0, picked), max(s0, picked)))
            return

        if action == "f" and len(parts) == 5 and parts[2] in ("pdf", "xlsx"):
            await _send_report(update, context, parts[2],
                               date.fromisoformat(parts[3]), date.fromisoformat(parts[4]))
            return

        logger.warning(f"[rn.report] unknown action  data={data!r}  user={uid}")
    except Exception as exc:
        if "message is not modified" in str(exc).lower():
            return
        logger.exception(f"[rn.report] UNHANDLED  data={data!r}  user={uid}")


async def _send_report(update, context, fmt: str, start: date, end: date) -> None:
    from services import residency_report as rr

    chat_id = update.effective_chat.id
    wait = await context.bot.send_message(chat_id, "⏳ جاري تجهيز تقرير الإقامات...")

    def _build():
        rep = rr.collect(start, end)
        return rep, (rr.build_pdf(rep) if fmt == "pdf" else rr.build_excel(rep))

    try:
        rep, buf = await asyncio.to_thread(_build)
    except Exception:
        logger.exception(f"[rn.report] build failed  fmt={fmt} {start}..{end}")
        await wait.edit_text("⚠️ تعذّر إنشاء التقرير، حاول مرة أخرى.")
        return

    c = rep.status_counts
    caption = (
        f"🪪 تقرير الإقامات\n🗓️ {rr.period_label(start, end)}\n"
        f"🟢 نشطة: {c['ACTIVE'].total} · 🔴 معلّقة: {c['EXPIRY_PENDING'].total}"
        f" · 🔵 قيد الانتظار: {c['SUBMITTED'].total} · 🟣 تمديدات: {c['ISSUED'].total}\n"
        f"⏳ تنتهي خلال 12 شهراً: {len(rep.expiring)} · ✈️ ملغاة: {len(rep.frozen_in_period)}"
        f" / مغادرون: {rep.departures_in_period}"
        f"{' ✅' if rep.frozen_matches_departures else ' ⚠️'}"
    )
    await context.bot.send_document(chat_id=chat_id, document=buf,
                                    filename=rr.build_filename(start, end, fmt), caption=caption)
    try:
        await wait.delete()
    except Exception:
        logger.debug("[rn.report] could not delete wait message", exc_info=True)
    logger.info(f"[rn.report] sent  fmt={fmt} {start}..{end}")


def register_handlers(app) -> None:
    app.add_handler(CallbackQueryHandler(_dispatch, pattern=rf"^{PFX}:"), group=20)
    logger.info("[rn.report] handlers registered  pattern='^rnrep:'  group=20")
