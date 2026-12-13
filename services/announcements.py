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
        "📢 تحديثات جديدة في بوت المترجمين\n"
        "\n"
        "⚠️ مطلوب من الجميع: اضغطوا /start الآن لتحديث الأزرار.\n"
        "\n"
        "1️⃣ 🔍 البحث في المستشفيات والأقسام\n"
        "عند اختيار المستشفى أو القسم اضغط «🔍 بحث» واكتب جزءاً من الاسم. "
        "والمستشفيات التي تختارها باستمرار تظهر لك أولاً ⭐.\n"
        "\n"
        "2️⃣ 💉 الجلسات\n"
        "إضافات جديدة على زر الجلسات وخطط العلاج.\n"
        "\n"
        "3️⃣ 📅 المواعيد\n"
        "«تأجيل موعد» أصبح داخل زر «📅 المواعيد» مع خيار جديد «حجز موعد». "
        "وعند التأجيل اختر السبب: الطبيب غير موجود / المريض لم ينزل أو لم يتجاوب / تأخير من المترجم.\n"
        "\n"
        "4️⃣ 🗓️ الدوام — التزام يومي\n"
        "كل يوم عمل (ما عدا الأحد) يجب أن يكون لك واحد من:\n"
        "✅ تقرير مرفوع، أو\n"
        "🚑 «اليوم طوارئ» من زر «🗓️ الدوام» إذا لم تنزل المستشفى لعدم وجود مرضى، أو\n"
        "🌴 إجازة معتمدة — اطلبها من زر «🗓️ الدوام» مع إرفاق ما يثبت السبب.\n"
        "اليوم الذي لا يُسجَّل فيه شيء يُحسب غياباً، ويظهر في التقييم الشهري والسنوي.\n"
        "في العطل الرسمية اضغط «🚑 اليوم طوارئ».\n"
        "\n"
        "الالتزام بهذه التعليمات والعمل بها إلزامي. شكراً لكم 🌹"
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
