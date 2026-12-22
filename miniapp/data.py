"""بيانات القوائم للـ Mini App — تعيد استعمال مصادر مسار المحادثة نفسها
(نفس قواعد ظهور المرضى، نفس ترتيب المستشفيات الشخصي، نفس بحث الأطباء)."""
from __future__ import annotations

import logging
from collections import Counter
from datetime import datetime, timedelta
from types import SimpleNamespace

logger = logging.getLogger(__name__)

TOP_N = 5
TOP_WINDOW_DAYS = 90


def _since():
    return datetime.utcnow() - timedelta(days=TOP_WINDOW_DAYS)


def _top(values, n=TOP_N):
    c = Counter(v for v in values if v)
    return [v for v, _ in c.most_common(n)]


# ── المرضى ────────────────────────────────────────────────────────────────────
def patients() -> list[dict]:
    """كل المرضى الظاهرين في تقارير المترجمين الاعتيادية: [{id, name}]."""
    import db.session as dbs
    from db.models import Patient
    from shared.selectors.patient_selector._data import report_flow_patient_visible
    out, seen = [], set()
    with dbs.SessionLocal() as s:
        for p in s.query(Patient).order_by(Patient.full_name).all():
            name = (p.full_name or "").strip()
            if not name or name in seen:
                continue
            if not report_flow_patient_visible(p.patient_type, None, getattr(p, "archived_at", None)):
                continue
            seen.add(name)
            out.append({"id": p.id, "name": name})
    return out


def top_patients(tg_id: int, visible_ids: set[int]) -> list[int]:
    import db.session as dbs
    from db.models import Report
    with dbs.SessionLocal() as s:
        rows = (s.query(Report.patient_id)
                .filter(Report.submitted_by_user_id == tg_id, Report.patient_id.isnot(None),
                        Report.created_at >= _since())
                .all())
    return [pid for pid in _top(r[0] for r in rows if r[0] in visible_ids)]


# ── المستشفيات ────────────────────────────────────────────────────────────────
def hospitals(tg_id: int) -> list[str]:
    from bot.handlers.user.user_reports_add_new_system.hospital_handlers import get_hospitals_list
    return get_hospitals_list(None, tg_id=tg_id)


def top_hospitals(tg_id: int, all_names: list[str]) -> list[str]:
    from bot.handlers.user.user_reports_add_new_system.hospital_handlers import (
        personal_hospital_ranking,
    )
    by_key = {n.strip().lower(): n for n in all_names}
    return [by_key[k] for k in personal_hospital_ranking(tg_id) if k in by_key][:TOP_N]


# ── الأقسام ───────────────────────────────────────────────────────────────────
def departments() -> list[dict]:
    """[{name, main, subs}] بنفس ترتيب شاشة الأقسام الحالية.
    main=True ⇒ قسم رئيسي له فروع (يُختار أحدها)."""
    from bot.handlers.user.user_reports_add_new_system.department_handlers import (
        _build_departments_keyboard,
    )
    from bot.handlers.user.user_reports_add_helpers import PREDEFINED_DEPARTMENTS
    ctx = SimpleNamespace(user_data={})
    _build_departments_keyboard(0, "", ctx)          # يبني القائمة المرتبة نفسها
    ordered = ctx.user_data["report_tmp"]["departments_list"]
    return [{"name": d, "main": d in PREDEFINED_DEPARTMENTS,
             "subs": list(PREDEFINED_DEPARTMENTS.get(d, []))} for d in ordered]


def top_departments(tg_id: int, hospital: str) -> list[str]:
    import db.session as dbs
    from db.models import Report
    with dbs.SessionLocal() as s:
        q = s.query(Report.department).filter(
            Report.submitted_by_user_id == tg_id, Report.created_at >= _since())
        if hospital:
            q = q.filter(Report.hospital_name == hospital)
        rows = q.all()
    return _top((r[0] or "").strip() for r in rows)


# ── الأطباء ───────────────────────────────────────────────────────────────────
class _Sink:
    async def reply_text(self, *a, **k):
        return None


async def doctors(hospital: str, department: str) -> list[str]:
    """نفس بحث شاشة الأطباء (مرادفات الأقسام وتنويعات أسماء المستشفيات)."""
    if not hospital or not department:
        return []
    from bot.handlers.user.user_reports_add_new_system.doctor_handlers import (
        render_doctor_selection,
    )
    ctx = SimpleNamespace(user_data={"report_tmp": {"hospital_name": hospital,
                                                    "department_name": department}})
    try:
        await render_doctor_selection(_Sink(), ctx)
    except Exception:
        logger.warning("miniapp doctors lookup failed", exc_info=True)
    names = list(ctx.user_data.get("report_tmp", {}).get("_doctors_list") or [])
    return _unique(names + _reported_doctors(hospital, department))


_NO_DOCTOR = {"لم يتم التحديد", "غير محدد"}


def _unique(names) -> list[str]:
    out, seen = [], set()
    for n in names:
        n = " ".join((n or "").split())
        if n and n not in _NO_DOCTOR and n.casefold() not in seen:
            seen.add(n.casefold())
            out.append(n)
    return out


def _reported_doctors(hospital: str, department: str) -> list[str]:
    """أسماء كُتبت في تقارير سابقة لنفس المستشفى والقسم — الاسم الجديد يُحفظ
    بلا ربط بمستشفى، فلا يظهر في البحث المعتاد."""
    import db.session as dbs
    from db.models import Report
    with dbs.SessionLocal() as s:
        rows = (s.query(Report.doctor_name).distinct()
                .filter(Report.hospital_name == hospital, Report.department == department,
                        Report.doctor_name.isnot(None)).all())
    return sorted(r[0] for r in rows)


def all_doctors() -> list[str]:
    """كل الأطباء المحفوظين — للاقتراح أثناء الكتابة بعد أطباء المستشفى والقسم."""
    import db.session as dbs
    from db.models import Doctor
    with dbs.SessionLocal() as s:
        rows = s.query(Doctor.full_name, Doctor.name).all()
    return sorted(_unique((full or name) for full, name in rows))


def top_doctors(tg_id: int, hospital: str, department: str) -> list[str]:
    import db.session as dbs
    from db.models import Report
    with dbs.SessionLocal() as s:
        q = s.query(Report.doctor_name).filter(
            Report.submitted_by_user_id == tg_id, Report.created_at >= _since())
        if hospital:
            q = q.filter(Report.hospital_name == hospital)
        if department:
            q = q.filter(Report.department == department)
        rows = q.all()
    return _top((r[0] or "").strip() for r in rows)


# ── نوع الإجراء وخطط العلاج ───────────────────────────────────────────────────
def top_actions(tg_id: int) -> list[str]:
    """مفاتيح أكثر أنواع الإجراء استعمالاً عند هذا المترجم."""
    import db.session as dbs
    from db.models import Report
    from miniapp.forms import action_key_of
    with dbs.SessionLocal() as s:
        rows = (s.query(Report.medical_action)
                .filter(Report.submitted_by_user_id == tg_id, Report.created_at >= _since()).all())
    return _top(action_key_of(r[0]) for r in rows)


def patient_plans(patient_id: int) -> dict:
    """{نوع العلاج: الخطة النشطة} — المصدر نفسه الذي تقرأه شاشات الأورام."""
    from miniapp.forms import ONCOLOGY
    from services.treatment_plan_service import get_active_plan
    out = {}
    for key, *_ in ONCOLOGY:
        plan = get_active_plan(patient_id, key)
        if plan:
            out[key] = plan
    return out


# ── المترجمون ────────────────────────────────────────────────────────────────
def translators() -> list[str]:
    """نفس ترتيب شاشة اختيار المترجم (الأكثر نشراً أولاً)."""
    try:
        from services.translators_service import get_translator_names_for_picker
        names = get_translator_names_for_picker(None)
        if names:
            return list(names)
    except Exception:
        logger.debug("picker names failed", exc_info=True)
    from bot.handlers.user.user_reports_add_new_system.flows.shared import load_translator_names
    return list(load_translator_names() or [])


def my_translator_name(tg_id: int) -> str:
    try:
        from services.translator_attendance import auto_name
        return auto_name(tg_id) or ""
    except Exception:
        logger.debug("auto_name failed", exc_info=True)
        return ""
