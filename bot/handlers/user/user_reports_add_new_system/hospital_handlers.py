# =============================
# hospital_handlers.py
# معالجات اختيار المستشفى
# =============================

from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.ext import ContextTypes
import logging

from .states import STATE_SELECT_HOSPITAL, STATE_SELECT_DEPARTMENT
from .navigation import nav_push
from .ui_primitives import paginate, pagination_buttons, screen_header, smart_rows
from .selector_context import SelectorContext

logger = logging.getLogger(__name__)

# ✅ مستشفيات مثبَّتة في مرتبة محدَّدة داخل القائمة:
#   المفتاح = جزء من الاسم (بلا حساسية لحالة الأحرف)
#   القيمة  = المرتبة المطلوبة (1 = الأول).
# السبب: الترتيب الافتراضي حسب الاستخدام يدفع أي مستشفى جديد (بلا تقارير
# سابقة) إلى آخر القائمة فيصعب الوصول إليه.
# ملاحظة: تثبيت Rela المؤقت أُزيل بعد فصل قوائم المدن — لم يعد لازماً
# لأن قسم تشناي صار يعرض مستشفيات تشناي حصراً.
_PINNED_HOSPITAL_POSITIONS: dict[str, int] = {}

_CHENNAI_CITY = "chennai"


def _pinned_position(name: str):
    """المرتبة المطلوبة لهذا المستشفى إن كان مثبَّتاً، وإلا None."""
    low = (name or "").strip().lower()
    for kw, pos in _PINNED_HOSPITAL_POSITIONS.items():
        if kw in low:
            return pos
    return None


def _is_chennai_hospital(name: str, city) -> bool:
    """هل المستشفى تابع لمدينة تشناي؟

    يعتمد عمود city أولاً، ويستنتج من الاسم كاحتياط للسجلات القديمة التي
    أُضيفت قبل وجود العمود (الهجرة تسمها تلقائياً، وهذا حزام أمان إضافي).
    """
    if (city or "").strip().lower() == _CHENNAI_CITY:
        return True
    return _CHENNAI_CITY in (name or "").lower()


def _get_usage_counts() -> dict:
    """
    يجلب عدد التقارير لكل مستشفى من جدول Report.
    يُعيد dict: {hospital_name_lower: count}
    """
    try:
        from db.session import SessionLocal
        from db.models import Report
        from sqlalchemy import func
        with SessionLocal() as s:
            rows = (
                s.query(Report.hospital_name, func.count(Report.id))
                .filter(Report.hospital_name.isnot(None), Report.hospital_name != "")
                .group_by(Report.hospital_name)
                .all()
            )
        return {name.strip().lower(): cnt for name, cnt in rows}
    except Exception as e:
        logger.warning(f"⚠️ Could not fetch usage counts: {e}")
        return {}


# ── ⭐ ترتيب شخصي لكل مترجم ────────────────────────────────────────────────
# المترجم يذهب عادةً لنفس المستشفى/المستشفيات يومياً، فالترتيب العام (الأكثر
# تقارير عند الجميع) يدفن مستشفاه في الصفحة الثانية أحياناً. الآن مستشفياته
# المعتادة أولاً: الأكثر **أياماً مختلفة** اختاره فيها خلال آخر
# _PERSONAL_WINDOW_DAYS يوماً (عادة يومية لا كثرة تقارير يوم واحد)، ثم الأحدث.
_PERSONAL_WINDOW_DAYS = 45


def personal_hospital_ranking(tg_id) -> list[str]:
    """أسماء مستشفيات هذا المترجم (بأحرف صغيرة) مرتبةً حسب عادته اليومية."""
    if not tg_id:
        return []
    try:
        from datetime import datetime, timedelta
        from db.session import SessionLocal
        from db.models import Report
        since = datetime.utcnow() - timedelta(days=_PERSONAL_WINDOW_DAYS)
        with SessionLocal() as s:
            rows = (
                s.query(Report.hospital_name, Report.report_date, Report.created_at)
                .filter(Report.submitted_by_user_id == tg_id,
                        Report.hospital_name.isnot(None), Report.hospital_name != "",
                        Report.created_at >= since)
                .all()
            )
    except Exception as e:
        logger.warning(f"⚠️ Could not fetch personal hospital usage for {tg_id}: {e}")
        return []
    days: dict[str, set] = {}
    last: dict[str, object] = {}
    for name, rdate, created in rows:
        key = name.strip().lower()
        when = rdate or created
        days.setdefault(key, set()).add(when.date() if when else None)
        if created and (key not in last or created > last[key]):
            last[key] = created
    # الأكثر أياماً أولاً، ثم الأحدث اختياراً (ترتيبان مستقران متتاليان)
    ordered = sorted(days, key=lambda k: last.get(k) or datetime.min, reverse=True)
    ordered.sort(key=lambda k: len(days[k]), reverse=True)
    return ordered


def personal_hospitals(tg_id) -> set[str]:
    return set(personal_hospital_ranking(tg_id))


def _tg_id(context, message=None):
    """معرّف المترجم في تيليجرام (المحادثة خاصة ⇒ chat.id = user.id)."""
    uid = getattr(context, "_user_id", None) if context is not None else None
    if not uid and message is not None:
        uid = getattr(getattr(message, "chat", None), "id", None)
    return uid


def get_hospitals_list(city=None, tg_id=None) -> list:
    """
    جلب المستشفيات مرتبةً حسب الاستخدام (الأكثر استخداماً أولاً).
    المصدر: Hospital table مع ترتيب من Report.hospital_name.
    Fallback للأبجدية إذا لم تتوفر إحصاءات.

    city="chennai" → مستشفيات تشناي حصراً (قسم «🏙️ تقارير تشناي»).
    city=None      → كل المستشفيات عدا مستشفيات تشناي (التقارير الاعتيادية).
    نفس مبدأ فصل المرضى بين القسمين.
    """
    db_hospitals = []

    try:
        from db.session import SessionLocal
        from db.models import Hospital
        with SessionLocal() as s:
            hospitals = s.query(Hospital).all()
            if hospitals:
                from services.hospitals_service import _INVALID_HOSPITAL_NAMES
                want_chennai = (city or "").strip().lower() == _CHENNAI_CITY
                db_hospitals = [
                    h.name for h in hospitals
                    if h.name and h.name.strip() not in _INVALID_HOSPITAL_NAMES
                    and _is_chennai_hospital(h.name, getattr(h, "city", None)) == want_chennai
                ]
    except Exception as e:
        logger.warning(f"⚠️ Could not load hospitals from database: {e}", exc_info=True)

    if not db_hospitals:
        try:
            from services.hospitals_service import get_all_hospitals
            json_hospitals = get_all_hospitals() or []
            # ✅ نفس فصل المدن يُطبَّق على المسار الاحتياطي أيضاً، وإلا
            # تسرّبت كل المستشفيات لقسم تشناي عند فراغ القاعدة.
            want_chennai = (city or "").strip().lower() == _CHENNAI_CITY
            json_hospitals = [
                n for n in json_hospitals
                if _is_chennai_hospital(n, None) == want_chennai
            ]
            logger.warning(f"⚠️ Hospitals DB empty — JSON fallback ({len(json_hospitals)}, city={city})")
            return list(json_hospitals)
        except Exception as e:
            logger.error(f"❌ Failed to load hospitals from JSON fallback: {e}", exc_info=True)
            return []

    # إزالة التكرار
    seen = set()
    unique = []
    for name in db_hospitals:
        key = name.strip().lower()
        if key not in seen:
            seen.add(key)
            unique.append(name)

    # ترتيب حسب الاستخدام (تنازلياً) ثم أبجدياً كفاصل — كما كان تماماً،
    # لكن بعد استبعاد المثبَّتة مؤقتاً.
    usage = _get_usage_counts()
    pinned = [n for n in unique if _pinned_position(n) is not None]
    others = [n for n in unique if _pinned_position(n) is None]
    others.sort(key=lambda n: (-usage.get(n.strip().lower(), 0), n))
    # ⭐ مستشفيات هذا المترجم المعتادة تتقدّم الترتيب العام
    mine = personal_hospital_ranking(tg_id)
    if mine:
        rank = {k: i for i, k in enumerate(mine)}
        others.sort(key=lambda n: rank.get(n.strip().lower(), len(rank)))

    # إدراج كل مثبَّت في مرتبته المطلوبة — تصاعدياً حتى لا تتزحزح مراتب
    # المثبَّتة اللاحقة بإدراج ما قبلها.
    ordered = list(others)
    for name in sorted(pinned, key=lambda n: _pinned_position(n)):
        idx = max(0, _pinned_position(name) - 1)
        ordered.insert(min(idx, len(ordered)), name)

    logger.info(
        f"✅ Hospitals sorted by usage ({len(ordered)} total, city={city or 'default'})"
        + (f", pinned: {pinned}" if pinned else "")
    )
    return ordered

def _build_hospitals_keyboard(page=0, search_query="", context=None, tg_id=None):
    """بناء لوحة مفاتيح المستشفيات مع بحث"""
    from .selection_search_inline import HOSPITAL_PREFIX, matches
    # ✅ مدينة القسم الحالي — قسم تشناي يعرض مستشفيات تشناي حصراً،
    # والتقارير الاعتيادية تُخفيها.
    _city = context.user_data.get("report_city") if context else None
    tg_id = tg_id or _tg_id(context)
    all_hospitals = get_hospitals_list(_city, tg_id=tg_id)
    mine = personal_hospitals(tg_id)

    if search_query:
        hospitals_list = [h for h in all_hospitals if matches(h, search_query)]
    else:
        hospitals_list = list(all_hospitals)

    total = len(hospitals_list)
    page_items, page, total_pages = paginate(hospitals_list, page, per_page=8)

    if context:
        context.user_data.setdefault("report_tmp", {})["hospitals_list"] = hospitals_list
        context.user_data["report_tmp"]["hospitals_page"] = page
        SelectorContext.save_hospital(context, page=page, search=search_query)

    start_idx = page * 8
    indexed = list(enumerate(page_items))

    def make_btn(item):
        i, name = item
        display = f"🏥 {name}"
        return InlineKeyboardButton(display, callback_data=f"hospital_idx:{start_idx + i}")

    keyboard = smart_rows(
        [{"name": name, "_i": i} for i, name in indexed],
        lambda item: InlineKeyboardButton(
            f"{'⭐' if item['name'].strip().lower() in mine else '🏥'} {item['name']}",
            callback_data=f"hospital_idx:{start_idx + item['_i']}"
        )
    )

    nav_row = pagination_buttons(page, total_pages, "hosp_page")
    if nav_row:
        keyboard.append(nav_row)

    # 🔍 بحث فوري — نفس تجربة «بحث عن مريض» (النتائج تظهر أثناء الكتابة)
    search_row = [InlineKeyboardButton("🔍 بحث عن مستشفى",
                                       switch_inline_query_current_chat=f"{HOSPITAL_PREFIX} ")]
    if search_query:
        search_row.append(InlineKeyboardButton("📋 كل المستشفيات", callback_data="hosp_page:all"))
    keyboard.append(search_row)

    keyboard.append([
        InlineKeyboardButton("🔙 رجوع", callback_data="go_to_patient_selection"),
        InlineKeyboardButton("❌ إلغاء", callback_data="nav:cancel")
    ])

    context_line = f"🔍 نتائج: **{search_query}**" if search_query else ""
    if not search_query and mine:
        context_line = "⭐ = مستشفياتك المعتادة (تظهر أولاً)"
    if search_query and not total:
        context_line += "\n❌ لا نتائج — جرّب كلمة أخرى أو اضغط «📋 كل المستشفيات»"
    text = screen_header(
        icon="🏥", title="اختيار المستشفى",
        step=3, total_steps=6,
        count=total, count_label="مستشفى",
        page=page, total_pages=total_pages,
        context_line=context_line,
    )
    return text, InlineKeyboardMarkup(keyboard), search_query


async def render_hospital_selection(message, context, query=None,
                                    page: int = 0, search: str = ""):
    """عرض شاشة اختيار المستشفى.
    - query  : إذا مُمرَّر يُعدَّل الرسالة الحالية (للرجوع). وإلا ترسل رسالة جديدة.
    - page/search: استعادة السياق المحفوظ عند الرجوع.
    """
    text, keyboard, resolved_search = _build_hospitals_keyboard(
        page, search, context, tg_id=_tg_id(context, message))
    context.user_data.setdefault("report_tmp", {})["hospitals_search"] = resolved_search
    if query:
        try:
            await query.edit_message_text(text, reply_markup=keyboard, parse_mode="Markdown")
            return
        except Exception:
            logger.debug("تم تجاهل استثناء في render_hospital_selection", exc_info=True)
    await message.reply_text(text, reply_markup=keyboard, parse_mode="Markdown")


async def show_hospitals_menu(message, context, page=None, search_query=None, query=None,
                              restore=False):
    """Navigation wrapper - يحدث state ثم يستدعي rendering.
    restore=True: يستعيد السياق المحفوظ (للرجوع).
    restore=False: يبدأ من page=0 (عند الوصول الطبيعي).
    """
    nav_push(context, STATE_SELECT_HOSPITAL)
    context.user_data['_conversation_state'] = STATE_SELECT_HOSPITAL
    if restore:
        ctx = SelectorContext.load_hospital(context)
        _page = ctx.page
        _search = ctx.search
    else:
        _page = page if page is not None else 0
        _search = search_query if search_query is not None else ""
    await render_hospital_selection(message, context, query=query,
                                    page=_page, search=_search)


async def handle_hospital_selection(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """معالج اختيار المستشفى"""
    
    query = update.callback_query
    await query.answer()

    if query.data.startswith("hospital_idx:"):
        hospital_index = int(query.data.split(":", 1)[1])
        hospitals_list = context.user_data.get("report_tmp", {}).get("hospitals_list", [])

        if not hospitals_list:
            # Snapshot wiped (PM2 restart) — re-render so user picks from a fresh list.
            # Do NOT rebuild-and-resolve: resolving a stale index into a rebuilt list is
            # drift injection — the order may have changed since the button was rendered.
            logger.warning(
                "hospitals_list snapshot missing for user %s — re-rendering hospital selection",
                getattr(query.from_user, "id", "?"),
            )
            await query.answer()
            await render_hospital_selection(query.message, context)
            return STATE_SELECT_HOSPITAL

        if 0 <= hospital_index < len(hospitals_list):
            choice = hospitals_list[hospital_index]
            logger.info(f"✅ Selected hospital at index {hospital_index}: {choice}")
        else:
            logger.error(f"❌ Invalid hospital index: {hospital_index}, list length: {len(hospitals_list)}")
            await query.answer("❌ خطأ في اختيار المستشفى. يرجى المحاولة مرة أخرى.", show_alert=True)
            return STATE_SELECT_HOSPITAL
    else:
        choice = query.data.split(":", 1)[1]
        logger.info(f"✅ Selected hospital from callback data: {choice}")

    _apply_hospital_choice(context, choice)

    try:
        await query.edit_message_text(
            f"✅ **تم اختيار المستشفى**\n\n"
            f"🏥 **المستشفى:**\n"
            f"{choice}"
        )
    except Exception as e:
        logger.warning(f"⚠️ Could not edit message, sending new one: {e}")
        await query.message.reply_text(
            f"✅ **تم اختيار المستشفى**\n\n"
            f"🏥 **المستشفى:**\n"
            f"{choice}"
        )
    
    from .department_handlers import show_departments_menu
    await show_departments_menu(query.message, context)
    return STATE_SELECT_DEPARTMENT


async def handle_hospital_page(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """معالج التنقل بين صفحات المستشفيات"""
    query = update.callback_query
    await query.answer()
    arg = query.data.split(":", 1)[1]
    report_tmp = context.user_data.setdefault("report_tmp", {})
    if arg == "all":                      # «📋 كل المستشفيات» ⇒ مسح البحث
        page, search = 0, ""
        report_tmp["hospitals_search"] = ""
    else:
        page = int(arg)
        search = report_tmp.get("hospitals_search", "")
    text, keyboard, search = _build_hospitals_keyboard(
        page, search, context, tg_id=getattr(query.from_user, "id", None))
    await query.edit_message_text(text, reply_markup=keyboard, parse_mode="Markdown")
    return STATE_SELECT_HOSPITAL


def _apply_hospital_choice(context, choice: str) -> None:
    report_tmp = context.user_data.setdefault("report_tmp", {})
    report_tmp["hospital_name"] = choice
    report_tmp.pop("hospitals_search", None)
    report_tmp.pop("hospitals_search_mode", None)
    report_tmp.pop("hospitals_list", None)
    context.user_data['last_valid_state'] = 'department_selection'
    context.user_data['_conversation_state'] = STATE_SELECT_DEPARTMENT


async def handle_hospital_search(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """نص في شاشة المستشفى:
    - «__HOSPITAL_SELECTED__:الاسم» من نتائج 🔍 البحث الفوري ⇒ اختيار مباشر.
    - أي نص آخر ⇒ تصفية القائمة به (البحث بالكتابة المباشرة)."""
    from .selection_search_inline import HOSPITAL_SELECTED
    if not update.message or not update.message.text:
        return STATE_SELECT_HOSPITAL
    text = update.message.text.strip()
    tg_id = getattr(update.effective_user, "id", None)

    if text.startswith(HOSPITAL_SELECTED):
        name = text[len(HOSPITAL_SELECTED):].strip()
        valid = {h.strip().lower(): h for h in
                 get_hospitals_list(context.user_data.get("report_city"), tg_id=tg_id)}
        choice = valid.get(name.lower())
        try:
            await update.message.delete()
        except Exception:
            logger.debug("تم تجاهل استثناء في handle_hospital_search", exc_info=True)
        if not choice:
            await render_hospital_selection(update.message, context)
            return STATE_SELECT_HOSPITAL
        _apply_hospital_choice(context, choice)
        await update.message.reply_text(
            f"✅ **تم اختيار المستشفى**\n\n🏥 **المستشفى:**\n{choice}", parse_mode="Markdown")
        from .department_handlers import show_departments_menu
        await show_departments_menu(update.message, context)
        return STATE_SELECT_DEPARTMENT

    if text.startswith("__"):            # رسالة نظام أخرى (مثل «لا نتائج») — تجاهل
        try:
            await update.message.delete()
        except Exception:
            logger.debug("تم تجاهل استثناء في handle_hospital_search", exc_info=True)
        return STATE_SELECT_HOSPITAL

    report_tmp = context.user_data.setdefault("report_tmp", {})
    report_tmp["hospitals_search"] = text
    report_tmp["hospitals_search_mode"] = False
    kb_text, keyboard, _ = _build_hospitals_keyboard(0, text, context, tg_id=tg_id)
    await update.message.reply_text(kb_text, reply_markup=keyboard, parse_mode="Markdown")
    return STATE_SELECT_HOSPITAL
