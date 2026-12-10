# modules/general_services/reports/flow.py
# 📊 تقارير الخدمات العامة — الواصلون والمغادرون (للأدمن وحده).
#
# المسار:  gs:reports  →  النوع  →  الفترة  →  الصيغة (PDF / Excel)  →  ملف
#
# Callback data (prefix "gsr:", group 15 مع بقية معالِجات الخدمات العامة):
#   gsr:k:<kind>                     اختيار النوع  (arrivals / departures / both)
#   gsr:p:<kind>:<period>            فترة جاهزة   (today / week / month / lastmonth)
#   gsr:custom:<kind>                فترة مخصّصة ⇒ تقويم "من" ثم "إلى"
#   gsr:cal_prev|cal_next:<y>:<m>    تنقّل التقويم (shared/calendar_picker)
#   gsr:cal_pick:<y>:<m>:<d>         اختيار يوم
#   gsr:cal_noop                     خانة فارغة
#   gsr:f:<fmt>:<kind>:<start>:<end> توليد الملف (pdf / xlsx) — بلا حالة جلسة
#
# ⚠️ الصلاحية تُفحَص في **كل** نداء (is_admin) لا عند إظهار الزر فقط:
# callback_data نصّ يمكن لأي مستخدم إرساله مباشرة.

import asyncio
import logging
from datetime import date, datetime, timedelta

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, ContextTypes

from bot.shared_auth import is_admin
from shared.calendar_picker import build_calendar

logger = logging.getLogger(__name__)

GS = "gs"
GSR = "gsr"
_STATE_KEY = "_gsr_custom"      # {"kind": str, "start": "YYYY-MM-DD" | None}
_ORIGIN_KEY = "_gsr_origin"     # "gs" (الخدمات العامة) | "sys" (إدارة النظام)
_BACK = {"gs": f"{GS}:main", "sys": "sys_menu:back"}
_IST = timedelta(hours=5, minutes=30)

_KIND_LABELS = {
    "arrivals":   "🛬 الواصلون",
    "departures": "🛫 المغادرون",
    "both":       "📊 الكل (واصلون + مغادرون في تقرير واحد)",
}
_PERIOD_LABELS = {
    "today":     "📅 اليوم",
    "week":      "🗓️ هذا الأسبوع",
    "month":     "📆 هذا الشهر",
    "lastmonth": "⏪ الشهر الماضي",
}
_DIVIDER = "━━━━━━━━━━━━━━━━━━━━"


def _today_local() -> date:
    """اليوم بتوقيت الهند — الخادم يعمل بتوقيت آخر."""
    return (datetime.utcnow() + _IST).date()


def period_range(period: str, today: date | None = None) -> tuple[date, date] | None:
    """(البداية، النهاية) شاملتين. الأسبوع يبدأ الاثنين."""
    t = today or _today_local()
    if period == "today":
        return t, t
    if period == "week":
        return t - timedelta(days=t.weekday()), t
    if period == "month":
        return t.replace(day=1), t
    if period == "lastmonth":
        last_day = t.replace(day=1) - timedelta(days=1)
        return last_day.replace(day=1), last_day
    return None


# ───────────────────────────── الشاشات ─────────────────────────────

def build_kind_menu(origin: str = "gs") -> tuple[str, InlineKeyboardMarkup]:
    text = f"{_DIVIDER}\n📊  **تقارير الخدمات العامة**\n\nاختر نوع التقرير:"
    rows = [[InlineKeyboardButton(lbl, callback_data=f"{GSR}:k:{k}")]
            for k, lbl in _KIND_LABELS.items()]
    rows.append([InlineKeyboardButton("⬅️ رجوع", callback_data=_BACK.get(origin, _BACK["gs"]))])
    return text, InlineKeyboardMarkup(rows)


def build_period_menu(kind: str) -> tuple[str, InlineKeyboardMarkup]:
    text = (f"{_DIVIDER}\n{_KIND_LABELS[kind]}\n\n"
            "اختر فترة التقرير:")
    rows = [[InlineKeyboardButton(lbl, callback_data=f"{GSR}:p:{kind}:{p}")]
            for p, lbl in _PERIOD_LABELS.items()]
    rows.append([InlineKeyboardButton("🔎 فترة مخصّصة (من — إلى)",
                                      callback_data=f"{GSR}:custom:{kind}")])
    rows.append([InlineKeyboardButton("⬅️ رجوع", callback_data=f"{GSR}:home")])
    return text, InlineKeyboardMarkup(rows)


def build_format_menu(kind: str, start: date, end: date) -> tuple[str, InlineKeyboardMarkup]:
    from services.gs_movement_report import period_label
    text = (f"{_DIVIDER}\n{_KIND_LABELS[kind]}\n"
            f"🗓️ الفترة: *{period_label(start, end)}*\n\n"
            "اختر صيغة الملف:")
    tail = f"{kind}:{start.isoformat()}:{end.isoformat()}"
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("📄 PDF (للقراءة والطباعة)", callback_data=f"{GSR}:f:pdf:{tail}")],
        [InlineKeyboardButton("📊 Excel (للفرز والحساب)",  callback_data=f"{GSR}:f:xlsx:{tail}")],
        [InlineKeyboardButton("⬅️ رجوع", callback_data=f"{GSR}:k:{kind}")],
    ])
    return text, kb


def _calendar_screen(context, y: int, m: int) -> tuple[str, InlineKeyboardMarkup]:
    st = context.user_data.get(_STATE_KEY) or {}
    kind = st.get("kind", "both")
    _, kb = build_calendar(y, m, callback_prefix=GSR, back_callback=f"{GSR}:k:{kind}")
    if st.get("start"):
        text = (f"{_DIVIDER}\n{_KIND_LABELS.get(kind, '')}\n\n"
                f"✅ من: *{st['start']}*\n"
                "📆 اختر تاريخ **النهاية**:")
    else:
        text = (f"{_DIVIDER}\n{_KIND_LABELS.get(kind, '')}\n\n"
                "📆 اختر تاريخ **البداية**:")
    return text, kb


# ───────────────────────────── المعالِج ─────────────────────────────

async def show_reports_menu(update: Update, context: ContextTypes.DEFAULT_TYPE,
                            origin: str = "gs") -> None:
    """نقطة الدخول: gs:reports (الخدمات العامة) أو sys_menu:gs_reports (إدارة النظام).
    `origin` يحدّد أين يعود زر "رجوع" في شاشة النوع."""
    query = update.callback_query
    uid = query.from_user.id if query.from_user else 0
    if not is_admin(uid):
        await query.answer("🚫 التقارير للأدمن فقط.", show_alert=True)
        return
    context.user_data.pop(_STATE_KEY, None)
    context.user_data[_ORIGIN_KEY] = origin
    text, kb = build_kind_menu(origin)
    await query.edit_message_text(text, reply_markup=kb, parse_mode="Markdown")


async def _dispatch(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    data = query.data or ""
    uid = query.from_user.id if query.from_user else 0
    if not is_admin(uid):
        logger.warning(f"[gs.reports] 🚫 blocked non-admin user={uid}  data={data!r}")
        await query.answer("🚫 التقارير للأدمن فقط.", show_alert=True)
        return

    parts = data.split(":")
    action = parts[1] if len(parts) > 1 else ""

    try:
        if action == "cal_noop":
            await query.answer()
            return

        await query.answer()

        if action == "home":
            context.user_data.pop(_STATE_KEY, None)
            text, kb = build_kind_menu(context.user_data.get(_ORIGIN_KEY, "gs"))
            await query.edit_message_text(text, reply_markup=kb, parse_mode="Markdown")
            return

        if action == "k" and len(parts) == 3 and parts[2] in _KIND_LABELS:
            context.user_data.pop(_STATE_KEY, None)
            text, kb = build_period_menu(parts[2])
            await query.edit_message_text(text, reply_markup=kb, parse_mode="Markdown")
            return

        if action == "p" and len(parts) == 4 and parts[2] in _KIND_LABELS:
            rng = period_range(parts[3])
            if rng is None:
                return
            text, kb = build_format_menu(parts[2], *rng)
            await query.edit_message_text(text, reply_markup=kb, parse_mode="Markdown")
            return

        if action == "custom" and len(parts) == 3 and parts[2] in _KIND_LABELS:
            context.user_data[_STATE_KEY] = {"kind": parts[2], "start": None}
            t = _today_local()
            text, kb = _calendar_screen(context, t.year, t.month)
            await query.edit_message_text(text, reply_markup=kb, parse_mode="Markdown")
            return

        if action in ("cal_prev", "cal_next") and len(parts) == 4:
            text, kb = _calendar_screen(context, int(parts[2]), int(parts[3]))
            await query.edit_message_text(text, reply_markup=kb, parse_mode="Markdown")
            return

        if action == "cal_pick" and len(parts) == 5:
            picked = date(int(parts[2]), int(parts[3]), int(parts[4]))
            st = context.user_data.get(_STATE_KEY)
            if not st:
                text, kb = build_kind_menu(context.user_data.get(_ORIGIN_KEY, "gs"))
                await query.edit_message_text(text, reply_markup=kb, parse_mode="Markdown")
                return
            if not st.get("start"):
                st["start"] = picked.isoformat()
                context.user_data[_STATE_KEY] = st
                text, kb = _calendar_screen(context, picked.year, picked.month)
                await query.edit_message_text(text, reply_markup=kb, parse_mode="Markdown")
                return
            start = date.fromisoformat(st["start"])
            start, end = min(start, picked), max(start, picked)   # يقبل الترتيب المعكوس
            context.user_data.pop(_STATE_KEY, None)
            text, kb = build_format_menu(st["kind"], start, end)
            await query.edit_message_text(text, reply_markup=kb, parse_mode="Markdown")
            return

        if action == "f" and len(parts) == 6:
            await _send_report(update, context, fmt=parts[2], kind=parts[3],
                               start=date.fromisoformat(parts[4]),
                               end=date.fromisoformat(parts[5]))
            return

        logger.warning(f"[gs.reports] unknown action  data={data!r}  user={uid}")
    except Exception as exc:
        # "message is not modified" = نقرة مزدوجة؛ الشاشة صحيحة أصلاً
        if "message is not modified" in str(exc).lower():
            return
        logger.exception(f"[gs.reports] UNHANDLED  data={data!r}  user={uid}")


async def _send_report(update, context, *, fmt: str, kind: str, start: date, end: date) -> None:
    from services import gs_movement_report as rep

    if fmt not in ("pdf", "xlsx") or kind not in _KIND_LABELS:
        return
    chat_id = update.effective_chat.id
    title = rep.report_title(kind)
    wait = await context.bot.send_message(chat_id, "⏳ جاري تجهيز التقرير...")

    def _build():
        sections = rep.collect(kind, start, end)
        builder = rep.build_pdf if fmt == "pdf" else rep.build_excel
        return sections, builder(sections, title, start, end)

    try:
        sections, buf = await asyncio.to_thread(_build)
    except Exception:
        logger.exception(f"[gs.reports] build failed  kind={kind} fmt={fmt} {start}..{end}")
        await wait.edit_text("⚠️ تعذّر إنشاء التقرير، حاول مرة أخرى.")
        return

    summary = "  ·  ".join(
        f"{s.title}: {s.total_patients} مريض + {s.total_companions} مرافق" for s in sections
    )
    await context.bot.send_document(
        chat_id=chat_id,
        document=buf,
        filename=rep.build_filename(kind, start, end, fmt),
        caption=f"📊 {title}\n🗓️ {rep.period_label(start, end)}\n{summary}",
    )
    try:
        await wait.delete()
    except Exception:
        logger.debug("[gs.reports] could not delete wait message", exc_info=True)
    logger.info(f"[gs.reports] sent  kind={kind} fmt={fmt} {start}..{end}  ({summary})")


def register_handlers(app) -> None:
    app.add_handler(CallbackQueryHandler(_dispatch, pattern=rf"^{GSR}:"), group=15)
    logger.info("[gs.reports] handlers registered  pattern='^gsr:'  group=15")
