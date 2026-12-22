"""معالجات المحادثة الخاصة بالـ Mini App:

• /card — زر يفتح نموذج التقرير (للمختبِرين).
• جمع مرفقات «✅ يوجد تقرير طبي» بعد إرسال النموذج، ثم «✅ تم» ⇒ حفظ ونشر.

المجموعة -8 (قبل بقية المعالجات) لكن لا تلتقط شيئاً إلا بوجود مسودة
Mini App تنتظر مرفقات — فلا أثر لها على أي مسار آخر.
"""
from __future__ import annotations

import logging
import time

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update, WebAppInfo
from telegram.ext import (
    ApplicationHandlerStop, CallbackQueryHandler, CommandHandler, ContextTypes,
    MessageHandler, filters,
)

from miniapp.submit import DRAFT_KEY, DRAFT_TTL, save

logger = logging.getLogger(__name__)

GROUP = -8
MENU_BUTTON = "📝 تقرير جديد (بطاقة)"
_DONE = "mapp:done"
_CANCEL = "mapp:cancel"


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


def _kb(count: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"✅ تم — نشر التقرير ({count} ملف)" if count else "✅ تم — نشر بلا ملفات",
                              callback_data=_DONE)],
        [InlineKeyboardButton("❌ إلغاء التقرير", callback_data=_CANCEL)],
    ])


async def ask_for_attachments(bot, tg_id: int) -> None:
    await bot.send_message(
        tg_id,
        "📎 *التقرير الطبي*\n\nأرسل الآن صور التقرير الطبي أو ملف PDF (واحد أو أكثر)، "
        "ثم اضغط «✅ تم» لنشر التقرير.",
        reply_markup=_kb(0), parse_mode="Markdown",
    )


def _draft(context) -> dict | None:
    d = context.user_data.get(DRAFT_KEY)
    if d and time.time() - d.get("ts", 0) > DRAFT_TTL:
        context.user_data.pop(DRAFT_KEY, None)
        return None
    return d


async def on_media(update: Update, context: ContextTypes.DEFAULT_TYPE):
    d = _draft(context)
    if not d:
        return
    msg = update.message
    if msg.photo:
        info = {"type": "photo", "file_id": msg.photo[-1].file_id}
    elif msg.document:
        info = {"type": "document", "file_id": msg.document.file_id,
                "file_name": msg.document.file_name or "document"}
    elif msg.video:
        info = {"type": "video", "file_id": msg.video.file_id}
    else:
        return
    files = d["tmp"].setdefault("_medical_attachments", [])
    files.append(info)
    d["ts"] = time.time()
    await msg.reply_text(f"✅ تم استلام الملف ({len(files)}). أرسل المزيد أو اضغط «✅ تم».",
                         reply_markup=_kb(len(files)))
    raise ApplicationHandlerStop


async def on_done(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    d = context.user_data.pop(DRAFT_KEY, None)
    if not d:
        await q.edit_message_text("⚠️ انتهت صلاحية هذا التقرير. افتح النموذج من جديد.")
        raise ApplicationHandlerStop
    tmp = d["tmp"]
    tmp["_medical_report_step_done"] = True
    if not tmp.get("_medical_attachments"):
        tmp.pop("_medical_attachments", None)
        tmp["no_paper_report_reason"] = tmp.get("no_paper_report_reason") or "لم تُرفع ملفات"
    await q.edit_message_text("⏳ جاري حفظ التقرير ونشره…")
    await save(context.bot, update.effective_user.id, tmp)
    raise ApplicationHandlerStop


async def on_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    context.user_data.pop(DRAFT_KEY, None)
    await q.edit_message_text("❌ أُلغي التقرير ولم يُنشر.")
    raise ApplicationHandlerStop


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


def register(app) -> None:
    media = filters.ChatType.PRIVATE & (filters.PHOTO | filters.Document.ALL | filters.VIDEO)
    app.add_handler(MessageHandler(media, on_media), group=GROUP)
    app.add_handler(CallbackQueryHandler(on_done, pattern=f"^{_DONE}$"), group=GROUP)
    app.add_handler(CallbackQueryHandler(on_cancel, pattern=f"^{_CANCEL}$"), group=GROUP)
    app.add_handler(CommandHandler("card", on_card, filters=filters.ChatType.PRIVATE), group=GROUP)
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.Text([MENU_BUTTON]), on_card),
                    group=GROUP)
    logger.info("[miniapp] handlers registered (group %s)", GROUP)
