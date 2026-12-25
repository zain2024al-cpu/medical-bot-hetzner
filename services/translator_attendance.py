"""🗓️ دوام المترجمين اليومي — مصدر الحقيقة الوحيد لأيام العمل/الطوارئ/الإجازة/الغياب.

حالات اليوم لكل مترجم:
  ✅ عمل     — أنزل تقريراً واحداً على الأقل ذلك اليوم (تُستنتج تلقائياً، لا زر).
  🟢 حضور    — نزل الدوام وسجّل حضوره ولم يُنزل تقريراً بعد. للعلم فقط: لا يغني عن التقرير
              في التقييم (يوم مضى بحضور بلا تقرير يبقى غياباً فيه).
  🚑 طوارئ   — لم ينزل المستشفيات لعدم وجود مرضى، وبقي جاهزاً للطوارئ (يسجّلها بنفسه).
  🌴 إجازة   — بطلب مسبَّب يعتمده الأدمن.
  ❌ غياب    — يوم عمل بلا تقرير ولا طوارئ ولا إجازة معتمدة (يُحسب تلقائياً).
  💤 عطلة    — يوم العطلة الأسبوعية (لا يُحسب غياباً).

الأولوية عند التداخل: عمل > إجازة > طوارئ (من أنزل تقريراً يوم إجازته فقد عمل).
"""
from __future__ import annotations

import logging
import os
import re
from datetime import date, datetime, timedelta

logger = logging.getLogger(__name__)

# العطلة الأسبوعية الرسمية — Monday=0 … Sunday=6. الافتراضي: **الأحد** (طلب الإدارة).
#   • من ينزل يوم الأحد يغطي ⇒ تقريره يُحسب «عمل» عادياً (والطوارئ تُحسب أيضاً).
#   • الأحد بلا شيء ⇒ «عطلة» لا غياب.
#   • باقي الأيام: المترجم ملزم بتقرير أو طوارئ أو إجازة، وإلا يُقيَّد غياباً.
#   • العطل الرسمية الحكومية (غير الأحد): يضغط المترجم «🚑 اليوم طوارئ».
# تُغيَّر من config.env:  ATTENDANCE_OFF_DAYS=sun   أو  fri   أو  fri,sun   أو  none
_DAY_KEYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}


def weekly_off_days() -> set[int]:
    raw = (os.getenv("ATTENDANCE_OFF_DAYS") or "sun").strip().lower()
    if raw in ("", "none", "0"):
        return set()
    return {_DAY_KEYS[k.strip()[:3]] for k in raw.split(",") if k.strip()[:3] in _DAY_KEYS}


def is_off_day(day: date) -> bool:
    return day.weekday() in weekly_off_days()


def cover_label() -> str:
    """اسم عدّاد من عمل في يوم العطلة: «تغطية الأحد»، أو العام إن غُيّرت العطلة."""
    return "تغطية الأحد" if weekly_off_days() == {6} else "تغطية العطلة"


EMERGENCY_BACKDATE_DAYS = 1          # اليوم + أمس فقط
MAX_LEAVE_DAYS = 30

KIND_ICON = {"work": "✅", "present": "🟢", "emergency": "🚑", "leave": "🌴", "absent": "❌", "off": "💤", "none": "⏳"}
KIND_LABEL = {"work": "عمل", "present": "حضور بلا تقرير", "emergency": "طوارئ فقط", "leave": "إجازة", "absent": "غياب",
              "off": "عطلة أسبوعية", "none": "لم تُسجَّل بعد"}
STATUS_LABEL = {"pending": "⏳ بانتظار الأدمن", "approved": "✅ معتمدة",
                "rejected": "❌ مرفوضة", "cancelled": "↩️ ملغاة"}

_AR_DAYS = ["الإثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]


def today_ist() -> date:
    return (datetime.utcnow() + timedelta(hours=5, minutes=30)).date()


def day_name(d: date) -> str:
    return _AR_DAYS[d.weekday()]


def day_label(d: date) -> str:
    return f"{_AR_DAYS[d.weekday()]} {d.strftime('%d-%m-%Y')}"


def normalize_name(name: str) -> str:
    t = (name or "").strip().lower()
    t = t.translate(str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ة": "ه", "ى": "ي"}))
    return re.sub(r"\s+", " ", t)


def _SL():
    from db.session import SessionLocal
    return SessionLocal


def _report_day(rdate, created) -> date | None:
    if rdate:
        return rdate.date() if isinstance(rdate, datetime) else rdate
    if created:
        return (created + timedelta(hours=5, minutes=30)).date()
    return None


# ── ربط الحساب بالاسم ──────────────────────────────────────────────────────────

def linked_name(tg_id: int) -> str | None:
    from db.models import TranslatorAttendanceLink
    with _SL()() as s:
        row = s.get(TranslatorAttendanceLink, tg_id)
        return row.translator_name if row else None


def set_linked_name(tg_id: int, name: str) -> None:
    from db.models import TranslatorAttendanceLink, TranslatorDayStatus, TranslatorLeaveRequest
    with _SL()() as s:
        row = s.get(TranslatorAttendanceLink, tg_id)
        if row:
            row.translator_name = name
        else:
            s.add(TranslatorAttendanceLink(tg_user_id=tg_id, translator_name=name))
        # تصحيح الاسم يسري على سجلاته السابقة أيضاً (حتى يطابق التقييم)
        s.query(TranslatorDayStatus).filter_by(tg_user_id=tg_id).update({"translator_name": name})
        s.query(TranslatorLeaveRequest).filter_by(tg_user_id=tg_id).update({"translator_name": name})
        s.commit()


def suggested_names(tg_id: int, limit: int = 3) -> list[str]:
    """أكثر أسماء مترجمين استعملها هذا الحساب في تقاريره (غالباً اسمه هو)."""
    from sqlalchemy import func
    from db.models import Report
    with _SL()() as s:
        rows = (s.query(Report.translator_name, func.count(Report.id))
                .filter(Report.submitted_by_user_id == tg_id,
                        Report.translator_name.isnot(None), Report.translator_name != "")
                .group_by(Report.translator_name)
                .order_by(func.count(Report.id).desc()).limit(limit).all())
    return [r[0] for r in rows]


def auto_name(tg_id: int) -> str:
    """اسم المترجم بلا سؤاله: سجلّ دليل المترجمين بنفس معرّف تيليجرام ⇐
    أكثر اسم استعمله في تقاريره ⇐ اسمه في حسابه."""
    from db.models import TranslatorDirectory, User
    with _SL()() as s:
        d = s.get(TranslatorDirectory, tg_id)
        if d and (d.name or "").strip():
            return d.name.strip()
    sug = suggested_names(tg_id, limit=1)
    if sug:
        return sug[0].strip()
    with _SL()() as s:
        u = s.query(User).filter_by(tg_user_id=tg_id).first()
        if u and (u.full_name or "").strip():
            return u.full_name.strip()
    return str(tg_id)


def ensure_linked_name(tg_id: int) -> str:
    """يربط الاسم تلقائياً أول مرة (لا شاشة «حدّد اسمك»)."""
    name = linked_name(tg_id)
    if not name:
        name = auto_name(tg_id)
        set_linked_name(tg_id, name)
    return name


def directory_names() -> list[str]:
    from db.models import TranslatorDirectory
    with _SL()() as s:
        names = [r.name.strip() for r in s.query(TranslatorDirectory).all() if (r.name or "").strip()]
    return sorted(set(names))


# ── حالة يوم ───────────────────────────────────────────────────────────────────

def reports_count_on(tg_id: int, day: date) -> int:
    from db.models import Report
    lo = datetime.combine(day - timedelta(days=1), datetime.min.time())
    hi = datetime.combine(day + timedelta(days=2), datetime.min.time())
    with _SL()() as s:
        rows = (s.query(Report.report_date, Report.created_at)
                .filter(Report.submitted_by_user_id == tg_id,
                        ((Report.report_date >= lo) & (Report.report_date < hi))
                        | ((Report.report_date.is_(None)) & (Report.created_at >= lo)
                           & (Report.created_at < hi)))
                .all())
    return sum(1 for r, c in rows if _report_day(r, c) == day)


def recorded_kind(tg_id: int, day: date) -> str | None:
    from db.models import TranslatorDayStatus
    with _SL()() as s:
        row = s.query(TranslatorDayStatus).filter_by(tg_user_id=tg_id, day=day).first()
        return row.kind if row else None


def recorded_mark(tg_id: int, day: date) -> tuple[str | None, bool, datetime | None]:
    """(الحالة المسجّلة، هل سجّلها المترجم بنفسه، وقت تسجيلها بتوقيت الهند)."""
    from db.models import TranslatorDayStatus
    with _SL()() as s:
        row = s.query(TranslatorDayStatus).filter_by(tg_user_id=tg_id, day=day).first()
        if not row:
            return None, False, None
        at = row.created_at + timedelta(hours=5, minutes=30) if row.created_at else None
        return row.kind, bool(row.by_self), at


def day_status(tg_id: int, day: date) -> str:
    """work | present | leave | emergency | off | none (اليوم/المستقبل) | absent (يوم مضى)."""
    if reports_count_on(tg_id, day):
        return "work"
    kind = recorded_kind(tg_id, day)
    if kind:
        return kind
    if day.weekday() in weekly_off_days():
        return "off"
    return "absent" if day < today_ist() else "none"


def can_mark_emergency(day: date) -> bool:
    t = today_ist()
    return t - timedelta(days=EMERGENCY_BACKDATE_DAYS) <= day <= t


def set_day_mark(tg_id: int, name: str | None, day: date, kind: str) -> str:
    """يسجّل المترجم يومه بنفسه: present | emergency | absent، والتبديل بينها مسموح.
    ok | has_reports | has_leave | not_allowed | is_absent (غياب سجّلته الإدارة)
    | off_day (لا غياب في العطلة الأسبوعية)."""
    from db.models import TranslatorDayStatus
    assert kind in ("present", "emergency", "absent")
    if not can_mark_emergency(day):
        return "not_allowed"
    if kind == "absent" and is_off_day(day):
        return "off_day"
    # «حضور» مسموح مع التقارير (إشعار للإدارة، واليوم يبقى «عمل»)؛ الغياب والطوارئ يناقضانها
    if kind != "present" and reports_count_on(tg_id, day):
        return "has_reports"
    with _SL()() as s:
        row = s.query(TranslatorDayStatus).filter_by(tg_user_id=tg_id, day=day).first()
        if row and row.kind == "leave":
            return "has_leave"
        if row and row.kind == "absent" and not row.by_self:
            return "is_absent"          # غياب سجّلته الإدارة — لا يغيّره المترجم
        if row:
            if row.kind != kind:
                row.created_at = datetime.utcnow()
            row.kind, row.by_self = kind, 1
        else:
            s.add(TranslatorDayStatus(tg_user_id=tg_id, translator_name=name, day=day, kind=kind, by_self=1))
        s.commit()
    return "ok"


def set_emergency(tg_id: int, name: str | None, day: date) -> str:
    return set_day_mark(tg_id, name, day, "emergency")


def set_absent(tg_id: int, name: str | None, day: date) -> str:
    return set_day_mark(tg_id, name, day, "absent")


def clear_day_mark(tg_id: int, day: date, kind: str) -> bool:
    from db.models import TranslatorDayStatus
    if not can_mark_emergency(day):
        return False
    with _SL()() as s:
        q = s.query(TranslatorDayStatus).filter_by(tg_user_id=tg_id, day=day, kind=kind)
        if kind == "absent":                # غياب الإدارة لا يلغيه المترجم
            q = q.filter_by(by_self=1)
        n = q.delete()
        s.commit()
    return bool(n)


ADMIN_ABSENCE_MAX_DAYS = 30


def admin_set_absent(tg_id: int, name: str | None, day: date) -> str:
    """❌ الغياب يسجّله الأدمن فقط (يطغى على «طوارئ» المترجم).
    ok | has_reports | has_leave | not_allowed"""
    from db.models import TranslatorDayStatus
    today = today_ist()
    if day > today or (today - day).days > ADMIN_ABSENCE_MAX_DAYS:
        return "not_allowed"
    if reports_count_on(tg_id, day):
        return "has_reports"
    with _SL()() as s:
        row = s.query(TranslatorDayStatus).filter_by(tg_user_id=tg_id, day=day).first()
        if row and row.kind == "leave":
            return "has_leave"
        if row:
            row.kind, row.by_self = "absent", None
        else:
            s.add(TranslatorDayStatus(tg_user_id=tg_id, translator_name=name or linked_name(tg_id),
                                      day=day, kind="absent"))
        s.commit()
    return "ok"


def admin_clear_absent(tg_id: int, day: date) -> bool:
    from db.models import TranslatorDayStatus
    with _SL()() as s:
        n = s.query(TranslatorDayStatus).filter_by(tg_user_id=tg_id, day=day, kind="absent").delete()
        s.commit()
    return bool(n)


def clear_emergency(tg_id: int, day: date) -> bool:
    return clear_day_mark(tg_id, day, "emergency")


# ── الإجازات ───────────────────────────────────────────────────────────────────

MAX_LEAVE_ATTACHMENTS = 5
# أنواع مرفقات الإجازة في بطاقة الدوام (المفتاح يُحفظ في "k")
LEAVE_ATTACHMENT_KINDS = {"exam": "جدول الاختبارات", "permission": "ورقة الإذن", "other": "مرفق آخر"}


def create_leave_request(tg_id: int, name: str | None, start: date, days: int, reason: str,
                         attachments: list[dict] | None = None) -> int:
    """attachments: [{"t": "photo"|"doc", "id": telegram_file_id, "k": نوع من LEAVE_ATTACHMENT_KINDS (اختياري)}]"""
    import json
    from db.models import TranslatorLeaveRequest
    days = max(1, min(int(days), MAX_LEAVE_DAYS))
    att = [a for a in (attachments or []) if a.get("id")][:MAX_LEAVE_ATTACHMENTS]
    with _SL()() as s:
        req = TranslatorLeaveRequest(tg_user_id=tg_id, translator_name=name, start_day=start,
                                     end_day=start + timedelta(days=days - 1),
                                     reason=(reason or "").strip()[:1000],
                                     attachments=json.dumps(att) if att else None)
        s.add(req)
        s.commit()
        return req.id


def overlapping_request(tg_id: int, start: date, end: date):
    """طلب قائم (معلّق/معتمد) يتداخل مع الفترة — لمنع الطلبات المكرّرة."""
    from db.models import TranslatorLeaveRequest
    with _SL()() as s:
        r = (s.query(TranslatorLeaveRequest)
             .filter(TranslatorLeaveRequest.tg_user_id == tg_id,
                     TranslatorLeaveRequest.status.in_(("pending", "approved")),
                     TranslatorLeaveRequest.start_day <= end,
                     TranslatorLeaveRequest.end_day >= start).first())
        return _req_dict(r) if r else None


def _att_list(r) -> list[dict]:
    import json
    try:
        return json.loads(getattr(r, "attachments", None) or "[]")
    except Exception:
        return []


def _req_dict(r) -> dict:
    return {"id": r.id, "tg_user_id": r.tg_user_id, "name": r.translator_name,
            "start": r.start_day, "end": r.end_day, "days": (r.end_day - r.start_day).days + 1,
            "reason": r.reason or "", "status": r.status, "attachments": _att_list(r), "decided_by_name": r.decided_by_name,
            "created_at": r.created_at}


def get_request(req_id: int) -> dict | None:
    from db.models import TranslatorLeaveRequest
    with _SL()() as s:
        r = s.get(TranslatorLeaveRequest, req_id)
        return _req_dict(r) if r else None


def my_requests(tg_id: int, limit: int = 8) -> list[dict]:
    from db.models import TranslatorLeaveRequest
    with _SL()() as s:
        rows = (s.query(TranslatorLeaveRequest).filter_by(tg_user_id=tg_id)
                .order_by(TranslatorLeaveRequest.id.desc()).limit(limit).all())
        return [_req_dict(r) for r in rows]


def pending_requests() -> list[dict]:
    from db.models import TranslatorLeaveRequest
    with _SL()() as s:
        rows = (s.query(TranslatorLeaveRequest).filter_by(status="pending")
                .order_by(TranslatorLeaveRequest.start_day, TranslatorLeaveRequest.id).all())
        return [_req_dict(r) for r in rows]


def decide_request(req_id: int, approve: bool, admin_id: int, admin_name: str) -> dict | None:
    """يعتمد/يرفض طلباً معلّقاً. الاعتماد يسجّل كل أيام الفترة إجازة.
    يعيد الطلب بعد القرار، أو None إن لم يعد معلّقاً (قرّر أدمن آخر سابقاً)."""
    from db.models import TranslatorDayStatus, TranslatorLeaveRequest
    with _SL()() as s:
        r = s.get(TranslatorLeaveRequest, req_id)
        if not r or r.status != "pending":
            return None
        r.status = "approved" if approve else "rejected"
        r.decided_by, r.decided_by_name, r.decided_at = admin_id, admin_name, datetime.utcnow()
        if approve:
            d = r.start_day
            while d <= r.end_day:
                row = s.query(TranslatorDayStatus).filter_by(tg_user_id=r.tg_user_id, day=d).first()
                if row:                       # الإجازة المعتمدة تتقدّم على «طوارئ»
                    row.kind, row.leave_request_id, row.by_self = "leave", r.id, None
                else:
                    s.add(TranslatorDayStatus(tg_user_id=r.tg_user_id, translator_name=r.translator_name,
                                              day=d, kind="leave", leave_request_id=r.id))
                d += timedelta(days=1)
        s.commit()
        return _req_dict(r)


def cancel_request(req_id: int, tg_id: int) -> bool:
    """المترجم يسحب طلبه المعلّق فقط."""
    from db.models import TranslatorLeaveRequest
    with _SL()() as s:
        r = s.get(TranslatorLeaveRequest, req_id)
        if not r or r.tg_user_id != tg_id or r.status != "pending":
            return False
        r.status = "cancelled"
        s.commit()
        return True


def revoke_approved(req_id: int, admin_id: int, admin_name: str) -> bool:
    """الأدمن يلغي إجازة معتمدة (مثلاً عاد المترجم مبكراً) ⇒ تُحذف أيامها."""
    from db.models import TranslatorDayStatus, TranslatorLeaveRequest
    with _SL()() as s:
        r = s.get(TranslatorLeaveRequest, req_id)
        if not r or r.status != "approved":
            return False
        s.query(TranslatorDayStatus).filter_by(leave_request_id=r.id, kind="leave").delete()
        r.status, r.decided_by, r.decided_by_name, r.decided_at = "cancelled", admin_id, admin_name, datetime.utcnow()
        s.commit()
        return True


# ── ملخص فترة (للمترجم وللتقييم) ───────────────────────────────────────────────

def _work_days_by_name(s, start: date, end: date) -> dict[str, set]:
    from db.models import Report
    lo = datetime.combine(start - timedelta(days=1), datetime.min.time())
    hi = datetime.combine(end + timedelta(days=2), datetime.min.time())
    rows = (s.query(Report.translator_name, Report.report_date, Report.created_at)
            .filter(((Report.report_date >= lo) & (Report.report_date < hi))
                    | ((Report.report_date.is_(None)) & (Report.created_at >= lo) & (Report.created_at < hi)))
            .all())
    out: dict[str, set] = {}
    for name, r, c in rows:
        d = _report_day(r, c)
        if name and d and start <= d <= end:
            out.setdefault(normalize_name(name), set()).add(d)
    return out


def _first_activity_by_name(s) -> dict[str, date]:
    from sqlalchemy import func
    from db.models import Report, TranslatorDayStatus
    first: dict[str, date] = {}
    for name, r, c in (s.query(Report.translator_name, func.min(Report.report_date), func.min(Report.created_at))
                       .group_by(Report.translator_name).all()):
        d = _report_day(r, c)
        if name and d:
            first[normalize_name(name)] = d
    for name, d in (s.query(TranslatorDayStatus.translator_name, func.min(TranslatorDayStatus.day))
                    .group_by(TranslatorDayStatus.translator_name).all()):
        if name and d:
            k = normalize_name(name)
            first[k] = min(first.get(k, d), d)
    return first


def summarize(start: date, end: date, names: list[str] | None = None) -> dict[str, dict]:
    """{اسم_موحَّد: {work, cover, emergency, leave, absent, off, scheduled}} للفترة [start, end].
    cover = أيام العطلة الأسبوعية التي أنزل فيها تقريراً (داخلة في work أيضاً).

    الغياب يُحسب من أول نشاط معروف للمترجم (لا يُحاسَب على أيام قبل انضمامه)
    وحتى اليوم فقط (لا غياب في المستقبل). الأيام متنافية: عمل > إجازة > طوارئ.
    """
    from db.models import TranslatorDayStatus
    end_eff = min(end, today_ist())
    off = weekly_off_days()
    with _SL()() as s:
        work = _work_days_by_name(s, start, end)
        recs = (s.query(TranslatorDayStatus.translator_name, TranslatorDayStatus.day, TranslatorDayStatus.kind)
                .filter(TranslatorDayStatus.day >= start, TranslatorDayStatus.day <= end).all())
        first = _first_activity_by_name(s)
    marks: dict[str, dict[date, str]] = {}
    for name, d, kind in recs:
        k = normalize_name(name or "")
        if not k:
            continue
        cur = marks.setdefault(k, {}).get(d)
        if cur != "leave":
            marks[k][d] = kind
    keys = {normalize_name(n) for n in names} if names else set(work) | set(marks)
    out = {}
    for k in keys:
        w = work.get(k, set())
        # «غائب» المصرَّح به يبقى غياباً، و«حضور» لا يغني عن التقرير — لا يُعذر اليوم كالطوارئ/الإجازة
        m = {d: kind for d, kind in marks.get(k, {}).items() if d not in w and kind not in ("absent", "present")}
        leave = {d for d, kind in m.items() if kind == "leave"}
        emer = {d for d, kind in m.items() if kind == "emergency"}
        begin = max(start, first.get(k, start))
        scheduled = absent = offc = 0
        d = begin
        while d <= end_eff:
            if d.weekday() in off and d not in w and d not in m:
                offc += 1
            else:
                scheduled += 1
                if d not in w and d not in m:
                    absent += 1
            d += timedelta(days=1)
        out[k] = {"work": len(w), "cover": sum(d.weekday() in off for d in w), "emergency": len(emer),
                  "leave": len({d for d in leave if d.weekday() not in off}),
                  "absent": absent, "off": offc, "scheduled": scheduled}
    return out


def daily_board(day: date) -> list[dict]:
    """حالة كل المترجمين المعتمدين ليوم واحد — للوحة الأدمن."""
    from db.models import Report, TranslatorDayStatus, User
    off = day.weekday() in weekly_off_days()
    with _SL()() as s:
        users = (s.query(User.tg_user_id, User.full_name)
                 .filter(User.is_approved.is_(True), User.is_active.is_(True),
                         User.tg_user_id.isnot(None)).all())
        lo = datetime.combine(day - timedelta(days=1), datetime.min.time())
        hi = datetime.combine(day + timedelta(days=2), datetime.min.time())
        rep = {}
        for uid, r, c in (s.query(Report.submitted_by_user_id, Report.report_date, Report.created_at)
                          .filter(Report.submitted_by_user_id.isnot(None),
                                  ((Report.report_date >= lo) & (Report.report_date < hi))
                                  | ((Report.report_date.is_(None)) & (Report.created_at >= lo)
                                     & (Report.created_at < hi))).all()):
            if _report_day(r, c) == day:
                rep[uid] = rep.get(uid, 0) + 1
        rows = (s.query(TranslatorDayStatus.tg_user_id, TranslatorDayStatus.kind, TranslatorDayStatus.by_self)
                .filter(TranslatorDayStatus.day == day).all())
        kinds = {uid: k for uid, k, _ in rows}
        own = {uid for uid, _, mine in rows if mine}
        from db.models import TranslatorAttendanceLink
        links = {l.tg_user_id: l.translator_name for l in s.query(TranslatorAttendanceLink).all()}
    from bot.shared_auth import is_admin
    board = []
    for uid, full in users:
        if is_admin(uid):
            continue
        if rep.get(uid):
            kind = "work"
        elif kinds.get(uid):
            kind = kinds[uid]
        elif off:
            kind = "off"
        else:
            kind = "absent" if day < today_ist() else "none"
        board.append({"tg_user_id": uid, "name": links.get(uid) or full or str(uid),
                      "kind": kind, "reports": rep.get(uid, 0),
                      "by_self": uid in own and kind == kinds.get(uid)})
    order = {"work": 0, "present": 1, "emergency": 2, "leave": 3, "none": 4, "absent": 5, "off": 6}
    board.sort(key=lambda b: (order.get(b["kind"], 9), b["name"]))
    return board
