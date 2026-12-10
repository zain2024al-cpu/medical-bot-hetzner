# modules/general_services/views.py
# Shared display helpers + main GS menu builder.

from datetime import datetime
from telegram import InlineKeyboardButton, InlineKeyboardMarkup
import logging

logger = logging.getLogger(__name__)

GS = "gs"

_DIVIDER = "━━━━━━━━━━━━━━━━━━━━"
_THIN    = "─────────────────────"
_NONE    = "➖ غير مضاف"

_MONTHS = [
    "", "يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو",
    "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر",
]
_WEEKDAYS = [
    "الاثنين", "الثلاثاء", "الأربعاء", "الخميس",
    "الجمعة", "السبت", "الأحد",
]


def format_arabic_date(dt: datetime | None = None) -> str:
    try:
        if dt is None:
            dt = datetime.utcnow()
        weekday = _WEEKDAYS[dt.weekday()]
        month   = _MONTHS[dt.month]
        return f"{weekday}، {dt.day} {month} {dt.year}"
    except Exception:
        return ""


def format_arabic_datetime(iso_str: str) -> str:
    if not iso_str:
        return format_arabic_date()
    try:
        dt = datetime.fromisoformat(iso_str)
        return format_arabic_date(dt)
    except Exception:
        return format_arabic_date()


def format_image_count(n: int) -> str:
    if n == 0:
        return "لا توجد صور"
    if n == 1:
        return "صورة واحدة"
    return f"{n} صور"


def parse_date_input(text: str) -> datetime | None:
    text = (text or "").strip()
    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            logger.debug("تم تجاهل استثناء في parse_date_input", exc_info=True)
    return None


# ── Main GS menu ──────────────────────────────────────────────────────────────

def build_gs_menu(user_id: int | None = None) -> tuple[str, InlineKeyboardMarkup]:
    """
    ✅ `user_id` يقرّر ظهور زر "📊 التقارير" — **للأدمن وحده** (قرار المالك
    2026-12-11). الزر مخفيّ لغيره، والحماية الفعلية ليست في الإخفاء: كل
    معالِج تقارير (`gs:reports` و`gsr:*`) يعيد فحص is_admin بنفسه.
    """
    text = (
        f"{_DIVIDER}\n"
        f"🔧  **الخدمات العامة**\n\n"
        "اختر القسم:"
    )
    rows = [
        [InlineKeyboardButton("🛬 الوصول",                callback_data=f"{GS}:arrivals")],
        [InlineKeyboardButton("🛫 المغادرة",              callback_data=f"{GS}:departures")],
        [InlineKeyboardButton("🧾 الخدمات العامة",        callback_data=f"{GS}:public_services")],
    ]
    if user_id is not None:
        from bot.shared_auth import is_admin
        if is_admin(user_id):
            rows.append([InlineKeyboardButton("📊 التقارير", callback_data=f"{GS}:reports")])
    return text, InlineKeyboardMarkup(rows)
