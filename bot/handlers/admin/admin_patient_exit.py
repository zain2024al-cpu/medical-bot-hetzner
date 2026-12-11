# ================================================
# bot/handlers/admin/admin_patient_exit.py
# 🚪 تسجيل خروج مريض (سفر / وفاة) — إدارة المرضى ← 🚪 سفر / وفاة
# ================================================
#
# معالج خطوات بأزرار (pex:) يبدأ من قائمة "تحديد مريض" في parch:pick:
#   النوع (✈️ سافر / 🕊️ توفي) ← التاريخ ← المرافقون المغادرون معه ←
#   ملاحظة اختيارية ← شاشة تأكيد ← التنفيذ.
# التنفيذ نفسه في services/patient_exit_service.apply_exit (الأنظمة الثلاثة).
# السفر وحده يُنشر في قروب المغادرين — الوفاة لا تُنشر (قرار المستخدم).
#
# النص (التاريخ المكتوب والملاحظة) عبر MessageHandler في group 23 خاص بهذه
# الشاشة: لا يفعل شيئاً إلا إن كانت جلسة pex تنتظر نصّاً، ويوقف بقية
# المجموعات اللاحقة بعد استهلاك الرسالة (حتى لا يردّ الـfallback العام).

import logging
from datetime import datetime, timedelta

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode
from telegram.ext import (
    ApplicationHandlerStop, CallbackQueryHandler, ContextTypes, MessageHandler, filters,
)

from bot.handlers.admin.decorators import require_admin
from bot.shared_auth import is_admin

logger = logging.getLogger(__name__)

PEX = "pex"
_KEY = "_pex"


def _esc(text) -> str:
    try:
        from bot.handlers.user.user_reports_add_new_system.utils import escape_md_v1
        return escape_md_v1(text)
    except Exception:
        return str(text or "")


def _kb(rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(rows)


def _cancel_row(page: int = 0):
    return [InlineKeyboardButton("❌ إلغاء", callback_data="parch:menu")]


def _fmt_date(iso: str) -> str:
    try:
        return datetime.strptime(iso, "%Y-%m-%d").strftime("%d/%m/%Y")
    except Exception:
        return iso or "—"


# ── الشاشات ───────────────────────────────────────────────────────────────────

def _screen_type(s: dict):
    text = (f"🚪 **تسجيل خروج مريض**\n\n👤 **{_esc(s['name'])}**\n\n"
            "ما نوع الخروج؟")
    return text, _kb([
        [InlineKeyboardButton("✈️ سافر", callback_data=f"{PEX}:type:traveled"),
         InlineKeyboardButton("🕊️ توفي", callback_data=f"{PEX}:type:deceased")],
        [InlineKeyboardButton("🔙 رجوع", callback_data=f"parch:pick:{s.get('page', 0)}")],
    ])


def _screen_date(s: dict):
    word = "السفر" if s["exit_type"] == "traveled" else "الوفاة"
    text = (f"📅 **تاريخ {word}**\n\n👤 {_esc(s['name'])}\n\n"
            "اختر، أو اكتب التاريخ بصيغة 25/12/2026:")
    return text, _kb([
        [InlineKeyboardButton("✅ اليوم", callback_data=f"{PEX}:date:0"),
         InlineKeyboardButton("أمس", callback_data=f"{PEX}:date:1")],
        [InlineKeyboardButton("🔙 رجوع", callback_data=f"{PEX}:back:type"), _cancel_row()[0]],
    ])


def _screen_companions(s: dict):
    comps, sel = s["companions"], set(s["sel"])
    q = ("هل سافر المرافقون معه؟" if s["exit_type"] == "traveled"
         else "هل غادر المرافقون؟")
    text = (f"👥 **المرافقون**\n\n👤 {_esc(s['name'])}\n\n{q}\n"
            "✅ = غادر معه (يُخفى ويُجمَّد ملف إقامته)\n"
            "⬜ = باقٍ (يبقى نشطاً)")
    rows = [[InlineKeyboardButton(f"{'✅' if i in sel else '⬜'} {c}",
                                  callback_data=f"{PEX}:c:{i}")]
            for i, c in enumerate(comps)]
    rows.append([InlineKeyboardButton("✅ الكل", callback_data=f"{PEX}:call"),
                 InlineKeyboardButton("⬜ لا أحد", callback_data=f"{PEX}:cnone")])
    rows.append([InlineKeyboardButton("➡️ متابعة", callback_data=f"{PEX}:cdone")])
    rows.append([InlineKeyboardButton("🔙 رجوع", callback_data=f"{PEX}:back:date"), _cancel_row()[0]])
    return text, _kb(rows)


def _screen_note(s: dict):
    text = (f"📝 **ملاحظة (اختيارية)**\n\n👤 {_esc(s['name'])}\n\n"
            "اكتب ملاحظة (مثلاً: رقم الرحلة، سبب السفر…) أو اضغط تخطي:")
    back = "comps" if s["companions"] else "date"
    return text, _kb([
        [InlineKeyboardButton("⏭️ تخطي", callback_data=f"{PEX}:skipnote")],
        [InlineKeyboardButton("🔙 رجوع", callback_data=f"{PEX}:back:{back}"), _cancel_row()[0]],
    ])


def _chosen_companions(s: dict) -> list[str]:
    return [c for i, c in enumerate(s["companions"]) if i in set(s["sel"])]


def _screen_confirm(s: dict):
    from services.patient_exit_service import EXIT_ICON, EXIT_LABEL
    t = s["exit_type"]
    chosen = _chosen_companions(s)
    lines = [
        "🔎 **مراجعة قبل التنفيذ**", "",
        f"👤 **المريض:** {_esc(s['name'])}",
        f"{EXIT_ICON[t]} **الحالة:** {EXIT_LABEL[t]}",
        f"📅 **التاريخ:** {_fmt_date(s['exit_date'])}",
    ]
    if s["companions"]:
        lines.append("👥 **المرافقون المغادرون:** "
                     + (_esc("، ".join(chosen)) if chosen else "لا أحد"))
    if s.get("note"):
        lines.append(f"📝 **ملاحظة:** {_esc(s['note'])}")
    lines += ["", "**عند التأكيد:**",
              "• يختفي من قوائم المترجمين",
              "• يُجمَّد ملف الإقامة (ومرافقيه المغادرين)",
              "• يظهر في بوت الخدمات ⏳ بانتظار توثيق المغادرة"]
    if t == "traveled":
        lines.append("• يُنشر في قروب المغادرين")
    return "\n".join(lines), _kb([
        [InlineKeyboardButton("✅ تأكيد", callback_data=f"{PEX}:go")],
        [InlineKeyboardButton("🔙 رجوع", callback_data=f"{PEX}:back:note"), _cancel_row()[0]],
    ])


async def _show(target, s: dict, screen, context):
    text, kb = screen(s)
    s["awaiting_text"] = screen in (_screen_date, _screen_note)
    s["ts"] = datetime.utcnow().timestamp()
    context.user_data[_KEY] = s
    if hasattr(target, "edit_message_text"):
        await target.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN)
    else:
        await target.reply_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN)


def _after_date(s: dict):
    return _screen_companions if s["companions"] else _screen_note


# ── النشر ─────────────────────────────────────────────────────────────────────

async def _publish_travel(bot, result: dict, by_id, by_name) -> None:
    """✈️ السفر فقط يُنشر في قروب المغادرين (الوفاة لا تُنشر)."""
    try:
        from modules.general_services.report_publisher import GSPublishData, publish
        comps = result["companions"]
        body = [
            f"👤 *المريض:*  {_esc(result['name'])}",
            f"👥 *المرافقون:*  {_esc('، '.join(comps)) if comps else '—'}",
            f"📅 *تاريخ السفر:*  {_fmt_date(result['exit_date'])}",
        ]
        if result.get("note"):
            body.append(f"📝 *ملاحظة:*  {_esc(result['note'])}")
        body.append("⏳ _بانتظار توثيق المغادرة من مختص الخدمات_")
        await publish(bot=bot, data=GSPublishData(
            workflow_type="departures",
            workflow_label="مغادرة مريض",
            workflow_icon="✈️",
            body_lines=body,
            private_copies=False,
            created_by_id=by_id,
            created_by_name=by_name or "",
            record_date=datetime.utcnow().isoformat(),
        ))
    except Exception as exc:
        logger.error(f"[pex] فشل نشر السفر: {exc}", exc_info=True)


# ── المعالجات ─────────────────────────────────────────────────────────────────

@require_admin
async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    parts = (query.data or "").split(":")
    action = parts[1] if len(parts) > 1 else ""

    if action == "start":
        await query.answer()
        try:
            pid = int(parts[2])
            page = int(parts[3]) if len(parts) > 3 else 0
        except Exception:
            return
        from db.session import SessionLocal
        from db.models import Patient
        with SessionLocal() as s_:
            p = s_.query(Patient).filter_by(id=pid).first()
            name = (p.full_name or "").strip() if p else ""
            archived = bool(p and p.archived_at)
        if not name:
            await query.answer("⚠️ لم يتم العثور على المريض", show_alert=True)
            return
        if archived:
            await query.answer("ℹ️ هذا المريض مسجَّل خروجه مسبقاً", show_alert=True)
            return
        from services.patient_exit_service import get_patient_companions
        comps = get_patient_companions(pid)
        s = {"id": pid, "name": name, "page": page, "companions": comps,
             "sel": list(range(len(comps))), "exit_type": None,
             "exit_date": None, "note": ""}
        await _show(query, s, _screen_type, context)
        return

    if action == "undoask":
        await query.answer()
        try:
            pid, page = int(parts[2]), int(parts[3])
        except Exception:
            return
        from db.session import SessionLocal
        from db.models import Patient
        with SessionLocal() as s_:
            p = s_.query(Patient).filter_by(id=pid).first()
            name = p.full_name if p else "؟"
        await query.edit_message_text(
            f"↩️ **إرجاع المريض**\n\n👤 {_esc(name)}\n\n"
            "سيعود نشطاً في قوائم المترجمين، ويُلغى تجميد ملف إقامته "
            "(ومرافقيه الذين غادروا معه). هل أنت متأكد؟",
            reply_markup=_kb([
                [InlineKeyboardButton("✅ نعم، عاد", callback_data=f"parch:undo:{pid}:{page}")],
                [InlineKeyboardButton("🔙 رجوع", callback_data=f"parch:list:{page}")],
            ]),
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    s = context.user_data.get(_KEY)
    if not s:
        await query.answer("⚠️ انتهت الجلسة — ابدأ من جديد", show_alert=True)
        return
    await query.answer()

    if action == "type" and len(parts) > 2 and parts[2] in ("traveled", "deceased"):
        s["exit_type"] = parts[2]
        await _show(query, s, _screen_date, context)
    elif action == "date":
        days = 1 if parts[2:3] == ["1"] else 0
        s["exit_date"] = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
        await _show(query, s, _after_date(s), context)
    elif action == "c":
        i = int(parts[2])
        sel = set(s["sel"])
        sel.symmetric_difference_update({i})
        s["sel"] = sorted(sel)
        await _show(query, s, _screen_companions, context)
    elif action == "call":
        s["sel"] = list(range(len(s["companions"])))
        await _show(query, s, _screen_companions, context)
    elif action == "cnone":
        s["sel"] = []
        await _show(query, s, _screen_companions, context)
    elif action == "cdone":
        await _show(query, s, _screen_note, context)
    elif action == "skipnote":
        s["note"] = ""
        await _show(query, s, _screen_confirm, context)
    elif action == "back":
        target = parts[2] if len(parts) > 2 else "type"
        # الرجوع لشاشة سابقة يُفرغ ما بعدها حتى يعرف معالج النص ماذا ينتظر
        if target in ("type", "date"):
            s["exit_date"] = None
        if target == "type":
            s["exit_type"] = None
        screen = {"type": _screen_type, "date": _screen_date,
                  "comps": _screen_companions, "note": _screen_note}.get(target, _screen_type)
        await _show(query, s, screen, context)
    elif action == "go":
        await _execute(query, s, update, context)


async def _execute(query, s: dict, update, context):
    from services.patient_exit_service import apply_exit, EXIT_ICON, EXIT_LABEL
    user = update.effective_user
    by_id = user.id if user else None
    by_name = user.full_name if user else ""
    result = apply_exit(s["id"], s["exit_type"], s["exit_date"],
                        _chosen_companions(s), s.get("note", ""), by_id, by_name)
    context.user_data.pop(_KEY, None)
    if not result:
        await query.edit_message_text(
            "❌ تعذّر تسجيل الخروج — لم يتغيّر شيء. حاول مجدداً.",
            reply_markup=_kb([[InlineKeyboardButton("🔙 رجوع", callback_data="parch:menu")]]),
        )
        return
    published = ""
    if result["exit_type"] == "traveled":
        await _publish_travel(context.bot, result, by_id, by_name)
        published = "\n📢 نُشر في قروب المغادرين."
    t = result["exit_type"]
    await query.edit_message_text(
        f"✅ **تم التسجيل**\n\n{EXIT_ICON[t]} {_esc(result['name'])} — {EXIT_LABEL[t]}\n"
        f"📅 {_fmt_date(result['exit_date'])}\n"
        f"🪪 جُمِّد في الإقامة: {result['residency_frozen']}\n"
        f"⏳ ظهر في بوت الخدمات بانتظار توثيق المغادرة.{published}",
        reply_markup=_kb([
            [InlineKeyboardButton("🚪 تسجيل مريض آخر", callback_data=f"parch:pick:{s.get('page', 0)}")],
            [InlineKeyboardButton("🔙 رجوع", callback_data="parch:menu")],
        ]),
        parse_mode=ParseMode.MARKDOWN,
    )


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    s = context.user_data.get(_KEY)
    if not s or not s.get("awaiting_text") or not update.message:
        return
    # جلسة متروكة منذ أكثر من 20 دقيقة لا تبتلع نصّ تدفق آخر
    if datetime.utcnow().timestamp() - s.get("ts", 0) > 20 * 60:
        context.user_data.pop(_KEY, None)
        return
    user = update.effective_user
    if not user or not is_admin(user.id):
        return
    text = (update.message.text or "").strip()

    if s.get("exit_type") and not s.get("exit_date"):
        from modules.general_services.views import parse_date_input
        d = parse_date_input(text)
        if not d:
            await update.message.reply_text("⚠️ صيغة غير صحيحة — اكتب مثل 25/12/2026")
            raise ApplicationHandlerStop
        s["exit_date"] = d.strftime("%Y-%m-%d")
        await _show(update.message, s, _after_date(s), context)
        raise ApplicationHandlerStop

    if s.get("exit_date"):
        s["note"] = text[:500]
        await _show(update.message, s, _screen_confirm, context)
        raise ApplicationHandlerStop


async def drop_on_other_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """أي زر خارج هذه الشاشة ينهي جلسة pex — حتى لا يبتلع معالج النص كتابةً
    موجَّهة لتدفق آخر فتحه الأدمن بعد أن ترك المعالج في منتصفه."""
    data = (update.callback_query.data or "") if update.callback_query else ""
    if _KEY in context.user_data and not data.startswith((f"{PEX}:", "parch:")):
        context.user_data.pop(_KEY, None)


def register(app) -> None:
    # group -3: مراقب فقط (لا يستهلك شيئاً — المجموعات الأخرى تعمل بعده كالمعتاد)
    app.add_handler(CallbackQueryHandler(drop_on_other_callback), group=-3)
    app.add_handler(CallbackQueryHandler(handle_callback, pattern=rf"^{PEX}:"), group=0)
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text), group=23)
