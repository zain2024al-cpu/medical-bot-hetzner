# bot/handlers/user/user_reports_add_new_system/flows/oncology_plan.py
"""
الخطة العلاجية للكيماوي / المناعي / الموجّه (2026-12-12، بطلب المستخدم).

- أول تقرير للمريض: كم عدد الدورات/الجلسات المقررة؟ ← رقم الحالية ←
  (الكيماوي فقط) نظام الدورة: دورة واحدة فقط / عدة جلسات في كل دورة.
- التقارير التالية: شاشة واحدة «آخر مسجّل 2 من 4» ⇒ [✅ الدورة 3] بضغطة،
  أو [🔢 رقم آخر]، أو [✏️ تعديل العدد الكلي] (تمديد 4 ⇒ 6) بسبب اختياري.

⚠️ لا يُكتب شيء في قاعدة البيانات أثناء الإدخال: كل الاختيارات تُجمَع في
`report_tmp["_plan_pending"][key]` وتُطبَّق في `commit_pending_plans` بعد نشر
التقرير فعلاً — فالرجوع/الإلغاء لا يترك خطة نصف مكتملة أو عدّاداً متقدّماً.

يعمل للمسارين: النوع المفرد، وطابور «🎗️ جلسات الأورام» (أكثر من نوع).
"""
from __future__ import annotations

import logging

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from services.treatment_plan_service import unit_labels
from ..states import (
    PLAN_TOTAL, PLAN_CURRENT, PLAN_CHEMO_MODE, PLAN_NEXT, PLAN_EDIT_TOTAL, PLAN_EDIT_REASON,
    PLAN_SESSIONS_COUNT,
)

logger = logging.getLogger(__name__)

PLAN_KEYS = ("chemo", "immuno", "targeted")
PLAN_STATES = (PLAN_TOTAL, PLAN_CURRENT, PLAN_CHEMO_MODE, PLAN_NEXT, PLAN_EDIT_TOTAL, PLAN_EDIT_REASON,
               PLAN_SESSIONS_COUNT)
_MAX_SESSIONS_PER_CYCLE = 30


def sessions_per_cycle_text(n) -> str:
    """cycle_has_sessions: 0 = جلسة واحدة فقط، ≥2 = العدد الفعلي، 1 = قديم (عدة بلا عدد)."""
    if n == 0:
        return "جلسة واحدة فقط في كل دورة"
    if n == 2:
        return "جلستان في كل دورة"
    if n and n > 2:
        return f"{n} جلسات في كل دورة"
    if n == 1:
        return "عدة جلسات في كل دورة"
    return ""

_LABEL = {"chemo": ("💉", "العلاج الكيماوي"), "immuno": ("🧬", "العلاج المناعي"),
          "targeted": ("🎯", "العلاج الموجه")}
_MAX_TOTAL = 100


# ── أدوات ──────────────────────────────────────────────────────────────────────
def _tmp(context) -> dict:
    return context.user_data.setdefault("report_tmp", {})


def _key(context) -> str:
    return _tmp(context).get("_plan_key") or "chemo"


def _p(context) -> dict:
    return _tmp(context).setdefault("_plan_pending", {}).setdefault(_key(context), {})


def _nav_row():
    return [InlineKeyboardButton("🔙 رجوع", callback_data="nav:back"),
            InlineKeyboardButton("❌ إلغاء", callback_data="nav:cancel")]


def _head(key) -> str:
    icon, label = _LABEL[key]
    return f"{icon} **{label}**"


def _int(text, lo=1, hi=_MAX_TOTAL * 3):
    t = (text or "").strip()
    if not t.isdigit():
        return None
    n = int(t)
    return n if lo <= n <= hi else None


# ── الشاشات (نص + أزرار) — مصدر واحد للعرض الأمامي والرجوع ──────────────────
def screen(state, context):
    key = _key(context)
    p = _p(context)
    one, the, pl = unit_labels(key)
    head = _head(key)
    if state == PLAN_TOTAL:
        # ⚠️ إجباري — لا زر «غير محدد» (بطلب المستخدم 2026-12-12: كل مترجم يكتب المجموع)
        return (f"{head}\n\n📋 **كم عدد ال{pl} المقررة للمريض؟**\n\nأدخل رقماً (مثال: 6 {pl})",
                InlineKeyboardMarkup([_nav_row()]))
    if state == PLAN_CURRENT:
        of = f" (من {p['total']})" if p.get("total") else ""
        return (f"{head}\n\n🔢 **رقم {the} الحالية؟**{of}\n\nأدخل رقماً (مثال: 3):",
                InlineKeyboardMarkup([_nav_row()]))
    if state == PLAN_CHEMO_MODE:
        return (f"{head}\n\n🧩 **عدد الجلسات في كل دورة؟**\n\n"
                "يُحفَظ مع الخطة، ويمكن تعديله لاحقاً.",
                InlineKeyboardMarkup([
                    [InlineKeyboardButton("1️⃣ جلسة واحدة فقط", callback_data="oplan:mode:single")],
                    # اختياران فقط (بطلب المستخدم) — «oplan:mode:2» ما زال مقبولاً لرسائل قديمة
                    [InlineKeyboardButton("🔢 جلستين أو أكثر (أدخل العدد)", callback_data="oplan:mode:more")],
                    _nav_row()]))
    if state == PLAN_SESSIONS_COUNT:
        return (f"{head}\n\n🔢 **كم عدد الجلسات في كل دورة؟**\n\nأدخل رقماً (مثال: 2 أو 3 جلسات)",
                InlineKeyboardMarkup([_nav_row()]))
    if state == PLAN_NEXT:
        total, last = p.get("total"), p.get("last") or 0
        lines = [head, "", f"📋 **الخطة:** {total} {pl}"]
        if p.get("old_total") and p["old_total"] != total:
            lines.append(f"✏️ عُدّلت من {p['old_total']} إلى {total}")
        lines.append(f"📍 **آخر {one} مسجّلة:** {last} من {total}")
        if key == "chemo" and sessions_per_cycle_text(p.get("has_sessions")):
            lines.append(f"🧩 {sessions_per_cycle_text(p.get('has_sessions'))}")
        rows = []
        if last >= (total or 0):
            lines += ["", f"✅ **اكتملت الخطة.** هل مدّد الطبيب، أم هذه خطة جديدة؟"]
            rows.append([InlineKeyboardButton("✏️ تمديد العدد الكلي", callback_data="oplan:edit")])
            rows.append([InlineKeyboardButton("🆕 خطة جديدة", callback_data="oplan:new"),
                         InlineKeyboardButton("🔢 رقم آخر", callback_data="oplan:other")])
        else:
            lines += ["", f"ما رقم {the} في هذا التقرير؟"]
            rows.append([InlineKeyboardButton(f"✅ {the} {last + 1}", callback_data="oplan:next")])
            rows.append([InlineKeyboardButton("🔢 رقم آخر", callback_data="oplan:other"),
                         InlineKeyboardButton("✏️ تعديل العدد الكلي", callback_data="oplan:edit")])
        if key == "chemo":
            rows.append([InlineKeyboardButton("🧩 تعديل عدد الجلسات في الدورة",
                                              callback_data="oplan:editmode")])
        rows.append(_nav_row())
        return "\n".join(lines), InlineKeyboardMarkup(rows)
    if state == PLAN_EDIT_TOTAL:
        return (f"{head}\n\n✏️ **العدد الكلي الجديد لـ{pl}؟**\n\nالحالي: {p.get('total')}",
                InlineKeyboardMarkup([_nav_row()]))
    if state == PLAN_EDIT_REASON:
        return (f"{head}\n\n📝 **سبب التعديل؟** (اختياري)\n\n"
                f"مثال: قرار الطبيب بالتمديد. أو اضغط «تخطي».",
                InlineKeyboardMarkup([[InlineKeyboardButton("⏭️ تخطي", callback_data="oplan:noreason")],
                                      _nav_row()]))
    raise ValueError(state)


async def _show(message, context, state, query=None):
    text, markup = screen(state, context)
    context.user_data["_conversation_state"] = state
    if query is not None:
        try:
            await query.edit_message_text(text, reply_markup=markup, parse_mode="Markdown")
            return state
        except Exception:
            logger.debug("oncology_plan: تعذّر تعديل الرسالة — إرسال جديدة", exc_info=True)
    await message.reply_text(text, reply_markup=markup, parse_mode="Markdown")
    return state


async def render_for_back(state, query, context):
    """يُستدعى من execute_smart_state_action عند الرجوع إلى إحدى شاشات الخطة."""
    return await _show(query.message, context, state, query=query)


# ── نقطة الدخول ────────────────────────────────────────────────────────────────
async def start_plan_step(message, context, key: str):
    """أول شاشة لنوع واحد (مفرد أو ضمن الطابور)."""
    data = _tmp(context)
    data["_plan_key"] = key
    data["_treatment_key"] = key
    data.setdefault("_plan_pending", {})[key] = {}
    p = _p(context)

    plan = None
    pid = data.get("patient_id")
    if pid:
        try:
            from services.treatment_plan_service import get_active_plan
            plan = get_active_plan(pid, key)
        except Exception:
            logger.warning("oncology_plan: تعذّر جلب الخطة — يُكمل بلا خطة", exc_info=True)
    else:
        # مريض غير موجود في القاعدة (اسم يدوي) ⇒ لا يمكن حفظ خطة: رقم الحالية فقط
        p["no_store"] = True
        return await _show(message, context, PLAN_CURRENT)

    if plan and plan.get("mode") == "sessions" and plan.get("total_sessions"):
        p.update(plan_id=plan["id"], total=plan["total_sessions"], last=plan.get("current_session") or 0,
                 has_sessions=plan.get("cycle_has_sessions"))
        return await _show(message, context, PLAN_NEXT)
    return await _show(message, context, PLAN_TOTAL)


# ── المعالِجات ─────────────────────────────────────────────────────────────────
async def handle_plan_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    state = context.user_data.get("_conversation_state")
    msg = update.message
    p = _p(context)
    text = (msg.text or "").strip()

    if state == PLAN_TOTAL:
        n = _int(text, 1, _MAX_TOTAL)
        if n is None:
            await msg.reply_text(f"⚠️ أدخل رقماً بين 1 و{_MAX_TOTAL}:")
            return PLAN_TOTAL
        p["total"] = n
        return await _show(msg, context, PLAN_CURRENT)

    if state == PLAN_CURRENT:
        n = _int(text)
        if n is None:
            await msg.reply_text("⚠️ أدخل رقماً صحيحاً أكبر من صفر:")
            return PLAN_CURRENT
        p["current"] = n
        if (_key(context) == "chemo" and p.get("has_sessions") is None
                and not p.get("no_store") and not p.get("plan_id")):
            return await _show(msg, context, PLAN_CHEMO_MODE)
        return await _finish(msg, context)

    if state == PLAN_EDIT_TOTAL:
        n = _int(text, 1, _MAX_TOTAL)
        if n is None:
            await msg.reply_text(f"⚠️ أدخل رقماً بين 1 و{_MAX_TOTAL}:")
            return PLAN_EDIT_TOTAL
        p.setdefault("old_total", p.get("total"))
        p["new_total_pending"] = n
        return await _show(msg, context, PLAN_EDIT_REASON)

    if state == PLAN_EDIT_REASON:
        _apply_total_edit(p, text[:300])
        return await _show(msg, context, PLAN_NEXT)

    if state == PLAN_SESSIONS_COUNT:
        n = _int(text, 2, _MAX_SESSIONS_PER_CYCLE)
        if n is None:
            await msg.reply_text(f"⚠️ أدخل رقماً بين 2 و{_MAX_SESSIONS_PER_CYCLE}:")
            return PLAN_SESSIONS_COUNT
        return await _set_sessions_per_cycle(msg, context, n)

    return state


async def handle_plan_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    action = q.data.split(":", 1)[1]
    p = _p(context)

    if action == "mode:more":
        return await _show(q.message, context, PLAN_SESSIONS_COUNT, query=q)
    if action.startswith("mode:"):
        n = 0 if action == "mode:single" else 2
        return await _set_sessions_per_cycle(q.message, context, n, query=q)
    if action == "editmode":
        p["editing_mode"] = True
        p.setdefault("old_has_sessions", p.get("has_sessions"))
        return await _show(q.message, context, PLAN_CHEMO_MODE, query=q)
    if action == "next":
        p["current"] = (p.get("last") or 0) + 1
        return await _finish(q.message, context, query=q)
    if action == "other":
        return await _show(q.message, context, PLAN_CURRENT, query=q)
    if action == "edit":
        return await _show(q.message, context, PLAN_EDIT_TOTAL, query=q)
    if action == "new":
        for k in ("plan_id", "total", "last", "old_total", "edit_reason", "has_sessions"):
            p.pop(k, None)
        p["new"] = True
        return await _show(q.message, context, PLAN_TOTAL, query=q)
    if action == "noreason":
        _apply_total_edit(p, None)
        return await _show(q.message, context, PLAN_NEXT, query=q)
    return context.user_data.get("_conversation_state")


async def _set_sessions_per_cycle(message, context, n: int, query=None):
    """يحفظ عدد الجلسات في الدورة (0 = واحدة فقط) ثم يكمل: تعديل ⇒ شاشة الخطة، وإلا الملخص."""
    p = _p(context)
    p["has_sessions"] = n
    if p.pop("editing_mode", False):
        return await _show(message, context, PLAN_NEXT, query=query)
    return await _finish(message, context, query=query)


def chemo_session_text(context) -> str:
    """نص سؤال «رقم الجلسة ضمن الدورة» — يذكر العدد إن كان معروفاً (من 3)."""
    p = _tmp(context).get("_plan_pending", {}).get("chemo", {})
    n = p.get("has_sessions")
    of = f" (من {n})" if n and n >= 2 else ""
    return (f"🔢 **رقم الجلسة ضمن الدورة الحالية؟**{of}\n\n"
            "أدخل رقم هذه الجلسة (مثال: 2):")


def _apply_total_edit(p: dict, reason):
    p["total"] = p.pop("new_total_pending", p.get("total"))
    p["edit_reason"] = (reason or None)


# ── الملخص والمتابعة ───────────────────────────────────────────────────────────
def build_summary(key: str, p: dict) -> str:
    """⚠️ السطر «رقم X الحالية: N» بنفس صيغة _build_manual_session_summary —
    يعتمد عليه تعديل التقرير بعد النشر (user_reports_edit._DIALYSIS_SESSION_PATTERN)."""
    from .treatment_sessions import TREATMENT_MEDICAL_ACTION
    one, the, pl = unit_labels(key)
    total = p.get("total")
    line = f"رقم {the} الحالية: {p.get('current')}" + (f" من {total}" if total else "")
    out = [f"📋 **{TREATMENT_MEDICAL_ACTION[key]}**", "", line]
    if total:
        out.append(f"📋 الخطة العلاجية: {total} {pl}")
    if p.get("old_total") and p["old_total"] != total:
        out.append(f"✏️ عُدّلت الخطة من {p['old_total']} إلى {total}"
                   + (f" — {p['edit_reason']}" if p.get("edit_reason") else ""))
    if key == "chemo" and sessions_per_cycle_text(p.get("has_sessions")):
        out.append(f"🧩 {sessions_per_cycle_text(p.get('has_sessions'))}")
        old = p.get("old_has_sessions", p.get("has_sessions"))
        if old != p.get("has_sessions") and sessions_per_cycle_text(old):
            out.append(f"✏️ عُدّل من: {sessions_per_cycle_text(old)}")
    return "\n".join(out)


async def _finish(message, context, query=None):
    key = _key(context)
    p = _p(context)
    data = _tmp(context)
    summary = build_summary(key, p)
    p["done"] = True
    queue_mode = data.get("_onc_queue") is not None
    if queue_mode:
        data.setdefault("_onc_summaries", {})[key] = summary
    else:
        data["treatment_plan_summary"] = summary

    if query is not None:
        try:
            await query.edit_message_text("✅ تم الحفظ\n\n" + summary, parse_mode="Markdown")
        except Exception:
            logger.debug("oncology_plan: تعذّر تعديل رسالة الملخص", exc_info=True)
    else:
        await message.reply_text("✅ تم الحفظ\n\n" + summary, parse_mode="Markdown")

    if key == "chemo" and p.get("has_sessions") != 0:
        if queue_mode:
            from .oncology_multiselect import _prompt_chemo_session_number_queue
            return await _prompt_chemo_session_number_queue(message, context)
        from .treatment_sessions import _prompt_chemo_session_number
        from ..states import TREATMENT_CHEMO_SESSION_NUMBER
        await _prompt_chemo_session_number(message, context)
        context.user_data["_conversation_state"] = TREATMENT_CHEMO_SESSION_NUMBER
        return TREATMENT_CHEMO_SESSION_NUMBER

    data.pop("chemo_session_number", None)
    from .oncology_multiselect import _after_type_numbers
    return await _after_type_numbers(message, context)


async def handle_chemo_session_none(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """زر «⏭️ هذه الدورة بلا جلسات» في شاشة رقم الجلسة (مفرد أو طابور)."""
    q = update.callback_query
    await q.answer()
    _tmp(context).pop("chemo_session_number", None)
    try:
        await q.edit_message_text("⏭️ هذه الدورة بلا جلسات")
    except Exception:
        logger.debug("oncology_plan: تعذّر تعديل رسالة بلا جلسات", exc_info=True)
    from .oncology_multiselect import _after_type_numbers
    return await _after_type_numbers(q.message, context)


def chemo_session_markup() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("⏭️ هذه الدورة بلا جلسات", callback_data="chemo_sess:none")],
        _nav_row(),
    ])


# ── التطبيق بعد النشر ──────────────────────────────────────────────────────────
def commit_pending_plans(data: dict, actor_id=None, actor_name=None) -> None:
    """يُستدعى بعد حفظ التقرير بنجاح. لا يرفع استثناء أبداً (لا يُفشل النشر)."""
    pending = data.get("_plan_pending") or {}
    pid = data.get("patient_id")
    if not pending or not pid:
        return
    from services.treatment_plan_service import (
        create_plan, edit_plan, record_progress, close_active_plans,
    )
    for key, p in pending.items():
        try:
            cur, total = p.get("current"), p.get("total")
            if not p.get("done") or p.get("no_store") or not cur or not total:
                continue
            if p.get("plan_id") and not p.get("new"):
                updates = {}
                if p.get("old_total") and p["old_total"] != total:
                    updates.update(total_sessions=total, current_session=cur)
                if "old_has_sessions" in p and p["old_has_sessions"] != p.get("has_sessions"):
                    updates["cycle_has_sessions"] = p.get("has_sessions")
                if updates:
                    updates.setdefault("current_session", cur)
                    edit_plan(p["plan_id"], updates,
                              changed_by=actor_id, changed_by_name=actor_name,
                              reason=p.get("edit_reason"))
                else:
                    record_progress(p["plan_id"], cur)
            else:
                close_active_plans(pid, key)
                create_plan(pid, key, "sessions", total_sessions=total, current_session=cur,
                            cycle_has_sessions=p.get("has_sessions"),
                            created_by=actor_id, created_by_name=actor_name)
        except Exception:
            logger.exception(f"[oncology_plan] فشل حفظ خطة {key} للمريض {pid} — التقرير نُشر بلا تحديث الخطة")
    data.pop("_plan_pending", None)
