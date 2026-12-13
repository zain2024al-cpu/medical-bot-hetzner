"""🗓️ حضوري — شاشة المترجم لحالته اليومية (طوارئ) وطلبات الإجازة.

«✅ عمل» لا يحتاج زراً: أي تقرير يُنزله المترجم يسجّل يومه عملاً تلقائياً.
«❌ غياب» يُحسب تلقائياً. فالمترجم يسجّل بنفسه فقط ما لا يظهر في التقارير:
  🚑 طوارئ فقط (لم ينزل المستشفيات لعدم وجود مرضى) — لليوم أو أمس.
  🌴 طلب إجازة مسبَّب ⇒ يصل للأدمن للاعتماد أو الرفض.
"""
from __future__ import annotations

import logging
import re
import time
from datetime import date, timedelta

from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as KB, Update
from telegram.ext import (ApplicationHandlerStop, CallbackQueryHandler, ContextTypes,
                          MessageHandler, filters)

from services import translator_attendance as ta

logger = logging.getLogger(__name__)

MENU_BUTTON = "🗓️ حضوري"
_KEY = "_att"                 # حالة التدفق في user_data
_TIMEOUT = 20 * 60
_NAMES_PER_PAGE = 10


def _st(context) -> dict:
    return context.user_data.setdefault(_KEY, {})


def _reset(context) -> None:
    context.user_data.pop(_KEY, None)


async def _show(update: Update, text: str, kb: KB | None) -> None:
    q = update.callback_query
    if q:
        try:
            await q.edit_message_text(text, reply_markup=kb, parse_mode="Markdown")
            return
        except Exception:
            logger.debug("att: edit failed, sending new", exc_info=True)
        await q.message.reply_text(text, reply_markup=kb, parse_mode="Markdown")
    else:
        await update.effective_message.reply_text(text, reply_markup=kb, parse_mode="Markdown")


def _md(s: str) -> str:
    return re.sub(r"([_*`\[])", r"\\\1", s or "")


# ── الشاشة الرئيسية ────────────────────────────────────────────────────────────

def _home(tg_id: int) -> tuple[str, KB]:
    """أزرار تفاعلية فقط: 🚑 اليوم طوارئ — ❌ غائب اليوم — 🌴 طلب إجازة.
    بعد التسجيل يتحوّل الزر نفسه إلى «↩️ إلغاء …» لتصحيح الخطأ."""
    kind = ta.recorded_kind(tg_id, ta.today_ist())
    text = "🗓️ *حضوري*\n\nاختر:"
    if kind == "emergency":
        rows = [[B("↩️ إلغاء طوارئ اليوم", callback_data="att:emx:0")]]
    elif kind == "absent":
        rows = [[B("↩️ إلغاء غياب اليوم", callback_data="att:abx:0")]]
    else:
        rows = [[B("🚑 اليوم طوارئ", callback_data="att:em:0"),
                 B("❌ غائب اليوم", callback_data="att:ab:0")]]
    rows.append([B("🌴 طلب إجازة", callback_data="att:lv")])
    return text, KB(rows)


async def _go_home(update: Update, context) -> None:
    _reset(context)
    tg_id = update.effective_user.id
    if not ta.linked_name(tg_id):
        await _link_screen(update, context)
        return
    text, kb = _home(tg_id)
    await _show(update, text, kb)


async def entry(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from bot.shared_auth import ensure_approved
    if not await ensure_approved(update, context):
        return
    await _go_home(update, context)


# ── ربط الاسم ──────────────────────────────────────────────────────────────────

async def _link_screen(update: Update, context, page: int | None = None) -> None:
    tg_id = update.effective_user.id
    st = _st(context)
    if page is None:
        names = ta.suggested_names(tg_id)
        st["names"] = names
        rows = [[B(f"✅ أنا: {n}", callback_data=f"att:ln:{i}")] for i, n in enumerate(names)]
        rows.append([B("📋 اختيار اسمي من قائمة المترجمين", callback_data="att:lnall:0")])
        rows.append([B("❌ إغلاق", callback_data="att:close")])
        text = ("👤 *حدّد اسمك*\n\nاختر اسمك كما يظهر في التقارير — بهذا الاسم تُحسب "
                "أيام عملك وطوارئك وإجازاتك في التقييم الشهري والسنوي.\n(مرة واحدة فقط)")
        if names:
            text += "\n\n💡 هذه الأسماء من تقاريرك السابقة:"
        await _show(update, text, KB(rows))
        return
    names = ta.directory_names()
    st["names"] = names
    total_pages = max(1, -(-len(names) // _NAMES_PER_PAGE))
    page = max(0, min(page, total_pages - 1))
    chunk = names[page * _NAMES_PER_PAGE:(page + 1) * _NAMES_PER_PAGE]
    rows, row = [], []
    for i, n in enumerate(chunk, start=page * _NAMES_PER_PAGE):
        row.append(B(n, callback_data=f"att:ln:{i}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    nav = []
    if page > 0:
        nav.append(B("◀️", callback_data=f"att:lnall:{page - 1}"))
    if page < total_pages - 1:
        nav.append(B("▶️", callback_data=f"att:lnall:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([B("🔙 رجوع", callback_data="att:link"), B("❌ إغلاق", callback_data="att:close")])
    await _show(update, f"👤 *اختر اسمك* (صفحة {page + 1}/{total_pages})", KB(rows))


# ── الإجازة ────────────────────────────────────────────────────────────────────

_DAY_CHOICES = [1, 2, 3, 4, 5, 7, 10, 14]


def _leave_summary(st: dict) -> str:
    start = date.fromisoformat(st["start"])
    end = start + timedelta(days=st["days"] - 1)
    return (f"🌴 *طلب إجازة*\n\n"
            f"📅 من: {ta.day_label(start)}\n"
            f"📅 إلى: {ta.day_label(end)}\n"
            f"🔢 المدة: {st['days']} يوم\n"
            f"📝 السبب: {_md(st.get('reason', ''))}\n"
            f"📎 المرفقات: {len(st.get('att') or []) or 'لا يوجد'}")


async def _ask_start(update: Update, context) -> None:
    st = _st(context)
    st.update({"step": "lv_start", "ts": time.time()})
    t = ta.today_ist()
    rows = [[B(f"اليوم ({t.strftime('%d-%m')})", callback_data="att:lvs:0"),
             B(f"غداً ({(t + timedelta(days=1)).strftime('%d-%m')})", callback_data="att:lvs:1")],
            [B(f"بعد غد ({(t + timedelta(days=2)).strftime('%d-%m')})", callback_data="att:lvs:2"),
             B("📅 تاريخ آخر", callback_data="att:lvs:x")],
            [B("🔙 رجوع", callback_data="att:home")]]
    await _show(update, "🌴 *طلب إجازة* — الخطوة 1 من 4\n\n📅 من أي يوم تبدأ الإجازة؟", KB(rows))


async def _ask_days(update: Update, context) -> None:
    st = _st(context)
    st.update({"step": "lv_days", "ts": time.time()})
    start = date.fromisoformat(st["start"])
    nums = [B(str(n), callback_data=f"att:lvd:{n}") for n in _DAY_CHOICES]
    rows = [nums[:4], nums[4:], [B("🔢 عدد آخر", callback_data="att:lvd:x")],
            [B("🔙 رجوع", callback_data="att:lv")]]
    await _show(update, f"🌴 *طلب إجازة* — الخطوة 2 من 4\n\n📅 البداية: {ta.day_label(start)}\n\n"
                        f"🔢 كم يوماً؟", KB(rows))


async def _ask_reason(update: Update, context) -> None:
    st = _st(context)
    st.update({"step": "lv_reason", "ts": time.time()})
    start = date.fromisoformat(st["start"])
    end = start + timedelta(days=st["days"] - 1)
    await _show(update,
                f"🌴 *طلب إجازة* — الخطوة 3 من 4\n\n📅 {ta.day_label(start)} ← {ta.day_label(end)} "
                f"({st['days']} يوم)\n\n📝 *اكتب سبب الإجازة* في رسالة (مثال: مرض، ظرف عائلي، سفر…):",
                KB([[B("🔙 رجوع", callback_data="att:lvback_days")]]))


def _attach_prompt(st: dict) -> tuple[str, KB]:
    n = len(st.get("att") or [])
    text = ("🌴 *طلب إجازة* — الخطوة 4 من 4\n\n"
            "📎 *أرفق صورة أو ملفاً يدعم طلبك* (اختياري)\n"
            "مثل: جدول اختبارات، تقرير طبي، تذكرة سفر…\n\n"
            f"أرسل الصورة أو الملف الآن (حتى {ta.MAX_LEAVE_ATTACHMENTS})")
    if n:
        text += f"\n\n✅ استُلم: *{n}* مرفق — أرسل المزيد أو اضغط «متابعة»."
        rows = [[B(f"✅ متابعة ({n} مرفق)", callback_data="att:lvattok")],
                [B("🗑️ حذف المرفقات", callback_data="att:lvattclr"),
                 B("🔙 رجوع", callback_data="att:lvback_reason")]]
    else:
        rows = [[B("⏭️ بدون مرفق", callback_data="att:lvattok")],
                [B("🔙 رجوع", callback_data="att:lvback_reason")]]
    return text, KB(rows)


async def _ask_attach(update: Update, context) -> None:
    st = _st(context)
    st.update({"step": "lv_attach", "ts": time.time()})
    text, kb = _attach_prompt(st)
    await _show(update, text, kb)


async def _ask_confirm(update: Update, context) -> None:
    st = _st(context)
    st.update({"step": "lv_confirm", "ts": time.time()})
    rows = [[B("📤 إرسال الطلب للأدمن", callback_data="att:lvok")],
            [B("✏️ تعديل السبب", callback_data="att:lvback_reason"),
             B("📎 المرفقات", callback_data="att:lvatt")],
            [B("❌ إلغاء", callback_data="att:home")]]
    await _show(update, _leave_summary(st) + "\n\nراجع الطلب ثم أرسله:", KB(rows))


def parse_day(text: str, today: date) -> date | None:
    """«25-12» / «25/12» / «25-12-2026» / «2026-12-25» ⇒ تاريخ (السنة الحالية افتراضاً)."""
    t = re.sub(r"[٠-٩]", lambda m: str("٠١٢٣٤٥٦٧٨٩".index(m.group())), (text or "").strip())
    m = re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", t)
    try:
        if m:
            return date(int(m[1]), int(m[2]), int(m[3]))
        m = re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})(?:[-/.](\d{2,4}))?", t)
        if m:
            y = int(m[3]) if m[3] else today.year
            y = y + 2000 if y < 100 else y
            d = date(y, int(m[2]), int(m[1]))
            if not m[3] and d < today - timedelta(days=180):      # «05-01» في ديسمبر ⇒ السنة القادمة
                d = date(y + 1, d.month, d.day)
            return d
    except ValueError:
        return None
    return None


_LEAVE_BACKDATE = 7       # إجازة مرضية بأثر رجعي حتى أسبوع (والأدمن يقرّر)
_LEAVE_AHEAD = 90


async def _submit_leave(update: Update, context) -> None:
    st = _st(context)
    tg_id = update.effective_user.id
    start = date.fromisoformat(st["start"])
    end = start + timedelta(days=st["days"] - 1)
    clash = ta.overlapping_request(tg_id, start, end)
    if clash:
        await update.callback_query.answer(
            f"⚠️ لديك طلب #{clash['id']} ({ta.STATUS_LABEL[clash['status']]}) يتداخل مع هذه الأيام.",
            show_alert=True)
        return
    name = ta.linked_name(tg_id)
    req_id = ta.create_leave_request(tg_id, name, start, st["days"], st.get("reason", ""),
                                     attachments=st.get("att"))
    _reset(context)
    from bot.handlers.admin.admin_attendance import notify_admins_new_request
    sent = await notify_admins_new_request(context.bot, req_id)
    note = "✅ وصل للإدارة" if sent else "⚠️ تعذّر إشعار الإدارة تلقائياً — أبلغهم مباشرة"
    await _show(update, f"📤 *تم إرسال طلب الإجازة #{req_id}*\n\n{note}.\n"
                        f"ستصلك رسالة فور الاعتماد أو الرفض.",
                KB([[B("🔙 رجوع", callback_data="att:home")]]))


async def _my_requests(update: Update, context) -> None:
    reqs = ta.my_requests(update.effective_user.id)
    if not reqs:
        text = "📋 *طلباتي*\n\nلا توجد طلبات إجازة بعد."
    else:
        lines = ["📋 *طلباتي* (آخر 8)\n"]
        for r in reqs:
            lines.append(f"#{r['id']} • {r['start'].strftime('%d-%m')} ← {r['end'].strftime('%d-%m')} "
                         f"({r['days']} يوم) — {ta.STATUS_LABEL[r['status']]}")
        text = "\n".join(lines)
    rows = [[B(f"↩️ سحب الطلب #{r['id']}", callback_data=f"att:cx:{r['id']}")]
            for r in reqs if r["status"] == "pending"]
    rows.append([B("🔙 رجوع", callback_data="att:home")])
    await _show(update, text, KB(rows))


# ── الموزّع ────────────────────────────────────────────────────────────────────

async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    parts = (q.data or "").split(":")
    action = parts[1] if len(parts) > 1 else ""
    arg = parts[2] if len(parts) > 2 else ""
    tg_id = update.effective_user.id
    st = _st(context)
    if action not in ("lvok", "cx", "em", "emok", "emx", "ab", "abx"):
        try:
            await q.answer()
        except Exception:
            logger.debug("att: answer failed", exc_info=True)

    if action == "close":
        _reset(context)
        try:
            await q.edit_message_text("✅ تم الإغلاق.")
        except Exception:
            logger.debug("att: close edit failed", exc_info=True)
        return
    if action == "home":
        await _go_home(update, context)
        return
    if action == "link":
        await _link_screen(update, context)
        return
    if action == "lnall":
        await _link_screen(update, context, page=int(arg or 0))
        return
    if action == "ln":
        names = st.get("names") or []
        i = int(arg) if arg.isdigit() else -1
        if not 0 <= i < len(names):
            await _link_screen(update, context)      # الجلسة ضاعت ⇒ القائمة من جديد
            return
        ta.set_linked_name(tg_id, names[i])
        await _go_home(update, context)
        return

    if not ta.linked_name(tg_id):
        await _link_screen(update, context)
        return

    if action in ("em", "emok", "emx"):
        day = ta.today_ist() - timedelta(days=int(arg or 0))
        if action in ("em", "emok"):          # ضغطة واحدة تسجّل مباشرة
            res = ta.set_emergency(tg_id, ta.linked_name(tg_id), day)
            msg = {"ok": "✅ تم تسجيل اليوم طوارئ.",
                   "has_reports": "⚠️ لديك تقارير اليوم ⇒ يُحسب «عمل» تلقائياً.",
                   "has_leave": "⚠️ اليوم مسجّل إجازة معتمدة.",
                   "not_allowed": "⚠️ يمكن تسجيل الطوارئ لليوم فقط."}.get(res)
            await q.answer(msg, show_alert=res != "ok")
        else:
            ta.clear_emergency(tg_id, day)
            await q.answer("↩️ أُلغي تسجيل الطوارئ.")
        await _go_home(update, context)
        return

    if action in ("ab", "abx"):
        day = ta.today_ist()
        if action == "ab":
            name = ta.linked_name(tg_id)
            res = ta.set_absent(tg_id, name, day)
            msg = {"ok": "❌ تم تسجيل غيابك اليوم وأُبلغت الإدارة.",
                   "has_reports": "⚠️ لديك تقارير اليوم ⇒ يُحسب «عمل» تلقائياً.",
                   "has_leave": "⚠️ اليوم مسجّل إجازة معتمدة.",
                   "not_allowed": "⚠️ غير متاح."}.get(res)
            await q.answer(msg, show_alert=True)
            if res == "ok":
                from bot.handlers.admin.admin_attendance import notify_admins_absence
                await notify_admins_absence(context.bot, name or str(tg_id), day)
        else:
            ta.clear_day_mark(tg_id, day, "absent")
            await q.answer("↩️ أُلغي تسجيل الغياب.")
        await _go_home(update, context)
        return
    if action == "lv":
        st.pop("start", None)
        await _ask_start(update, context)
        return
    if action == "lvs":
        if arg == "x":
            st.update({"step": "lv_start_text", "ts": time.time()})
            await _show(update, "📅 *أرسل تاريخ بداية الإجازة*\n\nمثال: `25-12` أو `25-12-2026`",
                        KB([[B("🔙 رجوع", callback_data="att:lv")]]))
            return
        st["start"] = (ta.today_ist() + timedelta(days=int(arg))).isoformat()
        await _ask_days(update, context)
        return
    if action == "lvd":
        if "start" not in st:
            await _ask_start(update, context)
            return
        if arg == "x":
            st.update({"step": "lv_days_text", "ts": time.time()})
            await _show(update, f"🔢 *أرسل عدد أيام الإجازة* (1 – {ta.MAX_LEAVE_DAYS})",
                        KB([[B("🔙 رجوع", callback_data="att:lvback_days")]]))
            return
        st["days"] = int(arg)
        await _ask_reason(update, context)
        return
    if action == "lvback_days":
        if "start" not in st:
            await _ask_start(update, context)
        else:
            await _ask_days(update, context)
        return
    if action in ("lvatt", "lvattok", "lvattclr"):
        if not all(k in st for k in ("start", "days", "reason")):
            await _go_home(update, context)
        elif action == "lvattok":
            await _ask_confirm(update, context)
        else:
            if action == "lvattclr":
                st["att"] = []
            await _ask_attach(update, context)
        return
    if action == "lvback_reason":
        if "days" not in st:
            await _ask_start(update, context)
        else:
            await _ask_reason(update, context)
        return
    if action == "lvok":
        if not all(k in st for k in ("start", "days", "reason")):
            await q.answer("⚠️ انتهت الجلسة — ابدأ الطلب من جديد.", show_alert=True)
            await _go_home(update, context)
            return
        await q.answer()
        await _submit_leave(update, context)
        return
    if action == "my":
        await _my_requests(update, context)
        return
    if action == "cx":
        ok = ta.cancel_request(int(arg), tg_id)
        await q.answer("↩️ تم سحب الطلب." if ok else "⚠️ لم يعد الطلب معلّقاً.", show_alert=not ok)
        await _my_requests(update, context)
        return
    await _go_home(update, context)


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """نص أثناء خطوات الإجازة فقط (التاريخ / عدد الأيام / السبب)."""
    st = context.user_data.get(_KEY) or {}
    step = st.get("step")
    if step not in ("lv_start_text", "lv_days_text", "lv_reason"):
        return
    text = (update.message.text or "").strip()
    try:
        from core.routing.registry import registry
        menu = registry.all_menu_buttons()
    except Exception:
        menu = set()
    if time.time() - st.get("ts", 0) > _TIMEOUT or text.startswith("/") or text in menu:
        _reset(context)               # زر قائمة/أمر ⇒ نخرج بهدوء ونتركه لمعالجه
        return

    today = ta.today_ist()
    if step == "lv_start_text":
        d = parse_day(text, today)
        if not d or not (today - timedelta(days=_LEAVE_BACKDATE) <= d <= today + timedelta(days=_LEAVE_AHEAD)):
            await update.message.reply_text(
                f"⚠️ تاريخ غير صالح. أرسله مثل `25-12` (من {(today - timedelta(days=_LEAVE_BACKDATE)).strftime('%d-%m')} "
                f"حتى {(today + timedelta(days=_LEAVE_AHEAD)).strftime('%d-%m-%Y')}).", parse_mode="Markdown")
            raise ApplicationHandlerStop
        st["start"] = d.isoformat()
        await _ask_days(update, context)
    elif step == "lv_days_text":
        t = re.sub(r"[٠-٩]", lambda m: str("٠١٢٣٤٥٦٧٨٩".index(m.group())), text)
        if not t.isdigit() or not 1 <= int(t) <= ta.MAX_LEAVE_DAYS:
            await update.message.reply_text(f"⚠️ أرسل رقماً من 1 إلى {ta.MAX_LEAVE_DAYS}.")
            raise ApplicationHandlerStop
        st["days"] = int(t)
        await _ask_reason(update, context)
    else:
        if len(text) < 3:
            await update.message.reply_text("⚠️ اكتب السبب بوضوح (3 أحرف على الأقل).")
            raise ApplicationHandlerStop
        st["reason"] = text[:1000]
        await _ask_attach(update, context)
    raise ApplicationHandlerStop


async def on_media(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """صورة/ملف أثناء خطوة مرفقات الإجازة فقط."""
    st = context.user_data.get(_KEY) or {}
    if st.get("step") != "lv_attach":
        return
    if time.time() - st.get("ts", 0) > _TIMEOUT:
        _reset(context)
        return
    m = update.message
    if m.photo:
        item = {"t": "photo", "id": m.photo[-1].file_id}
    elif m.document:
        item = {"t": "doc", "id": m.document.file_id}
    else:
        return
    att = st.setdefault("att", [])
    st["ts"] = time.time()
    if len(att) >= ta.MAX_LEAVE_ATTACHMENTS:
        await m.reply_text(f"⚠️ الحد الأقصى {ta.MAX_LEAVE_ATTACHMENTS} مرفقات — اضغط «متابعة».")
        raise ApplicationHandlerStop
    att.append(item)
    # ألبوم صور ⇒ رسالة تأكيد واحدة لأول صورة فقط (لا ضجيج)
    gid = m.media_group_id
    if not gid or gid != st.get("_last_group"):
        st["_last_group"] = gid
        text, kb = _attach_prompt(st)
        await m.reply_text(text, reply_markup=kb, parse_mode="Markdown")
    raise ApplicationHandlerStop


def register(app) -> None:
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.Regex(rf"^{MENU_BUTTON}$"), entry),
                    group=-1)
    app.add_handler(CallbackQueryHandler(on_callback, pattern=r"^att:"), group=-4)
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.TEXT & ~filters.COMMAND, on_text),
                    group=-4)
    # مرفقات طلب الإجازة — group -5: قبل collector المرفقات (-1) ومعالجات الوسائط الأخرى
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & (filters.PHOTO | filters.Document.ALL),
                                   on_media), group=-5)
