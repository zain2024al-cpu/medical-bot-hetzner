"""🗓️ دوام المترجمين — جانب الأدمن.

• إشعار فوري لكل أدمن عند طلب إجازة جديد + أزرار ✅ اعتماد / ❌ رفض.
• لوحة يومية (من قائمة «📊 التقييم»): حالة كل مترجم ليوم، مع التنقل بين الأيام.
• الطلبات المعلّقة، والإجازات الجارية/القادمة مع إمكانية إلغاء المعتمدة.
• ❌ تسجيل الغياب/إلغاؤه. غياب الإدارة لا يلغيه المترجم، وكل حالة يرسلها المترجم من بطاقة الدوام (أو يعدّلها أو يلغيها) تصل للأدمن إشعاراً.
"""
from __future__ import annotations

import logging
import re
from datetime import timedelta

from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as KB, Update
from telegram.ext import CallbackQueryHandler, ContextTypes

from bot.handlers.admin.decorators import require_admin
from services import translator_attendance as ta

logger = logging.getLogger(__name__)

_PFX = "attadm"


def _md(s: str) -> str:
    return re.sub(r"([_*`\[])", r"\\\1", s or "")


def _req_text(r: dict, head: str = "🌴 *طلب إجازة جديد*") -> str:
    return (f"{head} #{r['id']}\n\n"
            f"👤 المترجم: {_md(r['name'] or str(r['tg_user_id']))}\n"
            f"📅 من: {ta.day_label(r['start'])}\n"
            f"📅 إلى: {ta.day_label(r['end'])}\n"
            f"🔢 المدة: {r['days']} يوم\n"
            f"📝 السبب: {_md(r['reason'])}"
            + (f"\n📎 المرفقات: {_att_names(r)} (أعلاه)" if r.get("attachments") else ""))


def _att_names(r: dict) -> str:
    """«جدول الاختبارات، ورقة الإذن ×2» — أو العدد فقط لمرفقات المحادثة التي بلا نوع."""
    names = [ta.LEAVE_ATTACHMENT_KINDS.get(a.get("k")) for a in r["attachments"]]
    if not all(names):
        return str(len(names))
    return "، ".join(n + (f" ×{names.count(n)}" if names.count(n) > 1 else "") for n in dict.fromkeys(names))


async def send_attachments(bot, chat_id: int, r: dict) -> None:
    """يرسل مرفقات الطلب (صور/ملفات) — قبل نص الطلب حتى تبقى أزرار القرار آخر رسالة."""
    for i, a in enumerate(r.get("attachments") or [], 1):
        cap = f"📎 {ta.LEAVE_ATTACHMENT_KINDS.get(a.get('k')) or f'مرفق {i}'} — طلب إجازة #{r['id']} ({r['name'] or ''})"
        try:
            if a.get("t") == "photo":
                await bot.send_photo(chat_id, a["id"], caption=cap)
            else:
                await bot.send_document(chat_id, a["id"], caption=cap)
        except Exception as exc:
            logger.warning(f"[attendance] attachment send to {chat_id} failed: {exc}")


def _decision_kb(req_id: int) -> KB:
    return KB([[B("✅ اعتماد", callback_data=f"{_PFX}:ok:{req_id}"),
                B("❌ رفض", callback_data=f"{_PFX}:no:{req_id}")]])


async def notify_admins_new_request(bot, req_id: int) -> int:
    """يرسل الطلب لكل الأدمن. يعيد عدد من وصلهم."""
    from config.settings import ADMIN_IDS
    r = ta.get_request(req_id)
    if not r:
        return 0
    sent = 0
    for admin_id in ADMIN_IDS or []:
        try:
            await send_attachments(bot, admin_id, r)
            await bot.send_message(admin_id, _req_text(r), reply_markup=_decision_kb(req_id),
                                   parse_mode="Markdown")
            sent += 1
        except Exception as exc:
            logger.warning(f"[attendance] notify admin {admin_id} failed: {exc}")
    return sent


_STATUS_NAME = {"present": "🟢 حضور", "emergency": "🚑 طوارئ", "absent": "❌ غياب"}


async def notify_admins_day_status(bot, name: str, day, before: str | None, after: str | None) -> None:
    """حالة أرسلها المترجم من بطاقة الدوام، أو عدّلها، أو ألغاها ⇒ إشعار للعلم بلا أزرار."""
    from config.settings import ADMIN_IDS
    names = {**_STATUS_NAME, "present": f"🟢 تغطية يوم {ta.day_name(day)}"} if ta.is_off_day(day) else _STATUS_NAME
    if after is None:
        text = f"↩️ *ألغى حالته* ({names[before]})"
    else:
        text = f"*{names[after]}*" + (f"  (كانت: {names[before]})" if before in names else "")
    text += f"\n\n👤 {_md(name)}\n📅 {ta.day_label(day)}"
    for admin_id in ADMIN_IDS or []:
        try:
            await bot.send_message(admin_id, text, parse_mode="Markdown")
        except Exception as exc:
            logger.warning(f"[attendance] notify admin {admin_id} failed: {exc}")


# ── اللوحة اليومية ─────────────────────────────────────────────────────────────

def _board(offset: int) -> tuple[str, KB]:
    day = ta.today_ist() - timedelta(days=offset)
    board = ta.daily_board(day)
    groups: dict[str, list] = {}
    for b in board:
        groups.setdefault(b["kind"], []).append(b)
    lines = [f"🗓️ *دوام المترجمين* — {ta.day_label(day)}\n"]
    counts = "  •  ".join(f"{ta.KIND_ICON[k]} {len(groups.get(k, []))}"
                          for k in ("work", "present", "emergency", "leave", "none", "absent")
                          if groups.get(k))
    if counts:
        lines.append(counts + "\n")
    titles = {"work": "✅ عمل (أنزلوا تقارير)", "present": "🟢 حاضرون بلا تقرير", "emergency": "🚑 طوارئ فقط", "leave": "🌴 إجازة معتمدة",
              "none": "⏳ لم يُسجَّل شيء بعد", "absent": "❌ غياب", "off": "💤 عطلة أسبوعية"}
    if ta.is_off_day(day):
        titles.update(work="✅ تغطية (أنزلوا تقارير)", present="🟢 تغطية بلا تقرير")
    for k in ("work", "present", "emergency", "leave", "none", "absent", "off"):
        items = groups.get(k)
        if not items:
            continue
        lines.append(f"*{titles[k]}* ({len(items)})")
        for b in items:
            extra = (f" — {b['reports']} تقرير" if k == "work"
                     else " (سجّله بنفسه)" if k == "absent" and b["by_self"] else "")
            lines.append(f"  • {_md(b['name'])}{extra}")
        lines.append("")
    if not board:
        lines.append("لا يوجد مترجمون معتمدون.")
    n_pend = len(ta.pending_requests())
    nav = [B("◀️ اليوم السابق", callback_data=f"{_PFX}:board:{offset + 1}")]
    if offset > 0:
        nav.append(B("اليوم التالي ▶️", callback_data=f"{_PFX}:board:{offset - 1}"))
    rows = [nav,
            [B("❌ تسجيل غياب / إلغاؤه", callback_data=f"{_PFX}:abs:{offset}")],
            [B(f"🌴 طلبات الإجازة المعلّقة ({n_pend})", callback_data=f"{_PFX}:pend")],
            [B("📆 الإجازات الجارية والقادمة", callback_data=f"{_PFX}:active")],
            [B("🔄 تحديث", callback_data=f"{_PFX}:board:{offset}"), B("❌ إغلاق", callback_data=f"{_PFX}:close")]]
    text = "\n".join(lines)
    if len(text) > 3900:
        text = text[:3900] + "\n…"
    return text, KB(rows)


def _absence_screen(offset: int) -> tuple[str, KB]:
    """قائمة المترجمين ليوم معيّن: زر لكل واحد يسجّل غيابه أو يلغيه.
    من لديه تقارير (عمل) أو إجازة معتمدة لا يظهر — لا معنى لغيابه."""
    day = ta.today_ist() - timedelta(days=offset)
    board = [b for b in ta.daily_board(day) if b["kind"] not in ("work", "leave")]
    lines = [f"❌ *تسجيل الغياب* — {ta.day_label(day)}\n",
             "اضغط على اسم المترجم لتسجيل غيابه، واضغط مرة أخرى لإلغائه.",
             "🚑 = سجّل طوارئ، 🟢 = سجّل حضوراً (تسجيل الغياب يلغيهما).",
             "⚠️ اليوم الماضي بلا تقرير ولا طوارئ يُحسب غياباً تلقائياً حتى لو أُلغي التسجيل.",
             "يُبلَّغ المترجم تلقائياً.\n"]
    rows = []
    for b in board:
        marked = b["kind"] == "absent" and ta.recorded_kind(b["tg_user_id"], day) == "absent"
        if marked:
            label = f"❌ {b['name']}  ↩️ إلغاء الغياب"
        elif b["kind"] == "absent":            # يوم ماضٍ بلا شيء ⇒ غياب تلقائي
            label = f"⏳ {b['name']} (غياب تلقائي) — تأكيد"
        else:
            label = f"{ta.KIND_ICON.get(b['kind'], '▫️')} {b['name']}"
        rows.append([B(label[:60], callback_data=f"{_PFX}:abt:{offset}:{b['tg_user_id']}")])
    if not board:
        lines.append("لا يوجد مترجمون بلا تقارير أو إجازة في هذا اليوم.")
    nav = []
    if offset < ta.ADMIN_ABSENCE_MAX_DAYS:
        nav.append(B("◀️ اليوم السابق", callback_data=f"{_PFX}:abs:{offset + 1}"))
    if offset > 0:
        nav.append(B("اليوم التالي ▶️", callback_data=f"{_PFX}:abs:{offset - 1}"))
    if nav:
        rows.append(nav)
    rows.append([B("🔙 رجوع للوحة", callback_data=f"{_PFX}:board:{offset}")])
    return "\n".join(lines), KB(rows)


def _active_approved() -> list[dict]:
    from db.models import TranslatorLeaveRequest
    from db.session import SessionLocal
    today = ta.today_ist()
    with SessionLocal() as s:
        rows = (s.query(TranslatorLeaveRequest)
                .filter(TranslatorLeaveRequest.status == "approved", TranslatorLeaveRequest.end_day >= today)
                .order_by(TranslatorLeaveRequest.start_day).limit(20).all())
        return [ta._req_dict(r) for r in rows]


async def _edit(q, text: str, kb: KB | None) -> None:
    try:
        await q.edit_message_text(text, reply_markup=kb, parse_mode="Markdown")
    except Exception:
        logger.debug("attadm: edit failed", exc_info=True)


@require_admin
async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    parts = (q.data or "").split(":")
    action = parts[1] if len(parts) > 1 else ""
    arg = parts[2] if len(parts) > 2 else ""
    admin = update.effective_user
    admin_name = admin.full_name or str(admin.id)

    if action in ("ok", "no", "okp", "nop"):
        approve = action in ("ok", "okp")
        r = ta.decide_request(int(arg), approve, admin.id, admin_name)
        if r is None:
            cur = ta.get_request(int(arg))
            await q.answer(f"ℹ️ تم البتّ فيه سابقاً: {ta.STATUS_LABEL.get(cur['status'], '') if cur else ''}"
                           f"{' — ' + cur['decided_by_name'] if cur and cur.get('decided_by_name') else ''}",
                           show_alert=True)
            if action in ("okp", "nop"):
                await _pending(q)
            return
        await q.answer("✅ تم الاعتماد" if approve else "❌ تم الرفض")
        verdict = "✅ *اعتُمدت*" if approve else "❌ *رُفضت*"
        if action in ("okp", "nop"):
            await _pending(q)
        else:
            await _edit(q, _req_text(r, head="🌴 طلب إجازة") + f"\n\n{verdict} بواسطة {_md(admin_name)}", None)
        try:
            await context.bot.send_message(
                r["tg_user_id"],
                f"🌴 *طلب الإجازة #{r['id']}* {verdict}\n\n"
                f"📅 {ta.day_label(r['start'])} ← {ta.day_label(r['end'])} ({r['days']} يوم)"
                + ("\n\n✅ هذه الأيام تُحسب إجازة لا غياباً." if approve else
                   "\n\nللاستفسار تواصل مع الإدارة."),
                parse_mode="Markdown")
        except Exception as exc:
            logger.warning(f"[attendance] notify translator {r['tg_user_id']} failed: {exc}")
        return

    try:
        await q.answer()
    except Exception:
        logger.debug("attadm: answer failed", exc_info=True)

    if action == "board":
        text, kb = _board(int(arg or 0))
        await _edit(q, text, kb)
    elif action == "pend":
        await _pending(q)
    elif action == "abs":
        text, kb = _absence_screen(int(arg or 0))
        await _edit(q, text, kb)
    elif action == "abt":
        offset, uid = int(arg or 0), int(parts[3])
        day = ta.today_ist() - timedelta(days=offset)
        entry = next((b for b in ta.daily_board(day) if b["tg_user_id"] == uid), None)
        name = entry["name"] if entry else str(uid)
        if entry and entry["kind"] == "absent" and ta.recorded_kind(uid, day) == "absent":
            ta.admin_clear_absent(uid, day)
            msg = f"↩️ أُلغي تسجيل غيابك ليوم {ta.day_label(day)} من الإدارة."
        else:
            res = ta.admin_set_absent(uid, name, day)
            if res != "ok":
                await q.message.reply_text({
                    "has_reports": f"⚠️ {name} لديه تقارير في هذا اليوم ⇒ يُحسب عملاً.",
                    "has_leave": f"⚠️ {name} في إجازة معتمدة هذا اليوم.",
                    "not_allowed": "⚠️ لا يمكن التسجيل لهذا اليوم."}.get(res, "⚠️ تعذّر التسجيل."))
                msg = None
            else:
                msg = f"❌ سُجِّل عليك *غياب* ليوم {ta.day_label(day)} من الإدارة.\nللاستفسار تواصل مع الإدارة."
        if msg:
            try:
                await context.bot.send_message(uid, msg, parse_mode="Markdown")
            except Exception:
                logger.debug("attadm: notify absence failed", exc_info=True)
        text, kb = _absence_screen(offset)
        await _edit(q, text, kb)
    elif action == "active":
        reqs = _active_approved()
        lines = ["📆 *الإجازات الجارية والقادمة*\n"]
        lines += [f"#{r['id']} • {_md(r['name'] or '')} — {r['start'].strftime('%d-%m')} ← "
                  f"{r['end'].strftime('%d-%m')} ({r['days']} يوم)" for r in reqs] or ["لا توجد."]
        rows = [[B(f"🗑️ إلغاء إجازة #{r['id']}", callback_data=f"{_PFX}:rv:{r['id']}")] for r in reqs]
        rows.append([B("🔙 رجوع", callback_data=f"{_PFX}:board:0")])
        await _edit(q, "\n".join(lines), KB(rows))
    elif action == "rv":
        r = ta.get_request(int(arg))
        await _edit(q, _req_text(r, head="🗑️ *إلغاء إجازة معتمدة*") +
                    "\n\nأيامها التي لم يُنزل فيها تقارير ستُحسب غياباً. متأكد؟",
                    KB([[B("✅ نعم، ألغِها", callback_data=f"{_PFX}:rvok:{arg}"),
                         B("🔙 رجوع", callback_data=f"{_PFX}:active")]]))
    elif action == "rvok":
        ok = ta.revoke_approved(int(arg), admin.id, admin_name)
        r = ta.get_request(int(arg))
        if ok and r:
            try:
                await context.bot.send_message(
                    r["tg_user_id"], f"↩️ أُلغيت إجازتك المعتمدة #{r['id']} "
                                     f"({r['start'].strftime('%d-%m')} ← {r['end'].strftime('%d-%m')}) من الإدارة.")
            except Exception:
                logger.debug("attadm: notify revoke failed", exc_info=True)
        text, kb = _board(0)
        await _edit(q, text, kb)
    elif action == "files":
        r = ta.get_request(int(arg))
        if r:
            await send_attachments(context.bot, q.message.chat_id, r)
    elif action == "close":
        await _edit(q, "✅ تم الإغلاق.", None)


async def _pending(q) -> None:
    reqs = ta.pending_requests()
    if not reqs:
        await _edit(q, "🌴 *طلبات الإجازة المعلّقة*\n\n✅ لا توجد طلبات معلّقة.",
                    KB([[B("🔙 رجوع", callback_data=f"{_PFX}:board:0")]]))
        return
    lines = ["🌴 *طلبات الإجازة المعلّقة*\n"]
    rows = []
    for r in reqs[:10]:
        lines.append(f"*#{r['id']}* {_md(r['name'] or '')}\n"
                     f"   📅 {r['start'].strftime('%d-%m')} ← {r['end'].strftime('%d-%m')} ({r['days']} يوم)\n"
                     f"   📝 {_md(r['reason'][:150])}\n")
        rows.append([B(f"✅ اعتماد #{r['id']}", callback_data=f"{_PFX}:okp:{r['id']}"),
                     B(f"❌ رفض #{r['id']}", callback_data=f"{_PFX}:nop:{r['id']}")])
        if r.get("attachments"):
            rows.append([B(f"📎 عرض مرفقات #{r['id']} ({len(r['attachments'])})",
                           callback_data=f"{_PFX}:files:{r['id']}")])
    rows.append([B("🔙 رجوع", callback_data=f"{_PFX}:board:0")])
    await _edit(q, "\n".join(lines), KB(rows))


def register(app) -> None:
    app.add_handler(CallbackQueryHandler(on_callback, pattern=rf"^{_PFX}:"), group=-4)
