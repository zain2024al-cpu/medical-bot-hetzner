# core/markdown_safety_net.py
# 🛟 شبكة أمان لرسائل Markdown — رسالة برموز غير مُغلقة تُرسَل بلا تنسيق بدل أن تضيع.
#
# ⚠️ لماذا مركزياً لا في كل شاشة: فحص 2026-12-11 وجد **132 موضعاً** في شاشات
# الأدمن وحدها تُدخِل نصاً متغيّراً (أسماء مرضى/مترجمين/مستشفيات، `str(e)`،
# أسماء جداول وصلاحيات) **خاماً** في رسالة parse_mode="Markdown" (الإصدار
# القديم). أي `_` أو `*` أو `` ` `` أو `[` غير مُغلق ⇒ تيليجرام يرفض الرسالة كلها
# بـ"Can't parse entities"، والمعالِج غالباً بلا try ⇒ الأدمن لا يرى شيئاً
# والشاشة "معلّقة". هكذا فشل دمج «هاشم» (السجل ١٥٧) خمس مرات بلا أي رسالة.
# رسائل الخطأ (`str(e)`) هي الأسوأ: نصوص الأخطاء التقنية مليئة بـ`_`، فيضيع
# الخطأ نفسه الذي كان سيشرح المشكلة.
#
# الإصلاح الموضعي يبقى الأصح (التهريب بـescape_markdown — انظر `_md` في
# admin_users_management.py)، وهذه الشبكة لا تُغني عنه: النص يصل **بلا
# تنسيق**. لكنها تضمن أن لا تضيع رسالة لأي من المواضع الـ132 ولا لما يُضاف لاحقاً.
#
# الآلية: تغليف `ExtBot._do_post` (أدنى نقطة يمرّ بها كل إرسال/تعديل). عند
# BadRequest "can't parse entities" **و** وجود parse_mode في الطلب: يُعاد الطلب
# مرة واحدة بلا parse_mode، بعد إزالة رموز التنسيق الشائعة (** و* و`) من النص
# — الشرطة السفلية تُترَك لأنها جزء من الأسماء نفسها. أي خطأ آخر يمرّ كما هو.

import logging

from telegram.error import BadRequest

logger = logging.getLogger(__name__)

_INSTALLED_ATTR = "_md_safety_net_installed"
_TEXT_KEYS = ("text", "caption")


def _strip_markup(value):
    if not isinstance(value, str):
        return value
    return value.replace("**", "").replace("*", "").replace("`", "")


def plain_retry_payload(data: dict) -> dict | None:
    """نسخة الطلب بلا تنسيق — أو None إن لم يكن فيه parse_mode أصلاً."""
    if not data or not data.get("parse_mode"):
        return None
    out = {k: v for k, v in data.items() if k not in ("parse_mode", "entities", "caption_entities")}
    for k in _TEXT_KEYS:
        if k in out:
            out[k] = _strip_markup(out[k])
    return out


def install() -> bool:
    """يُركَّب مرة واحدة على مستوى الصنف. يُرجِع True إن رُكِّب الآن."""
    from telegram.ext import ExtBot

    if getattr(ExtBot, _INSTALLED_ATTR, False):
        return False
    original = ExtBot._do_post

    async def _do_post(self, endpoint, data, *args, **kwargs):
        try:
            return await original(self, endpoint, data, *args, **kwargs)
        except BadRequest as exc:
            if "can't parse entities" not in str(exc).lower():
                raise
            retry = plain_retry_payload(data)
            if retry is None:
                raise
            logger.warning(
                "🛟 [md-net] %s رُفض تنسيقه (%s) — أُعيد إرساله بلا تنسيق. "
                "أصلِح المصدر بتهريب النص المتغيّر (escape_markdown).", endpoint, exc)
            return await original(self, endpoint, retry, *args, **kwargs)

    ExtBot._do_post = _do_post
    setattr(ExtBot, _INSTALLED_ATTR, True)
    logger.info("🛟 [md-net] شبكة أمان Markdown مُركَّبة")
    return True
