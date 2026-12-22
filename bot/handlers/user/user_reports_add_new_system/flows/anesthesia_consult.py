# =============================
# flows/anesthesia_consult.py
# مسار استشارة التخدير - ANESTHESIA CONSULTATION FLOW
# =============================
#
# التسلسل (بطلب المستخدم 2026-12-23):
#   1. قرار الطبيب   2. ملاحظات   3. الفحوصات (اختيارية، زر «لا يوجد»)
#   4. هل يوجد تاريخ عودة؟  نعم ⇒ التقويم + الوقت + سبب العودة   |   لا ⇒ يُتخطّى كله
#   5. بوابة التقرير الطبي ثم المترجم ثم التأكيد (الذيل المشترك لكل المسارات)
#
# تاريخ/وقت العودة: معالجات التقويم المشتركة في new_consult (current_flow="anesthesia_consult").
# التخزين: decision ⇒ مقطع في doctor_decision، notes ⇒ notes، tests ⇒ medications.

import logging
from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.ext import ContextTypes

from ..states import (
    ANESTHESIA_DECISION, ANESTHESIA_NOTES, ANESTHESIA_TESTS, ANESTHESIA_FOLLOWUP_ASK,
    ANESTHESIA_FOLLOWUP_DATE, ANESTHESIA_FOLLOWUP_REASON, ANESTHESIA_TRANSLATOR,
)
from ..utils import _nav_buttons
from .shared import show_translator_selection
from .new_consult import _render_followup_calendar

logger = logging.getLogger(__name__)

MEDICAL_ACTION = "استشارة التخدير"
FLOW_KEY = "anesthesia_consult"
NONE_TEXT = "لا يوجد"

DECISION_TEXT = "📝 **قرار الطبيب**\n\nيرجى إدخال قرار الطبيب:"
NOTES_TEXT = "📝 **ملاحظات**\n\nيرجى إدخال الملاحظات:\n(أو اكتب 'لا يوجد')"
TESTS_TEXT = "🧪 **هل يوجد فحوصات؟**\n\nاكتب الفحوصات المطلوبة، أو اضغط الزر أدناه إذا لا يوجد:"
FOLLOWUP_ASK_TEXT = "📅 **هل يوجد تاريخ عودة؟**"
REASON_TEXT = "✍️ **سبب العودة**\n\nيرجى إدخال سبب العودة:"

_NAV_ROW = [
    InlineKeyboardButton("🔙 رجوع", callback_data="nav:back"),
    InlineKeyboardButton("❌ إلغاء", callback_data="nav:cancel"),
]


def tests_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("⏭️ لا يوجد فحوصات", callback_data="anesthesia:no_tests")],
        _NAV_ROW,
    ])


def followup_ask_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ نعم", callback_data="anesthesia:followup_yes"),
         InlineKeyboardButton("❌ لا", callback_data="anesthesia:followup_no")],
        _NAV_ROW,
    ])


def _tmp(context) -> dict:
    return context.user_data.setdefault("report_tmp", {})


def _go(context, state):
    context.user_data["_conversation_state"] = state
    return state


async def _ask_again(update, text, state, context):
    await update.message.reply_text(
        f"⚠️ النص فارغ\n\n{text}", reply_markup=_nav_buttons(show_back=True), parse_mode="Markdown")
    return _go(context, state)


async def start_anesthesia_consult_flow(message, context):
    tmp = _tmp(context)
    tmp["medical_action"] = MEDICAL_ACTION
    tmp["current_flow"] = FLOW_KEY
    await message.reply_text(
        DECISION_TEXT, reply_markup=_nav_buttons(show_back=True), parse_mode="Markdown")
    return _go(context, ANESTHESIA_DECISION)


async def handle_anesthesia_decision(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    if not text:
        return await _ask_again(update, DECISION_TEXT, ANESTHESIA_DECISION, context)
    _tmp(context)["decision"] = text
    await update.message.reply_text(
        f"✅ تم الحفظ\n\n{NOTES_TEXT}", reply_markup=_nav_buttons(show_back=True), parse_mode="Markdown")
    return _go(context, ANESTHESIA_NOTES)


async def handle_anesthesia_notes(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    if not text:
        return await _ask_again(update, NOTES_TEXT, ANESTHESIA_NOTES, context)
    _tmp(context)["notes"] = text
    await update.message.reply_text(
        f"✅ تم الحفظ\n\n{TESTS_TEXT}", reply_markup=tests_keyboard(), parse_mode="Markdown")
    return _go(context, ANESTHESIA_TESTS)


async def handle_anesthesia_tests(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    _tmp(context)["tests"] = NONE_TEXT if text in ("", "لا", NONE_TEXT) else text
    await update.message.reply_text(
        f"✅ تم الحفظ\n\n{FOLLOWUP_ASK_TEXT}", reply_markup=followup_ask_keyboard(), parse_mode="Markdown")
    return _go(context, ANESTHESIA_FOLLOWUP_ASK)


async def handle_anesthesia_no_tests(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    _tmp(context)["tests"] = NONE_TEXT
    await query.edit_message_text(
        FOLLOWUP_ASK_TEXT, reply_markup=followup_ask_keyboard(), parse_mode="Markdown")
    return _go(context, ANESTHESIA_FOLLOWUP_ASK)


async def _to_gate(message, context):
    result = await show_translator_selection(message, context, FLOW_KEY)
    return result if result == "MEDICAL_REPORT_ASK" else ANESTHESIA_TRANSLATOR


async def handle_anesthesia_followup_choice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """نعم ⇒ التقويم، لا ⇒ بلا تاريخ ولا سبب ثم بوابة التقرير الطبي."""
    query = update.callback_query
    await query.answer()
    tmp = _tmp(context)
    if query.data.endswith("followup_yes"):
        if tmp.get("followup_reason") == NONE_TEXT:
            tmp.pop("followup_reason")
        await _render_followup_calendar(query, context)
        return _go(context, ANESTHESIA_FOLLOWUP_DATE)

    # قد يكون اختار «نعم» وتاريخاً ثم رجع وغيّر رأيه
    for key in ("_pending_followup_date", "_pending_followup_hour"):
        tmp.pop(key, None)
    tmp.update(followup_date=None, followup_time=None, followup_reason=NONE_TEXT)
    await query.edit_message_text("📅 لا يوجد تاريخ عودة")
    return await _to_gate(query.message, context)


async def handle_anesthesia_followup_reason(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    if not text:
        return await _ask_again(update, REASON_TEXT, ANESTHESIA_FOLLOWUP_REASON, context)
    _tmp(context)["followup_reason"] = text
    _go(context, ANESTHESIA_FOLLOWUP_REASON)
    await update.message.reply_text("✅ تم الحفظ")
    return await _to_gate(update.message, context)
