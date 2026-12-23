"""🔍 بحث بالاسم في قوائم الأدمن المُصفّحة — مكوّن واحد مشترك.

الفكرة: زر «🔍 بحث بالاسم» في القائمة ⇒ يكتب الأدمن جزءاً من الاسم ⇒ يردّ
البوت برسالة فيها الأسماء المطابقة **بنفس أزرار القائمة الأصلية** (نفس
callback_data)، فالضغط على أي نتيجة يكمل تماماً كما لو اختيرت من القائمة.
لا يتغيّر أي منطق في الشاشات نفسها.

لكل قائمة «نوع» (kind) في ``_KINDS``: دالة تُرجِع (نص، صفوف أزرار) للنتائج،
وزرّ الرجوع إلى القائمة. المطابقة بنفس توحيد الحروف العربية المستعمل في
بحث المستشفيات/الأقسام (أ/إ/آ⇒ا، ة⇒ه، ى⇒ي، وكل الكلمات بأي ترتيب).

انتظار النص يُلغى تلقائياً عند الضغط على أي زر آخر، أو أي زر قائمة/أمر،
أو بعد ``_TIMEOUT`` ثانية — فلا يخطف نصاً موجَّهاً لخطوة أخرى.
"""
from __future__ import annotations

import logging
import time
from typing import Callable

from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as KB, Update
from telegram.ext import ApplicationHandlerStop, CallbackQueryHandler, ContextTypes, MessageHandler, filters

logger = logging.getLogger(__name__)

PFX = "asrch"
_KEY = "_asrch"
_TIMEOUT = 600
MAX_RESULTS = 25


def search_button(kind: str, arg: str = "", label: str = "🔍 بحث بالاسم") -> B:
    return B(label, callback_data=f"{PFX}:{kind}:{arg}")


def _matches(name: str, q: str) -> bool:
    from bot.handlers.user.user_reports_add_new_system.selection_search_inline import matches
    return matches(name or "", q)


def _md(s) -> str:
    return str(s).replace("*", "").replace("_", " ").replace("`", "").replace("[", "(")


# ── مصادر النتائج لكل قائمة ────────────────────────────────────────────────────

def _all_patients() -> list[dict]:
    from services.patients_service import get_patients_paginated
    return get_patients_paginated(page=0, per_page=100000)[0]


def _archive_patients(archived: bool) -> list[dict]:
    from services.patients_service import get_patients_paginated_by_archive
    return get_patients_paginated_by_archive(page=0, per_page=100000, archived=archived)[0]


def _r_pview(context, q, arg):
    hits = [p for p in _all_patients() if _matches(p["name"], q)]
    lines = [f"{i}. {p['name']}{' 💊' if p.get('patient_type') == 'pharmacy_only' else ''}"
             for i, p in enumerate(hits[:MAX_RESULTS], 1)]
    return len(hits), lines, []


def _r_pedit(context, q, arg):
    hits = [p for p in _all_patients() if _matches(p["name"], q)]
    cache = context.user_data.setdefault("patient_names_cache", {})
    rows = []
    for p in hits[:MAX_RESULTS]:
        cache[p["id"]] = p["name"]
        rows.append([B(f"✏️ {p['name']}", callback_data=f"edit_patient:{p['id']}")])
    return len(hits), [], rows


def _r_ptype(context, q, arg):
    from bot.handlers.admin.admin_schedule_management import _ptype_label
    hits = [p for p in _all_patients()
            if p.get("patient_type") != "companion_parent" and _matches(p["name"], q)]
    cache = context.user_data.setdefault("patient_names_cache", {})
    rows = []
    for p in hits[:MAX_RESULTS]:
        cache[p["id"]] = p["name"]
        rows.append([B(f"🔄 {p['name']} — {_ptype_label(p.get('patient_type'))}",
                       callback_data=f"sel_ptype:{p['id']}")])
    return len(hits), [], rows


def _r_pexit(context, q, arg):
    hits = [p for p in _archive_patients(False) if _matches(p["name"], q)]
    rows = [[B(f"👤 {p['name']}{' 💊' if p.get('patient_type') == 'pharmacy_only' else ''}",
               callback_data=f"pex:start:{p['id']}:0")] for p in hits[:MAX_RESULTS]]
    return len(hits), [], rows


def _r_parch(context, q, arg):
    hits = [p for p in _archive_patients(True) if _matches(p["name"], q)]
    rows = []
    for p in hits[:MAX_RESULTS]:
        when = p.get("exit_date") or (p["archived_at"].strftime('%Y-%m-%d') if p.get("archived_at") else "")
        icon = {"traveled": "✈️", "deceased": "🕊️"}.get(p.get("exit_type"), "🧳")
        wait = " ⏳" if p.get("exit_type") and not p.get("exit_documented") else ""
        rows.append([B(f"{icon} {p['name']}{' — ' + when if when else ''}{wait}",
                       callback_data=f"pex:undoask:{p['id']}:0")])
    return len(hits), [], rows


def _users(kind: str):
    from db.models import User
    from db.session import SessionLocal
    with SessionLocal() as s:
        base = s.query(User).filter(User.tg_user_id.isnot(None))
        if kind in ("pending",):
            base = base.filter(User.is_approved.is_(False))
        elif kind in ("approved", "perm"):
            base = base.filter(User.is_approved.is_(True))
        elif kind == "suspended":
            base = base.filter(User.is_suspended.is_(True))
        users = base.order_by(User.created_at.desc()).all()
        s.expunge_all()
    return users


def _user_hit(u, q) -> bool:
    from bot.handlers.admin.admin_users_management import _display_name
    hay = f"{_display_name(u)} {u.full_name or ''} {u.username or ''} {u.tg_user_id or ''}"
    return _matches(hay, q)


def _r_users(context, q, arg):
    from bot.handlers.admin.admin_users_management import _list_kb
    kind = arg or "all"
    hits = [u for u in _users(kind) if _user_hit(u, q)]
    rows = list(_list_kb(kind, 0, 1, hits[:MAX_RESULTS]).inline_keyboard[:-1]) if hits else []
    return len(hits), [], rows


def _r_perm(context, q, arg):
    from bot.handlers.admin.admin_users_management import _perm_list_kb
    hits = [u for u in _users("perm") if _user_hit(u, q)]
    rows = list(_perm_list_kb(0, 1, hits[:MAX_RESULTS]).inline_keyboard[:-1]) if hits else []
    return len(hits), [], rows


def _translator_names() -> list[str]:
    from bot.handlers.admin.admin_translators_management import get_translator_names_from_file
    return sorted(get_translator_names_from_file() or [], key=lambda x: x.strip())


def _r_tview(context, q, arg):
    hits = [n for n in _translator_names() if _matches(n, q)]
    return len(hits), [f"{i}. 👤 {n}" for i, n in enumerate(hits[:MAX_RESULTS], 1)], []


def _r_tlist(store_key: str, icon: str, cb: str):
    def fn(context, q, arg):
        names = _translator_names()
        context.user_data[store_key] = names        # نفس الفهارس التي يقرأها معالج الزر
        hits = [(i, n) for i, n in enumerate(names) if _matches(n, q)]
        rows = [[B(f"{icon} {n[:25] + '...' if len(n) > 25 else n}", callback_data=f"{cb}:{i}")]
                for i, n in hits[:MAX_RESULTS]]
        return len(hits), [], rows
    return fn


def _r_delrep(context, q, arg):
    from bot.handlers.admin.admin_delete_reports import _day_range_ist, _ist_now
    from db.models import Report
    from db.session import SessionLocal
    d = context.user_data.get("delete_reports") or {}
    now = _ist_now()
    start, end = _day_range_ist(d.get("year", now.year), d.get("month", now.month), d.get("day", 0))
    with SessionLocal() as s:
        reps = (s.query(Report).filter(Report.report_date >= start, Report.report_date < end)
                .order_by(Report.report_date.desc()).all())
        hits = [(r.id, r.patient_name or "غير محدد", r.medical_action or "", r.translator_name or "")
                for r in reps if _matches(f"{r.patient_name or ''} {r.translator_name or ''}", q)]
    lines = [f"📌 #{i} — {_md(p)} | {_md(a)} | 🌐 {_md(t)}" for i, p, a, t in hits[:MAX_RESULTS]]
    rows = [[B(f"🗑️ حذف #{i} - {p[:15]}", callback_data=f"delrep:delete:{i}")] for i, p, _a, _t in hits[:MAX_RESULTS]]
    return len(hits), lines, rows


def _r_delhc(context, q, arg):
    from sqlalchemy import extract
    from bot.handlers.admin.admin_delete_reports_menu import _HC_TABLE_CODES, _hc_model_by_code
    from db.session import SessionLocal
    year, month = (int(x) for x in arg.split("-"))
    items = []
    with SessionLocal() as s:
        for code, (label, _m) in _HC_TABLE_CODES.items():
            model = _hc_model_by_code(code)
            for r in s.query(model).filter(extract('year', model.created_at) == year,
                                           extract('month', model.created_at) == month).all():
                name = getattr(r, "patient_name", None) or "غير محدد"
                if _matches(name, q):
                    items.append((r.created_at, code, r.id, name, label))
    items.sort(key=lambda x: x[0] or 0, reverse=True)
    rows = [[B(f"🗑️ حذف #{i} - {n[:15]} ({lbl})", callback_data=f"del_hc:item:{c}:{i}:{year}:{month}:0")]
            for _t, c, i, n, lbl in items[:MAX_RESULTS]]
    return len(items), [], rows


def _r_comp(context, q, arg):
    """📊 التقرير الشامل: خيارات الشريحة الحالية (مستشفيات/أقسام/أطباء/إجراءات)."""
    from bot.handlers.admin.admin_comprehensive_report import _KEY as CR_KEY, _PFX as CR, _TIER_META
    filt = context.user_data.get(CR_KEY) or {}
    if arg not in _TIER_META:
        return 0, [], []
    cb = _TIER_META[arg]["cb"]
    selected = set(filt.get(arg) or [])
    hits = [(i, o) for i, o in enumerate(filt.get("_options") or []) if _matches(o["name"], q)]
    rows = []
    for i, o in hits[:MAX_RESULTS]:
        label = f"{'✅' if o['name'] in selected else '◻️'} {o['name']} ({o['count']})"
        rows.append([B(label[:57] + "…" if len(label) > 60 else label, callback_data=f"{CR}:{cb}:toggle:{i}")])
    return len(hits), [], rows


def _comp_back(arg: str) -> str:
    from bot.handlers.admin.admin_comprehensive_report import _PFX as CR, _TIER_META
    return f"{CR}:{_TIER_META[arg]['cb']}:page:0" if arg in _TIER_META else f"{CR}:cancel"


# kind: (العنوان، دالة النتائج، زر الرجوع(arg) ⇒ callback_data)
_KINDS: dict[str, tuple[str, Callable, Callable[[str], str]]] = {
    "pview": ("📋 أسماء المرضى", _r_pview, lambda a: "view_patient_names"),
    "pedit": ("✏️ تعديل اسم مريض", _r_pedit, lambda a: "edit_patient_name"),
    "ptype": ("🔄 تغيير نوع ظهور مريض", _r_ptype, lambda a: "edit_patient_type"),
    "pexit": ("🚪 تسجيل سفر أو وفاة", _r_pexit, lambda a: "parch:pick:0"),
    "parch": ("📦 المسافرون والمتوفون", _r_parch, lambda a: "parch:list:0"),
    "users": ("👥 المستخدمون", _r_users, lambda a: f"aum:list:{a or 'all'}:0"),
    "perm": ("🔐 إدارة الصلاحيات", _r_perm, lambda a: "aum:permlist:0"),
    "tview": ("📋 المترجمون", _r_tview, lambda a: "view_translators"),
    "tdel": ("🗑️ حذف مترجم", _r_tlist("delete_translator_names_list", "🗑️", "confirm_delete_trans"),
             lambda a: "delete_translator"),
    "tedit": ("✏️ تعديل مترجم", _r_tlist("edit_translator_names_list", "✏️", "select_edit_trans"),
              lambda a: "edit_translator"),
    "delrep": ("🗑️ حذف تقارير المترجمين", _r_delrep, lambda a: "delrep:back_to_list"),
    "comp": ("📊 التقرير الشامل", _r_comp, _comp_back),
    "delhc": ("🏥 حذف تقارير الرعاية الصحية", _r_delhc,
              lambda a: "del_hc:page:{}:{}:0".format(*a.split("-"))),
}


def build_results(context, kind: str, arg: str, q: str) -> tuple[str, KB]:
    title, fn, back = _KINDS[kind]
    total, lines, rows = fn(context, q, arg)
    rows = [r for r in rows if not any((getattr(b, "callback_data", "") or "").startswith(f"{PFX}:") for b in r)]
    if not total:
        text = f"🔍 *{title}*\n\nلا توجد نتائج لـ «{_md(q)}».\nجرّب جزءاً آخر من الاسم."
    else:
        more = f"\n(أول {MAX_RESULTS} نتيجة — اكتب أكثر لتضييق البحث)" if total > MAX_RESULTS else ""
        text = f"🔍 *{title}* — نتائج «{_md(q)}»: {total}{more}"
        if lines:
            text += "\n\n" + "\n".join(lines)
        elif rows:
            text += "\n\nاختر:"
    kb = list(rows) + [[search_button(kind, arg, "🔍 بحث جديد")],
                       [B("🔙 رجوع للقائمة", callback_data=back(arg))]]
    return text[:4000], KB(kb)


# ── المعالِجات ─────────────────────────────────────────────────────────────────

def _is_admin(uid) -> bool:
    from bot.shared_auth import is_admin
    return bool(uid) and is_admin(uid)


async def on_search_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    if not _is_admin(update.effective_user.id if update.effective_user else None):
        await q.answer()
        return
    parts = (q.data or "").split(":", 2)
    kind = parts[1] if len(parts) > 1 else ""
    arg = parts[2] if len(parts) > 2 else ""
    await q.answer()
    if kind not in _KINDS:
        return
    context.user_data[_KEY] = {"kind": kind, "arg": arg, "ts": time.time()}
    title, _fn, back = _KINDS[kind]
    try:
        await q.edit_message_text(
            f"🔍 *{title}*\n\n✏️ اكتب الاسم أو جزءاً منه:",
            reply_markup=KB([[B("❌ إلغاء البحث", callback_data=back(arg))]]),
            parse_mode="Markdown")
    except Exception:
        logger.debug("asrch: edit failed", exc_info=True)
    raise ApplicationHandlerStop


async def clear_on_other_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """أي زر آخر ⇒ لم يعد البحث منتظَراً (لا نوقف بقية المعالجات)."""
    data = (update.callback_query.data or "") if update.callback_query else ""
    if not data.startswith(f"{PFX}:"):
        context.user_data.pop(_KEY, None)


def _menu_texts() -> set[str]:
    texts: set[str] = set()
    try:
        from core.routing.registry import registry
        texts |= set(registry.all_menu_buttons())
    except Exception:
        pass
    try:
        from bot.keyboards import admin_main_kb
        for row in admin_main_kb().keyboard:
            for b in row:
                texts.add(getattr(b, "text", b))
    except Exception:
        pass
    return texts


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    st = context.user_data.get(_KEY)
    if not st:
        return
    text = (update.message.text or "").strip()
    if (time.time() - st.get("ts", 0) > _TIMEOUT or not text or text.startswith("/")
            or text in _menu_texts() or not _is_admin(update.effective_user.id)):
        context.user_data.pop(_KEY, None)        # نتركه لمعالجه الطبيعي
        return
    context.user_data.pop(_KEY, None)
    try:
        body, kb = build_results(context, st["kind"], st.get("arg", ""), text)
    except Exception:
        logger.error("asrch: search failed", exc_info=True)
        body, kb = "⚠️ تعذّر البحث، حاول مرة أخرى.", None
    try:
        await update.message.reply_text(body, reply_markup=kb, parse_mode="Markdown")
    except Exception:
        await update.message.reply_text(body.replace("*", ""), reply_markup=kb)
    raise ApplicationHandlerStop


def register(app) -> None:
    app.add_handler(CallbackQueryHandler(clear_on_other_button), group=-7)
    app.add_handler(CallbackQueryHandler(on_search_button, pattern=rf"^{PFX}:"), group=-6)
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.TEXT & ~filters.COMMAND, on_text),
                    group=-6)
