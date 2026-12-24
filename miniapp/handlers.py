"""معالجات المحادثة الخاصة بالـ Mini App:

• زر «تقرير جديد (بطاقة)» في لوحة المفاتيح — يفتح البطاقة مباشرة (للمختبِرين).
• /card أو كتابة «تقرير جديد» — رد فيه زر يفتحها (البوت لا يستطيع فتحها وحده).
• زر «🗓️ الدوام» في لوحة المفاتيح — يفتح بطاقة الدوام (للمختبِرين).
• زر التقرير في قائمة «تعديل التقارير» يفتحه في البطاقة نفسها.
"""
from __future__ import annotations

import logging

from telegram import (
    InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, Update, WebAppInfo,
)
from telegram.ext import (
    ApplicationHandlerStop, CommandHandler, ContextTypes, MessageHandler, filters,
)

from miniapp.auth import make_card_key

logger = logging.getLogger(__name__)

GROUP = -8
MENU_BUTTON = "📝 تقرير جديد (بطاقة)"
ATTENDANCE_BUTTON = "🗓️ الدوام"


def miniapp_url() -> str:
    import os
    # للتجربة المحلية: رابط مؤقت يتبدّل ⇒ يُقرأ من ملف يحدّثه مشغّل النفق
    path = (os.getenv("MINIAPP_URL_FILE") or "").strip()
    if path:
        try:
            with open(path, encoding="utf-8") as f:
                url = f.read().strip().rstrip("/")
            if url.startswith("https://"):
                return url
        except OSError:
            logger.debug("MINIAPP_URL_FILE unreadable", exc_info=True)
    return (os.getenv("MINIAPP_URL") or "").strip().rstrip("/")


def is_tester(tg_id: int) -> bool:
    import os
    raw = (os.getenv("MINIAPP_TESTERS") or "").strip()
    if not miniapp_url():
        return False
    if not raw or raw == "*":
        return True
    return str(tg_id) in {x.strip() for x in raw.split(",")}


def edit_button(report, tg_id: int, title: str) -> InlineKeyboardButton | None:
    """زر يفتح التقرير في البطاقة، أو None ⇒ شاشة التعديل المعتادة."""
    if not is_tester(tg_id):
        return None
    from miniapp.edit import card_values
    if not card_values(report):
        return None
    return InlineKeyboardButton("📝 " + title,
                                web_app=WebAppInfo(url=f"{miniapp_url()}/?edit={report.id}"))


def card_keyboard_button(tg_id: int) -> KeyboardButton:
    """زر لوحة المفاتيح الذي يفتح البطاقة مباشرة. هوية المترجم في مفتاح موقَّع
    داخل الرابط، لأن تيليجرام لا يرسل initData من هذا النوع من الأزرار."""
    return _keyed_button(MENU_BUTTON, "/", tg_id)


def attendance_keyboard_button(tg_id: int) -> KeyboardButton:
    return _keyed_button(ATTENDANCE_BUTTON, "/attendance", tg_id)


def _keyed_button(text: str, path: str, tg_id: int) -> KeyboardButton:
    from config.settings import BOT_TOKEN
    key = make_card_key(tg_id, BOT_TOKEN)
    return KeyboardButton(text, web_app=WebAppInfo(url=f"{miniapp_url()}{path}?k={key}"))


async def on_card(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not is_tester(uid):
        return
    await update.message.reply_text(
        "📝 *تقرير جديد — البطاقة*\n\nاضغط الزر لفتح النموذج:",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton(
            "📝 فتح نموذج التقرير", web_app=WebAppInfo(url=miniapp_url() + "/"))]]),
        parse_mode="Markdown",
    )
    raise ApplicationHandlerStop


async def on_attendance(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """زر «الدوام» النصّي القديم لا يستطيع فتح البطاقة بنفسه ⇒ نرسل لوحة الأزرار
    الجديدة (يفتحها زرها مباشرة من الآن)، وزراً يفتحها لهذه المرة."""
    uid = update.effective_user.id
    if not is_tester(uid):
        return
    from bot.keyboards import dynamic_user_kb
    await update.message.reply_text("✅ تم تحديث الأزرار. زر «الدوام» يفتح البطاقة مباشرة من الآن.",
                                    reply_markup=dynamic_user_kb(uid))
    await update.message.reply_text(
        "🗓️ *الدوام*\n\nاضغط الزر لفتح البطاقة:",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton(
            "🗓️ فتح بطاقة الدوام", web_app=WebAppInfo(url=miniapp_url() + "/attendance"))]]),
        parse_mode="Markdown",
    )
    raise ApplicationHandlerStop


def register(app) -> None:
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.Text([ATTENDANCE_BUTTON, "الدوام"]),
                                   on_attendance), group=GROUP)
    app.add_handler(CommandHandler("card", on_card, filters=filters.ChatType.PRIVATE), group=GROUP)
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.Text([MENU_BUTTON, "تقرير جديد"]), on_card),
                    group=GROUP)
    logger.info("[miniapp] handlers registered (group %s)", GROUP)
