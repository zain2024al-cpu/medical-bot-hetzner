# =============================
# selection_search_inline.py
# 🔍 البحث الفوري (inline) في المستشفيات والأقسام — نفس تجربة «🔍 بحث عن مريض»
# =============================
#
# زر البحث يكتب بادئة في خانة الكتابة (switch_inline_query_current_chat):
#   «مستشفى: »  ⇒ نتائج المستشفيات      «قسم: » ⇒ نتائج الأقسام والتخصصات
# ومعالج inline الوحيد في البوت (user_patient_search_inline) يوجّه حسب البادئة
# — بلا اعتماد على حالة في الذاكرة، فيعمل حتى بعد إعادة تشغيل البوت.
#
# اختيار نتيجة يُرسل رسالة «__HOSPITAL_SELECTED__:الاسم» / «__DEPT_SELECTED__:الاسم»
# يلتقطها MessageHandler شاشة المستشفى/القسم في المحادثة (handle_*_search).

from __future__ import annotations

import hashlib
import logging
import re

from telegram import InlineQueryResultArticle, InputTextMessageContent, Update
from telegram.ext import ContextTypes

logger = logging.getLogger(__name__)

HOSPITAL_PREFIX = "مستشفى:"
DEPT_PREFIX = "قسم:"
HOSPITAL_SELECTED = "__HOSPITAL_SELECTED__:"
DEPT_SELECTED = "__DEPT_SELECTED__:"
_MAX_RESULTS = 50

_AR_NORMALIZE = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ة": "ه", "ى": "ي", "ـ": ""})
_DIACRITICS = re.compile(r"[ً-ْ]")


def normalize(text: str) -> str:
    """توحيد للمطابقة: أحرف صغيرة، أ/إ/آ⇒ا، ة⇒ه، ى⇒ي، بلا تشكيل أو تطويل."""
    t = _DIACRITICS.sub("", (text or "").lower()).translate(_AR_NORMALIZE)
    return re.sub(r"\s+", " ", t).strip()


def matches(name: str, query: str) -> bool:
    """كل كلمات البحث موجودة في الاسم (بأي ترتيب) — «مانيبال مطار» يجد
    «Manipal Hospital - Old Airport Road» إن كُتبت بالإنجليزية كذلك."""
    words = normalize(query).split()
    hay = normalize(name)
    return all(w in hay for w in words)


def route_query(raw: str):
    """(النوع، نص البحث) إن بدأ الاستعلام ببادئة مستشفى/قسم، وإلا (None، None)."""
    q = (raw or "").strip()
    for kind, prefix in (("hospital", HOSPITAL_PREFIX), ("department", DEPT_PREFIX)):
        if q.startswith(prefix):
            return kind, q[len(prefix):].strip()
        if q == prefix.rstrip(":"):
            return kind, ""
    return None, None


def _rid(kind: str, name: str) -> str:
    return f"{kind}_{hashlib.md5(name.encode('utf-8')).hexdigest()[:16]}"


def _article(kind: str, title: str, description: str, message: str) -> InlineQueryResultArticle:
    return InlineQueryResultArticle(
        id=_rid(kind, message), title=title[:64], description=description[:120],
        input_message_content=InputTextMessageContent(message_text=message),
    )


# ── المستشفيات ────────────────────────────────────────────────────────────────

def hospital_results(query: str, city, tg_id) -> list[InlineQueryResultArticle]:
    from .hospital_handlers import get_hospitals_list, personal_hospitals
    names = get_hospitals_list(city, tg_id=tg_id)       # مستشفيات المترجم أولاً
    mine = personal_hospitals(tg_id)
    hits = [n for n in names if matches(n, query)] if query else names
    out = []
    for n in hits[:_MAX_RESULTS]:
        star = n.strip().lower() in mine
        out.append(_article("hosp", f"{'⭐' if star else '🏥'} {n}",
                            "من مستشفياتك المعتادة" if star else "مستشفى",
                            f"{HOSPITAL_SELECTED}{n}"))
    return out


# ── الأقسام (الرئيسية + المباشرة + كل التخصصات الفرعية) ───────────────────────

def searchable_departments() -> list[tuple[str, str | None]]:
    """[(الاسم، القسم الأب أو None)] — التخصص الفرعي قابل للبحث مباشرة."""
    from ..user_reports_add_helpers import PREDEFINED_DEPARTMENTS, DIRECT_DEPARTMENTS
    out, seen = [], set()
    for main, subs in PREDEFINED_DEPARTMENTS.items():
        for item in [(main, None)] + [(s, main) for s in subs]:
            if item[0] not in seen:
                seen.add(item[0])
                out.append(item)
    for d in DIRECT_DEPARTMENTS:
        if d not in seen:
            seen.add(d)
            out.append((d, None))
    return out


def department_results(query: str) -> list[InlineQueryResultArticle]:
    from ..user_reports_add_helpers import PREDEFINED_DEPARTMENTS
    items = searchable_departments()
    hits = [it for it in items if matches(it[0], query) or (it[1] and matches(it[1], query))] \
        if query else items
    # التطابق في الاسم نفسه قبل التطابق عبر اسم القسم الأب
    if query:
        hits.sort(key=lambda it: 0 if matches(it[0], query) else 1)
    out = []
    for name, parent in hits[:_MAX_RESULTS]:
        if name in PREDEFINED_DEPARTMENTS:
            title, desc = f"📁 {name}", "قسم رئيسي — اختر التخصص بعده"
        elif parent:
            title, desc = f"🏷️ {name}", f"ضمن: {parent}"
        else:
            title, desc = f"🏷️ {name}", "قسم"
        out.append(_article("dept", title, desc, f"{DEPT_SELECTED}{name}"))
    return out


async def answer_selection_query(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """يجيب استعلام inline إن كان بحث مستشفى/قسم. True ⇒ عولج (لا تكمل لبحث المرضى)."""
    iq = update.inline_query
    kind, text = route_query(iq.query if iq else "")
    if kind is None:
        return False
    try:
        if kind == "hospital":
            tg_id = iq.from_user.id if iq.from_user else None
            results = hospital_results(text, context.user_data.get("report_city"), tg_id)
            empty = "لا يوجد مستشفى بهذا الاسم"
        else:
            results = department_results(text)
            empty = "لا يوجد قسم بهذا الاسم"
        if not results:
            results = [InlineQueryResultArticle(
                id=f"{kind}_none", title=f"❌ {empty}", description="جرّب كلمة أخرى",
                input_message_content=InputTextMessageContent(message_text="__SEARCH_NO_RESULT__"))]
        await iq.answer(results, cache_time=1, is_personal=True)
    except Exception as exc:
        logger.error(f"[selection_search] فشل البحث ({kind}, {text!r}): {exc}", exc_info=True)
    return True
