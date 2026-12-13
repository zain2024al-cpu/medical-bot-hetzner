"""📢 إعلانات تحديثات تُرسل تلقائياً للمترجمين — مرة واحدة لكل مترجم.

• تُرسل عند إقلاع البوت (بعد النشر) لكل مترجم معتمد ونشط وغير موقوف، ممن
  لديه قسم «تقارير» (user_reports) أو «تقارير تشناي»، وليس أدمناً.
• كل إرسال ناجح يُسجَّل في جدول sent_announcements (key + tg_user_id)، فإعادة
  التشغيل لا تُكرِّر الرسالة، ومن فشل إرساله (حظر البوت/خطأ مؤقت) يُعاد له
  عند الإقلاع التالي.
• لإعلان جديد: أضِف عنصراً جديداً بمفتاح جديد إلى ANNOUNCEMENTS.
"""
from __future__ import annotations

import asyncio
import logging

logger = logging.getLogger(__name__)

TRANSLATOR_MODULES = {"user_reports", "chennai_reports"}

ANNOUNCEMENTS: list[tuple[str, str]] = [
    ("2026-12-updates", (
        "📢 إشعار رسمي — تحديثات بوت المترجمين\n"
        "\n"
        "الزملاء المترجمون، تحية طيبة،\n"
        "نحيطكم علماً بإضافة التحديثات التالية، ونأمل منكم الالتزام بها والعمل بموجبها.\n"
        "\n"
        "🔄 أولاً: تحديث البوت\n"
        "يُرجى الضغط على زر «🚀 ابدأ» الموجود في قائمتكم لتظهر لكم الأزرار الجديدة.\n"
        "\n"
        "1️⃣ البحث في المستشفيات والأقسام\n"
        "📍 المكان: «📝 إضافة تقرير جديد» ← خطوة اختيار المستشفى أو القسم.\n"
        "• اضغط «🔍 بحث عن مستشفى» أو «🔍 بحث عن قسم» واكتب جزءاً من الاسم.\n"
        "• تظهر لكل مترجم المستشفيات التي يختارها باستمرار في أعلى القائمة ⭐.\n"
        "\n"
        "2️⃣ الجلسات\n"
        "📍 المكان: «📝 إضافة تقرير جديد» ← نوع الإجراء ← «💉 الجلسات».\n"
        "• أُضيفت تحسينات وإضافات جديدة على تسجيل الجلسات وخطط العلاج.\n"
        "\n"
        "3️⃣ المواعيد\n"
        "📍 المكان: «📝 إضافة تقرير جديد» ← نوع الإجراء ← «📅 المواعيد».\n"
        "ويحتوي على خيارين:\n"
        "• «تأجيل موعد»: مع تحديد سبب التأجيل (الطبيب غير موجود / المريض لم ينزل أو لم يتجاوب / تأخير من المترجم).\n"
        "• «حجز موعد»: لتسجيل موعد جديد للمريض.\n"
        "\n"
        "4️⃣ الدوام (التزام يومي)\n"
        "📍 المكان: زر «🗓️ الدوام» في القائمة الرئيسية، ويظهر بعد تحديث البوت.\n"
        "• من نزل الدوام ورفع تقاريره: لا يحتاج إلى استخدامه، إذ يُسجَّل يومه عملاً تلقائياً.\n"
        "• في حال الطوارئ (عدم النزول للمستشفى لعدم وجود مرضى): اضغط «🚑 اليوم طوارئ» قبل نهاية الدوام.\n"
        "• لطلب إجازة: اضغط «🌴 طلب إجازة» وحدِّد الأيام والسبب، مع إرفاق ما يثبت ذلك إن وُجد، ويُرسَل الطلب إلى الإدارة للاعتماد.\n"
        "• في العطل الرسمية: اضغط «🚑 اليوم طوارئ».\n"
        "• يوم الأحد عطلة أسبوعية.\n"
        "\n"
        "⚠️ اليوم الذي لا يُسجَّل فيه تقرير أو طوارئ أو إجازة معتمدة يُحتسب غياباً، "
        "ويظهر في التقييم الشهري والسنوي.\n"
        "\n"
        "شاكرين لكم تعاونكم والتزامكم.\n"
        "الإدارة"
    )),
]


def _recipients() -> list[int]:
    from bot.shared_auth import is_admin
    from core.access.access_service import get_user_modules
    from db.models import User
    from db.session import SessionLocal
    with SessionLocal() as s:
        rows = (s.query(User.tg_user_id)
                .filter(User.tg_user_id.isnot(None), User.is_approved.is_(True),
                        User.is_active.isnot(False), User.is_suspended.isnot(True))
                .all())
    out = []
    for (uid,) in rows:
        if is_admin(uid):
            continue
        try:
            if TRANSLATOR_MODULES & set(get_user_modules(uid)):
                out.append(uid)
        except Exception:
            logger.debug("announcements: modules lookup failed", exc_info=True)
    return out


def _already_sent(key: str) -> set[int]:
    from db.models import SentAnnouncement
    from db.session import SessionLocal
    with SessionLocal() as s:
        return {u for (u,) in s.query(SentAnnouncement.tg_user_id).filter_by(key=key).all()}


def _mark_sent(key: str, uid: int) -> None:
    from db.models import SentAnnouncement
    from db.session import SessionLocal
    with SessionLocal() as s:
        s.add(SentAnnouncement(key=key, tg_user_id=uid))
        try:
            s.commit()
        except Exception:
            s.rollback()


async def send_pending_announcements(bot, delay: float = 0.1) -> dict[str, int]:
    """يرسل كل إعلان لم يصل بعدُ لكل مترجم. يُرجع عدد المُرسَل لكل مفتاح."""
    result: dict[str, int] = {}
    recipients = _recipients()
    for key, text in ANNOUNCEMENTS:
        done = _already_sent(key)
        sent = 0
        for uid in recipients:
            if uid in done:
                continue
            try:
                await bot.send_message(uid, text)
                _mark_sent(key, uid)
                sent += 1
            except Exception as exc:
                logger.warning(f"[announcements] {key} → {uid} failed: {exc}")
            if delay:
                await asyncio.sleep(delay)
        result[key] = sent
        if sent:
            logger.info(f"📢 announcement {key}: sent to {sent} translators")
    return result
