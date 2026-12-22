# ================================================
# bot/handlers/admin/admin_patient_exit.py
# 🚪 تسجيل خروج مريض (سفر / وفاة) — إدارة المرضى ← 🚪 سفر / وفاة
# ================================================
#
# معالج خطوات بأزرار (pex:) يبدأ من قائمة "تسجيل سفر أو وفاة" (parch:pick).
#
#   ✈️ سافر  : النوع ← المسافرون في الرحلة (أكثر من مريض) ← تاريخ الرحلة ←
#              من ← إلى ← ترانزيت ← الطيران ← وقت الإقلاع ← وقت المغادرة من
#              السكن ← الوزن المسموح ← المرافقون ← ملاحظة ← تأكيد
#   🕊️ توفي  : النوع ← التاريخ ← المرافقون ← ملاحظة ← تأكيد
#
# الخطوات قائمة مرتّبة (`_steps`) — «🔙 رجوع» يعود للخطوة السابقة منها دائماً.
# التنفيذ في services/patient_exit_service.apply_exit (لكل مريض على حدة)، ثم
# **منشور واحد «✈️ خطة السفر»** في قروب المغادرين للرحلة كلها. الوفاة لا تُنشر.
#
# النص عبر MessageHandler في group 23 خاص بهذه الشاشة: لا يفعل شيئاً إلا إن
# كانت الخطوة الحالية تنتظر نصّاً، ويوقف المجموعات اللاحقة بعد استهلاكه.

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
_PICK_PER_PAGE = 8

# حقول خطة السفر: (المفتاح، السؤال، قابل للتخطي، زر خاص)
FLIGHT_FIELDS = [
    ("from",    "🛫 **من أين السفر؟**\nاكتب المدينة أو المطار:", False, None),
    ("to",      "🛬 **إلى أين؟**\nاكتب الوجهة:", False, None),
    ("transit", "🔁 **هل يوجد ترانزيت؟**\nاكتب مدينة الترانزيت (ومدّته إن وُجدت)، أو اضغط «بدون ترانزيت»:",
     False, ("✈️ بدون ترانزيت", "بدون ترانزيت")),
    ("airline", "🛩️ **شركة الطيران ورقم الرحلة؟**\nمثال: طيران اليمنية IY 621", True, None),
    ("ftime",   "🕐 **وقت إقلاع الرحلة؟**\nمثال: 14:30", True, None),
    ("dtime",   "🚐 **وقت المغادرة من السكن؟**\nمثال: 10:00", True, None),
    ("weight",  "🧳 **الوزن المسموح؟**\nمثال: 30 كغ شحن + 7 كغ يدوي", True, None),
]
FLIGHT_LABELS = {
    "from": "🛫 من", "to": "🛬 إلى", "transit": "🔁 ترانزيت",
    "airline": "🛩️ الطيران", "ftime": "🕐 وقت الإقلاع",
    "dtime": "🚐 المغادرة من السكن", "weight": "🧳 الوزن المسموح",
}
_FIELD = {k: (q, skip, special) for k, q, skip, special in FLIGHT_FIELDS}
_TEXT_STEPS = {"date", "note"} | set(_FIELD)


def _esc(text) -> str:
    try:
        from bot.handlers.user.user_reports_add_new_system.utils import escape_md_v1
        return escape_md_v1(text)
    except Exception:
        return str(text or "")


def _kb(rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(rows)


def _fmt_date(iso: str) -> str:
    try:
        return datetime.strptime(iso, "%Y-%m-%d").strftime("%d/%m/%Y")
    except Exception:
        return iso or "—"


def _traveled(s: dict) -> bool:
    return s.get("exit_type") == "traveled"


def _steps(s: dict) -> list[str]:
    steps = ["type"]
    if _traveled(s):
        steps.append("travelers")
    steps.append("date")
    if _traveled(s):
        steps += [k for k, *_ in FLIGHT_FIELDS]
    if s.get("companions"):
        steps.append("comps")
    return steps + ["note", "confirm"]


def _nav_row(s: dict):
    return [InlineKeyboardButton("🔙 رجوع", callback_data=f"{PEX}:back"),
            InlineKeyboardButton("❌ إلغاء", callback_data="parch:menu")]


def _travelers_line(s: dict) -> str:
    return "، ".join(_esc(s["names"][str(i)]) for i in s["ids"])


def _load_companions(s: dict) -> None:
    """[[pid, اسم]] لكل مسافر — الافتراضي: كلهم غادروا معه."""
    from services.patient_exit_service import get_patient_companions
    comps = []
    for pid in s["ids"]:
        comps += [[pid, c] for c in get_patient_companions(pid)]
    s["companions"] = comps
    s["sel"] = list(range(len(comps)))


# ── الشاشات ───────────────────────────────────────────────────────────────────

def _screen(s: dict):
    step = s["step"]
    head = f"👤 {_travelers_line(s)}\n\n"

    if step == "type":
        return (f"🚪 **تسجيل خروج مريض**\n\n{head}ما نوع الخروج؟", _kb([
            [InlineKeyboardButton("✈️ سافر", callback_data=f"{PEX}:type:traveled"),
             InlineKeyboardButton("🕊️ توفي", callback_data=f"{PEX}:type:deceased")],
            [InlineKeyboardButton("🔙 رجوع", callback_data=f"parch:pick:{s.get('page', 0)}")],
        ]))

    if step == "travelers":
        rows = [[InlineKeyboardButton(f"❌ {s['names'][str(i)]}", callback_data=f"{PEX}:rm:{i}")]
                for i in s["ids"] if len(s["ids"]) > 1]
        rows.append([InlineKeyboardButton("➕ إضافة مريض آخر في نفس الرحلة",
                                          callback_data=f"{PEX}:add:0")])
        rows.append([InlineKeyboardButton("➡️ متابعة", callback_data=f"{PEX}:next")])
        rows.append(_nav_row(s))
        lines = "\n".join(f"{n}. {_esc(s['names'][str(i)])}" for n, i in enumerate(s["ids"], 1))
        return ("✈️ **المسافرون في هذه الرحلة**\n\n" + lines +
                "\n\nأضف من يسافر معهم في نفس الرحلة، أو اضغط متابعة:", _kb(rows))

    if step == "date":
        word = "الرحلة" if _traveled(s) else "الوفاة"
        return (f"📅 **تاريخ {word}**\n\n{head}اختر، أو اكتب التاريخ بصيغة 25/12/2026:", _kb([
            [InlineKeyboardButton("✅ اليوم", callback_data=f"{PEX}:date:0"),
             InlineKeyboardButton("غداً", callback_data=f"{PEX}:date:-1"),
             InlineKeyboardButton("أمس", callback_data=f"{PEX}:date:1")],
            _nav_row(s),
        ]))

    if step in _FIELD:
        q, skip, special = _FIELD[step]
        rows = []
        if special:
            rows.append([InlineKeyboardButton(special[0], callback_data=f"{PEX}:fset")])
        if skip:
            rows.append([InlineKeyboardButton("⏭️ تخطي", callback_data=f"{PEX}:fskip")])
        rows.append(_nav_row(s))
        cur = s["flight"].get(step)
        extra = f"\n\nالقيمة الحالية: {_esc(cur)}" if cur else ""
        return f"✈️ **خطة السفر**\n\n{q}{extra}", _kb(rows)

    if step == "comps":
        sel = set(s["sel"])
        q = "هل سافر المرافقون معهم؟" if _traveled(s) else "هل غادر المرافقون؟"
        multi = len(s["ids"]) > 1
        rows = []
        for i, (pid, c) in enumerate(s["companions"]):
            owner = f" ({s['names'][str(pid)]})" if multi else ""
            rows.append([InlineKeyboardButton(f"{'✅' if i in sel else '⬜'} {c}{owner}",
                                              callback_data=f"{PEX}:c:{i}")])
        rows.append([InlineKeyboardButton("✅ الكل", callback_data=f"{PEX}:call"),
                     InlineKeyboardButton("⬜ لا أحد", callback_data=f"{PEX}:cnone")])
        rows.append([InlineKeyboardButton("➡️ متابعة", callback_data=f"{PEX}:next")])
        rows.append(_nav_row(s))
        return (f"👥 **المرافقون**\n\n{head}{q}\n"
                "✅ = غادر (يُجمَّد ملف إقامته)\n⬜ = باقٍ (تبقى إقامته نشطة)", _kb(rows))

    if step == "note":
        return (f"📝 **ملاحظة (اختيارية)**\n\n{head}اكتب ملاحظة أو اضغط تخطي:", _kb([
            [InlineKeyboardButton("⏭️ تخطي", callback_data=f"{PEX}:skipnote")],
            _nav_row(s),
        ]))

    # confirm
    from services.patient_exit_service import EXIT_ICON, EXIT_LABEL
    t = s["exit_type"]
    lines = ["🔎 **مراجعة قبل التنفيذ**", "",
             f"{EXIT_ICON[t]} **الحالة:** {EXIT_LABEL[t]}"]
    lines += _people_lines(s, md=True)
    lines.append(f"📅 **التاريخ:** {_fmt_date(s['exit_date'])}")
    if _traveled(s):
        lines += [f"{FLIGHT_LABELS[k]}: {_esc(s['flight'].get(k) or '—')}" for k, *_ in FLIGHT_FIELDS]
    if s.get("note"):
        lines.append(f"📝 **ملاحظة:** {_esc(s['note'])}")
    lines += ["", "**عند التأكيد:**",
              "• يظهرون في بوت الخدمات ⏳ بانتظار توثيق المغادرة"]
    if not _traveled(s):
        lines += ["• يختفي من قوائم المترجمين",
                  "• يُجمَّد ملف إقامته (ومرافقيه المغادرين)"]
    else:
        lines += ["• يبقون ظاهرين في كل القوائم",
                  "• يختفون من الإقامات فقط بعد توثيق الخدمات للمغادرة"]
        lines.append("• تُنشر «✈️ خطة السفر» في قروب المغادرين")
    return "\n".join(lines), _kb([
        [InlineKeyboardButton("✅ تأكيد", callback_data=f"{PEX}:go")],
        _nav_row(s),
    ])


def _companions_of(s: dict, pid: int) -> list[str]:
    sel = set(s["sel"])
    return [c for i, (p, c) in enumerate(s["companions"]) if p == pid and i in sel]


def _people_lines(s: dict, md: bool) -> list[str]:
    b = "**" if md else "*"
    out = [f"👥 {b}المسافرون:{b}" if _traveled(s) else f"👤 {b}المريض:{b}"]
    for n, pid in enumerate(s["ids"], 1):
        comps = _companions_of(s, pid)
        line = f"  {n}. {_esc(s['names'][str(pid)])}"
        if comps:
            line += f"  — مرافقون: {_esc('، '.join(comps))}"
        out.append(line)
    return out


async def _show(target, s: dict, context):
    text, kb = _screen(s)
    s["ts"] = datetime.utcnow().timestamp()
    context.user_data[_KEY] = s
    if hasattr(target, "edit_message_text"):
        await target.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN)
    else:
        await target.reply_text(text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN)


def _go_next(s: dict) -> None:
    if s["step"] == "travelers":
        _load_companions(s)
    steps = _steps(s)
    i = steps.index(s["step"]) if s["step"] in steps else 0
    s["step"] = steps[min(i + 1, len(steps) - 1)]


def _go_back(s: dict) -> bool:
    """False ⇒ لا خطوة قبلها (الرجوع لقائمة المرضى)."""
    steps = _steps(s)
    i = steps.index(s["step"]) if s["step"] in steps else 0
    if i == 0:
        return False
    s["step"] = steps[i - 1]
    return True


# ── قائمة إضافة مسافر ─────────────────────────────────────────────────────────

async def _show_add_picker(query, s: dict, page: int, context):
    from services.patients_service import get_patients_paginated_by_archive
    patients, total, pages = get_patients_paginated_by_archive(
        page=page, per_page=_PICK_PER_PAGE, archived=False)
    chosen = set(s["ids"])
    rows = []
    for p in patients:
        mark = "✅" if p["id"] in chosen else "➕"
        rows.append([InlineKeyboardButton(f"{mark} {p['name']}",
                                          callback_data=f"{PEX}:tog:{p['id']}:{page}")])
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("◀️", callback_data=f"{PEX}:add:{page - 1}"))
    if page + 1 < pages:
        nav.append(InlineKeyboardButton("▶️", callback_data=f"{PEX}:add:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([InlineKeyboardButton(f"✔️ تم ({len(chosen)} مسافر)", callback_data=f"{PEX}:addok")])
    context.user_data[_KEY] = s
    await query.edit_message_text(
        f"➕ **إضافة مسافرين لنفس الرحلة**\n\n📄 صفحة {page + 1} من {max(pages, 1)}\n\n"
        "اضغط على الاسم لإضافته أو إزالته:",
        reply_markup=_kb(rows), parse_mode=ParseMode.MARKDOWN)


# ── النشر ─────────────────────────────────────────────────────────────────────

def build_travel_plan_body(s: dict) -> list[str]:
    body = _people_lines(s, md=False)
    body += ["", f"📅 *تاريخ الرحلة:*  {_fmt_date(s['exit_date'])}"]
    for k, *_ in FLIGHT_FIELDS:
        v = s["flight"].get(k)
        if v:
            body.append(f"*{FLIGHT_LABELS[k]}:*  {_esc(v)}")
    if s.get("note"):
        body.append(f"📝 *ملاحظة:*  {_esc(s['note'])}")
    return body


async def _publish_travel(bot, s: dict, by_id, by_name):
    """✈️ خطة السفر — منشور واحد للرحلة في قروب المغادرين (الوفاة لا تُنشر).

    None = وصل القروب، وإلا سبب الفشل."""
    try:
        from modules.general_services.report_publisher import GSPublishData, publish
        return await publish(bot=bot, data=GSPublishData(
            workflow_type="departures",
            workflow_label="خطة السفر",
            workflow_icon="✈️",
            body_lines=build_travel_plan_body(s),
            private_copies=False,
            created_by_id=by_id,
            created_by_name=by_name or "",
            record_date=datetime.utcnow().isoformat(),
        ))
    except Exception as exc:
        logger.error(f"[pex] فشل نشر خطة السفر: {exc}", exc_info=True)
        return "خطأ غير متوقع أثناء النشر"


_UNPUBLISHED_KEY = "_pex_unpublished"      # آخر خطة لم تصل القروب — لزر «إعادة النشر»
_REPUB_ROW = [InlineKeyboardButton("🔁 إعادة النشر في القروب", callback_data="pex:repub")]


def _not_published_text(reason: str) -> str:
    return ("⚠️ **لم تصل «خطة السفر» إلى قروب المغادرين**\n"
            f"السبب: {_esc(reason)}\n"
            "بعد إصلاح السبب اضغط «🔁 إعادة النشر».")


async def _republish(query, update, context):
    s = context.user_data.get(_UNPUBLISHED_KEY)
    if not s:
        await query.answer("ℹ️ لا توجد خطة بانتظار النشر", show_alert=True)
        return
    await query.answer()
    user = update.effective_user
    reason = await _publish_travel(context.bot, s, user.id, user.full_name)
    back = [InlineKeyboardButton("🔙 رجوع", callback_data="parch:menu")]
    if reason:
        # الوقت يجعل النص مختلفاً، وإلا رفض تيليجرام التعديل («message is not modified»)
        text = f"{_not_published_text(reason)}\n🕐 آخر محاولة: {datetime.now():%H:%M:%S}"
        await query.edit_message_text(text, reply_markup=_kb([_REPUB_ROW, back]), parse_mode=ParseMode.MARKDOWN)
        return
    context.user_data.pop(_UNPUBLISHED_KEY, None)
    await query.edit_message_text("📢 نُشرت «خطة السفر» في قروب المغادرين.", reply_markup=_kb([back]))


def _exit_note(s: dict) -> str:
    """الملاحظة المحفوظة مع كل مريض — تتضمن خطة السفر لتظهر لمختص الخدمات."""
    parts = []
    if _traveled(s):
        parts = [f"{FLIGHT_LABELS[k]}: {s['flight'][k]}" for k, *_ in FLIGHT_FIELDS
                 if s["flight"].get(k)]
        if len(s["ids"]) > 1:
            parts.insert(0, "👥 نفس الرحلة: " + "، ".join(s["names"][str(i)] for i in s["ids"]))
    if s.get("note"):
        parts.append(s["note"])
    return "\n".join(parts)


# ── المعالجات ─────────────────────────────────────────────────────────────────

def _patient_name(pid: int):
    """(الاسم، مؤرشف؟) أو ("", False)."""
    from db.session import SessionLocal
    from db.models import Patient
    with SessionLocal() as s_:
        p = s_.query(Patient).filter_by(id=pid).first()
        return ((p.full_name or "").strip() if p else ""), bool(p and (p.archived_at or p.exit_type))


@require_admin
async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    parts = (query.data or "").split(":")
    action = parts[1] if len(parts) > 1 else ""

    if action == "start":
        try:
            pid = int(parts[2])
            page = int(parts[3]) if len(parts) > 3 else 0
        except Exception:
            await query.answer()
            return
        name, archived = _patient_name(pid)
        if not name:
            await query.answer("⚠️ لم يتم العثور على المريض", show_alert=True)
            return
        if archived:
            await query.answer("ℹ️ هذا المريض مسجَّل خروجه مسبقاً", show_alert=True)
            return
        await query.answer()
        s = {"ids": [pid], "names": {str(pid): name}, "page": page, "step": "type",
             "exit_type": None, "exit_date": None, "flight": {}, "note": "",
             "companions": [], "sel": []}
        _load_companions(s)
        await _show(query, s, context)
        return

    if action == "repub":
        await _republish(query, update, context)
        return

    if action == "undoask":
        await query.answer()
        try:
            pid, page = int(parts[2]), int(parts[3])
        except Exception:
            return
        name, _ = _patient_name(pid)
        await query.edit_message_text(
            f"↩️ **إرجاع المريض**\n\n👤 {_esc(name or '؟')}\n\n"
            "سيُلغى تسجيل خروجه، ويعود نشطاً في القوائم وفي الإقامات "
            "(ومرافقوه الذين غادروا معه). هل أنت متأكد؟",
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

    if action == "tog":
        pid = int(parts[2])
        page = int(parts[3]) if len(parts) > 3 else 0
        if pid in s["ids"]:
            if len(s["ids"]) > 1:
                s["ids"].remove(pid)
            await query.answer()
        else:
            name, archived = _patient_name(pid)
            if not name or archived:
                await query.answer("ℹ️ لا يمكن إضافته (غير موجود أو مسجَّل خروجه)", show_alert=True)
                return
            s["ids"].append(pid)
            s["names"][str(pid)] = name
            await query.answer(f"✅ أُضيف {name}")
        await _show_add_picker(query, s, page, context)
        return

    await query.answer()

    if action == "type" and len(parts) > 2 and parts[2] in ("traveled", "deceased"):
        s["exit_type"] = parts[2]
        if parts[2] == "deceased" and len(s["ids"]) > 1:   # الوفاة لمريض واحد
            s["ids"] = s["ids"][:1]
            _load_companions(s)
        _go_next(s)
    elif action == "next":
        _go_next(s)
    elif action == "back":
        if not _go_back(s):
            context.user_data.pop(_KEY, None)
            from bot.handlers.admin.admin_schedule_management import _render_archive_pick
            await _render_archive_pick(query, s.get("page", 0))
            return
    elif action == "add":
        await _show_add_picker(query, s, int(parts[2]) if len(parts) > 2 else 0, context)
        return
    elif action == "addok":
        s["step"] = "travelers"
    elif action == "rm":
        pid = int(parts[2])
        if pid in s["ids"] and len(s["ids"]) > 1:
            s["ids"].remove(pid)
    elif action == "date":
        days = int(parts[2]) if len(parts) > 2 and parts[2].lstrip("-").isdigit() else 0
        s["exit_date"] = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
        _go_next(s)
    elif action == "fset" and s["step"] in _FIELD and _FIELD[s["step"]][2]:
        s["flight"][s["step"]] = _FIELD[s["step"]][2][1]
        _go_next(s)
    elif action == "fskip" and s["step"] in _FIELD:
        s["flight"].pop(s["step"], None)
        _go_next(s)
    elif action == "c":
        sel = set(s["sel"])
        sel.symmetric_difference_update({int(parts[2])})
        s["sel"] = sorted(sel)
    elif action == "call":
        s["sel"] = list(range(len(s["companions"])))
    elif action == "cnone":
        s["sel"] = []
    elif action == "skipnote":
        s["note"] = ""
        _go_next(s)
    elif action == "go":
        await _execute(query, s, update, context)
        return
    await _show(query, s, context)


async def _execute(query, s: dict, update, context):
    from services.patient_exit_service import apply_exit, EXIT_ICON, EXIT_LABEL
    user = update.effective_user
    by_id = user.id if user else None
    by_name = user.full_name if user else ""
    note = _exit_note(s)
    done, failed, frozen = [], [], 0
    for pid in s["ids"]:
        r = apply_exit(pid, s["exit_type"], s["exit_date"], _companions_of(s, pid),
                       note, by_id, by_name)
        if r:
            done.append(r["name"])
            frozen += r["residency_frozen"]
        else:
            failed.append(s["names"][str(pid)])
    context.user_data.pop(_KEY, None)
    if not done:
        await query.edit_message_text(
            "❌ تعذّر تسجيل الخروج — لم يتغيّر شيء. حاول مجدداً.",
            reply_markup=_kb([[InlineKeyboardButton("🔙 رجوع", callback_data="parch:menu")]]),
        )
        return
    published, retry = "", []
    if _traveled(s):
        reason = await _publish_travel(context.bot, s, by_id, by_name)
        if reason:
            context.user_data[_UNPUBLISHED_KEY] = s
            published, retry = f"\n\n{_not_published_text(reason)}", [_REPUB_ROW]
        else:
            context.user_data.pop(_UNPUBLISHED_KEY, None)
            published = "\n📢 نُشرت «خطة السفر» في قروب المغادرين."
    t = s["exit_type"]
    residency = ("🪪 يبقى في الإقامات حتى توثّق الخدمات المغادرة" if _traveled(s)
                 else f"🪪 جُمِّد في الإقامة: {frozen}")
    fail_txt = f"\n⚠️ تعذّر: {_esc('، '.join(failed))}" if failed else ""
    await query.edit_message_text(
        f"✅ **تم التسجيل**\n\n{EXIT_ICON[t]} {EXIT_LABEL[t]}: {_esc('، '.join(done))}\n"
        f"📅 {_fmt_date(s['exit_date'])}\n"
        f"{residency}\n"
        f"⏳ ظهروا في بوت الخدمات بانتظار توثيق المغادرة.{published}{fail_txt}",
        reply_markup=_kb(retry + [
            [InlineKeyboardButton("🚪 تسجيل آخر", callback_data=f"parch:pick:{s.get('page', 0)}")],
            [InlineKeyboardButton("🔙 رجوع", callback_data="parch:menu")],
        ]),
        parse_mode=ParseMode.MARKDOWN,
    )


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    s = context.user_data.get(_KEY)
    if not s or s.get("step") not in _TEXT_STEPS or not update.message:
        return
    # جلسة متروكة منذ أكثر من 20 دقيقة لا تبتلع نصّ تدفق آخر
    if datetime.utcnow().timestamp() - s.get("ts", 0) > 20 * 60:
        context.user_data.pop(_KEY, None)
        return
    user = update.effective_user
    if not user or not is_admin(user.id):
        return
    text = (update.message.text or "").strip()
    step = s["step"]

    if step == "date":
        from modules.general_services.views import parse_date_input
        d = parse_date_input(text)
        if not d:
            await update.message.reply_text("⚠️ صيغة غير صحيحة — اكتب مثل 25/12/2026")
            raise ApplicationHandlerStop
        s["exit_date"] = d.strftime("%Y-%m-%d")
    elif step in _FIELD:
        s["flight"][step] = text[:200]
    else:  # note
        s["note"] = text[:500]
    _go_next(s)
    await _show(update.message, s, context)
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
