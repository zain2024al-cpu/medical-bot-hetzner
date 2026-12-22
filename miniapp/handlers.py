"""معالجات المحادثة الخاصة بالـ Mini App:

• زر «تقرير جديد» بجانب خانة الكتابة — يفتح البطاقة مباشرة (للمختبِرين).
• /card وزر لوحة المفاتيح — رد فيه زر يفتحها.
• زر التقرير في قائمة «تعديل التقارير» يفتحه في البطاقة نفسها.
"""
from __future__ import annotations

import logging

from telegram import (
    InlineKeyboardButton, InlineKeyboardMarkup, MenuButtonWebApp, Update, WebAppInfo,
)
from telegram.ext import (
    ApplicationHandlerStop, CommandHandler, ContextTypes, MessageHandler, filters,
)

logger = logging.getLogger(__name__)

GROUP = -8
MENU_BUTTON = "📝 تقرير جديد (بطاقة)"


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


async def set_menu_button(bot, tg_id: int) -> bool:
    """زر ثابت بجانب خانة الكتابة يفتح البطاقة بضغطة واحدة.

    زر لوحة المفاتيح لا يصلح لذلك: تيليجرام يفتح الصفحة منه بلا initData، فلا
    تُعرف هوية المترجم. زر القائمة يرسلها موقَّعة كالزر الداخلي."""
    try:
        await bot.set_chat_menu_button(chat_id=tg_id, menu_button=MenuButtonWebApp(
            text="تقرير جديد", web_app=WebAppInfo(url=miniapp_url() + "/")))
        return True
    except Exception as e:                       # لم يفتح البوت بعد، أو انقطاع
        logger.info("[miniapp] menu button not set for %s: %s", tg_id, e)
        return False


async def set_menu_buttons(bot) -> None:
    """عند الإقلاع، لكل مختبِر مذكور بالاسم (لا عند «*»)."""
    import os
    for raw in (os.getenv("MINIAPP_TESTERS") or "").split(","):
        if raw.strip().isdecimal():
            await set_menu_button(bot, int(raw))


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
    await set_menu_button(context.bot, uid)
    raise ApplicationHandlerStop


def register(app) -> None:
    app.add_handler(CommandHandler("card", on_card, filters=filters.ChatType.PRIVATE), group=GROUP)
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.Text([MENU_BUTTON]), on_card),
                    group=GROUP)
    logger.info("[miniapp] handlers registered (group %s)", GROUP)
