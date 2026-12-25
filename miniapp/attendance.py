"""🗓️ بطاقة الدوام: حضور / غياب / طوارئ / طلب إجازة.

لا منطق دوام هنا: كل القواعد في services/translator_attendance.py، وهي نفسها
التي تستعملها شاشات المحادثة ولوحة الأدمن.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta

from miniapp.forms import FormError
from services import translator_attendance as ta

logger = logging.getLogger(__name__)

KINDS = ("present", "absent", "emergency")
_REFUSED = {
    "has_reports": "رفعت تقريراً اليوم، فلا يُسجَّل غياب ولا طوارئ. يمكنك تسجيل الحضور",
    "has_leave": "اليوم إجازة معتمدة",
    "is_absent": "اليوم مسجّل غياباً من الإدارة. للاستفسار تواصل مع الإدارة",
    "off_day": "اليوم عطلة رسمية، ولا يُسجَّل فيه غياب",
    "not_allowed": "يمكن التسجيل لليوم فقط",
}


def _limits():
    from bot.handlers.user.user_attendance import _LEAVE_AHEAD, _LEAVE_BACKDATE
    t = ta.today_ist()
    return t - timedelta(days=_LEAVE_BACKDATE), t + timedelta(days=_LEAVE_AHEAD)


def state(tg_id: int) -> dict:
    """حالة اليوم. kind: present|absent|emergency|leave|work|None، وlocked ⇒ لا يغيّرها المترجم.
    مع وجود تقارير يبقى «حضور» وحده متاحاً، فتكون kind إما present أو None (وreports > 0)."""
    today = ta.today_ist()
    reports = ta.reports_count_on(tg_id, today)
    kind, by_self, at = ta.recorded_mark(tg_id, today)
    locked = kind == "leave" or (kind == "absent" and not by_self)
    if reports:
        kind = "work" if locked else "present" if kind == "present" else None
    lo, hi = _limits()
    return {"name": ta.ensure_linked_name(tg_id), "day": today.isoformat(), "day_label": ta.day_label(today),
            "off": ta.is_off_day(today),            # عطلة أسبوعية: التسجيل لمن نزل يغطي فقط
            "kind": kind, "reports": reports, "at": at.strftime("%H:%M") if at and kind else None,
            "locked": locked,
            "leave": {"min": lo.isoformat(), "max": hi.isoformat(), "max_days": ta.MAX_LEAVE_DAYS,
                      "max_files": ta.MAX_LEAVE_ATTACHMENTS,
                      "file_kinds": [{"key": k, "label": v} for k, v in ta.LEAVE_ATTACHMENT_KINDS.items()]}}


async def mark(bot, tg_id: int, payload: dict) -> dict:
    """يسجّل اليوم أو يلغي تسجيله (on=false). يعيد الحالة الجديدة."""
    kind, today = payload.get("kind"), ta.today_ist()
    if kind not in KINDS:
        raise FormError("اختيار غير معروف")
    if payload.get("day") != today.isoformat():         # بقيت البطاقة مفتوحة بعد منتصف الليل
        raise FormError("بدأ يوم جديد، أعد فتح البطاقة")
    name = ta.ensure_linked_name(tg_id)
    before = ta.recorded_mark(tg_id, today)[0]
    if payload.get("on") is False:
        ta.clear_day_mark(tg_id, today, kind)
    else:
        res = ta.set_day_mark(tg_id, name, today, kind)
        if res != "ok":
            raise FormError(_REFUSED.get(res, "تعذّر التسجيل"))
    after = ta.recorded_mark(tg_id, today)[0]
    if before != after:                                 # ضغطة مكرّرة ⇒ لا إشعار ثانٍ
        from bot.handlers.admin.admin_attendance import notify_admins_day_status
        await notify_admins_day_status(bot, name, today, before, after)
    return {"ok": True, "state": state(tg_id)}


async def request_leave(bot, tg_id: int, payload: dict) -> dict:
    from miniapp.submit import take_uploads
    try:
        start = date.fromisoformat(str(payload.get("start") or ""))
    except ValueError:
        raise FormError("اختر تاريخ بداية الإجازة")
    lo, hi = _limits()
    if not lo <= start <= hi:
        raise FormError(f"تاريخ البداية يكون بين {lo:%d-%m-%Y} و{hi:%d-%m-%Y}")
    raw = str(payload.get("days") or "")
    if not (raw.isascii() and raw.isdecimal()) or not 1 <= int(raw) <= ta.MAX_LEAVE_DAYS:
        raise FormError(f"عدد الأيام من 1 إلى {ta.MAX_LEAVE_DAYS}")
    days = int(raw)
    reason = str(payload.get("reason") or "").strip()
    if len(reason) < 3:
        raise FormError("اكتب سبب الإجازة")
    raw_files = payload.get("files") or []               # [{"id": file_id, "kind": exam|permission|other}]
    if not isinstance(raw_files, list) or any(
            not isinstance(f, dict) or f.get("kind") not in ta.LEAVE_ATTACHMENT_KINDS for f in raw_files):
        raise FormError("نوع المرفق غير معروف")
    wanted = {str(f.get("id")): f["kind"] for f in raw_files}
    files = take_uploads(tg_id, wanted)
    if len(files) != len(wanted):
        raise FormError("انتهت صلاحية أحد المرفقات، احذفه وأرفقه من جديد")
    if len(files) > ta.MAX_LEAVE_ATTACHMENTS or any(f["type"] == "video" for f in files):
        raise FormError(f"المرفقات صور أو ملفات فقط، وبحد أقصى {ta.MAX_LEAVE_ATTACHMENTS}")
    clash = ta.overlapping_request(tg_id, start, start + timedelta(days=days - 1))
    if clash:
        status = {"pending": "بانتظار الإدارة", "approved": "معتمد"}[clash["status"]]
        raise FormError(f"لديك طلب إجازة سابق ({status}) في هذه الأيام")
    rid = ta.create_leave_request(
        tg_id, ta.ensure_linked_name(tg_id), start, days, reason,
        attachments=[{"t": "photo" if f["type"] == "photo" else "doc", "id": f["file_id"],
                      "k": wanted[f["file_id"]]} for f in files])
    from bot.handlers.admin.admin_attendance import notify_admins_new_request
    sent = await notify_admins_new_request(bot, rid)
    return {"ok": True, "id": rid, "notified": bool(sent)}
