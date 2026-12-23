"""استقبال تقرير الـ Mini App ⇒ report_tmp ⇒ save_report_to_database نفسها.

لا منطق حفظ أو نشر هنا: نبني report_tmp بالمفاتيح نفسها التي تكتبها مسارات
المحادثة، ثم نستدعي دالة الحفظ الحالية بكائنَي context/query بديلين يحوّلان
رسائلها (نجاح/خطأ) إلى محادثة المترجم الخاصة.

«✅ يوجد تقرير طبي» ⇒ لا يُنشر إلا بملف واحد على الأقل مرفوع من البطاقة.
"""
from __future__ import annotations

import logging
import re
import time
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from miniapp import data as md
from miniapp.forms import FormError, build_action_fields, build_gate_fields

logger = logging.getLogger(__name__)

UPLOAD_TTL = 6 * 3600

# file_id التي رفعها كل مترجم فعلاً عبر /api/upload — لا يُقبل في الإرسال إلا
# منها (لا يمكن حقن file_id لملف لم يرفعه هذا المستخدم).
_uploads: dict[int, dict[str, tuple[dict, float]]] = {}


def remember_upload(tg_id: int, info: dict) -> None:
    now = time.time()
    mine = _uploads.setdefault(tg_id, {})
    for k, (_, t) in list(mine.items()):
        if now - t > UPLOAD_TTL:
            mine.pop(k, None)
    mine[info["file_id"]] = (dict(info), now)


def take_uploads(tg_id: int, file_ids) -> list[dict]:
    """المرفقات بالترتيب المطلوب، فقط مما رفعه هذا المستخدم."""
    mine = _uploads.get(tg_id, {})
    out, seen = [], set()
    for fid in file_ids or []:
        fid = str(fid)
        if fid in mine and fid not in seen:
            seen.add(fid)
            out.append(dict(mine[fid][0]))
    return out


def _report_date(raw, original):
    """تاريخ التقرير المختار (بتوقيت الهند)، أو None ⇒ الآن / يبقى كما نُشر."""
    if not raw:
        return None
    try:
        when = datetime.strptime(str(raw), "%Y-%m-%dT%H:%M")
    except ValueError:
        raise FormError("تاريخ التقرير غير صالح")
    old = getattr(original, "report_date", None)
    if old and old.replace(second=0, microsecond=0) == when:
        return None
    if when.date() > datetime.now(ZoneInfo("Asia/Kolkata")).date():
        raise FormError("تاريخ التقرير لا يكون في المستقبل")
    return when


def build_report_tmp(payload: dict, tg_id: int, original=None, lenient=()) -> dict:
    """report_tmp أو FormError.

    original: التقرير المنشور عند تعديله (miniapp/edit.py) — مريضه مقبول ولو لم
    يعد ظاهراً في القوائم، ولا تُسأل حالة التقرير الطبي من جديد."""
    payload = payload or {}
    action = str(payload.get("action") or "")
    p = payload.get("patient") or {}
    try:
        pid = int(p.get("id"))
    except (TypeError, ValueError):
        raise FormError("اختر المريض من القائمة")
    visible = {x["id"]: x["name"] for x in md.patients()}
    if original is not None and original.patient_id:
        visible.setdefault(original.patient_id, original.patient_name)
    if pid not in visible:
        raise FormError("المريض غير موجود أو غير متاح")

    def req(key, label):
        v = str(payload.get(key) or "").strip()
        if not v:
            raise FormError(f"اختر {label}")
        return v[:300]

    tmp = {
        "patient_id": pid,
        "patient_name": visible[pid],
        "hospital_name": req("hospital", "المستشفى"),
        "department_name": req("department", "القسم"),
        "doctor_name": req("doctor", "الطبيب"),
        "_source": "miniapp",
    }
    when = _report_date(payload.get("report_date"), original)
    if when:
        tmp["report_date"] = when
    values = payload.get("values") or {}
    if original is not None:
        tmp.update(build_action_fields(action, values, lenient=lenient), _values=values)
        gate, wants_files = {}, False
    else:
        plans = md.patient_plans(pid) if action == "oncology" else None
        tmp.update(build_action_fields(action, values, plans))
        gate, wants_files = build_gate_fields(action, payload.get("gate"))
    tmp.update(gate)
    if wants_files:
        ids = {str(x) for x in (payload.get("gate") or {}).get("files") or []}
        if not ids:
            raise FormError("اخترت «يوجد تقرير طبي» — أرفق ملفاً واحداً على الأقل، أو غيّر الاختيار")
        files = take_uploads(tg_id, (payload.get("gate") or {}).get("files"))
        if len(files) != len(ids):       # لا يُنشر تقرير بمرفقات ناقصة بصمت
            raise FormError("انتهت صلاحية بعض المرفقات — احذفها من البطاقة وارفعها من جديد")
        tmp["_medical_attachments"] = files
        tmp["_medical_report_step_done"] = True

    name = str(payload.get("translator") or "").strip() or (
        original.translator_name if original is not None else md.my_translator_name(tg_id))
    if name:
        tmp["translator_name"] = name
        try:
            from services.translators_service import get_translator_by_name
            info = get_translator_by_name(name)
            if info and info.get("id"):
                tmp["translator_id"] = info["id"]
        except Exception:
            logger.debug("translator id lookup failed", exc_info=True)
    return tmp


class _Msg:
    def __init__(self, bot, chat_id, out):
        self._bot, self.chat_id, self._out = bot, chat_id, out

    async def reply_text(self, text, **kw):
        self._out.append(text)
        if self._bot is None:                # معاينة: لا يصل المترجم شيء
            return None
        try:
            return await self._bot.send_message(self.chat_id, text, **kw)
        except Exception:
            kw.pop("parse_mode", None)
            return await self._bot.send_message(self.chat_id, text.replace("**", ""), **kw)


class _Query:
    """بديل CallbackQuery: كل ما تعرضه دالة الحفظ يصل كرسالة جديدة للمترجم."""

    def __init__(self, bot, tg_id, out):
        self.from_user = SimpleNamespace(id=tg_id)
        self.message = _Msg(bot, tg_id, out)

    async def edit_message_text(self, text, **kw):
        return await self.message.reply_text(text, **kw)

    async def answer(self, *a, **k):
        return None


async def save(bot, tg_id: int, report_tmp: dict) -> dict:
    """يحفظ وينشر عبر save_report_to_database ⇒ {ok, report_id, message}."""
    from bot.handlers.user.user_reports_add_new_system.flows.shared import (
        save_report_to_database,
    )
    out: list[str] = []
    ctx = SimpleNamespace(user_data={"report_tmp": dict(report_tmp), "_user_id": tg_id},
                          bot=bot)
    await save_report_to_database(_Query(bot, tg_id, out), ctx, report_tmp["current_flow"])
    text = out[-1] if out else ""
    m = re.search(r"رقم التقرير:\s*(\d+)", text)
    return {"ok": bool(m), "report_id": int(m.group(1)) if m else None,
            "message": text.replace("**", "")}


async def submit(application, tg_id: int, payload: dict) -> dict:
    if payload.get("edit_id"):
        from miniapp.edit import submit_edit
        return await submit_edit(application, tg_id, payload)
    report_tmp = build_report_tmp(payload, tg_id)
    return await save(application.bot, tg_id, report_tmp)


def _as_shown(text: str) -> str:
    """نص البطاقة كما يظهر في المجموعة: بلا علامات التنسيق وبلا شرطات الهروب."""
    return re.sub(r"\\([_*`\[])|\*", lambda m: m.group(1) or "", text)


async def preview(tg_id: int, payload: dict) -> dict:
    """نص رسالة المجموعة كما سيُنشر — بمسار النشر نفسه، بلا حفظ ولا إرسال."""
    from bot.handlers.user.user_reports_add_new_system.flows.shared import (
        save_report_to_database,
    )
    from services.broadcast_service import format_report_message
    if payload.get("edit_id"):
        from miniapp.edit import build_edit_tmp
        tmp = build_edit_tmp(tg_id, payload)
    else:
        tmp = build_report_tmp(payload, tg_id)
    tmp["_preview"] = True
    ctx = SimpleNamespace(user_data={"report_tmp": tmp, "_user_id": tg_id}, bot=None)
    await save_report_to_database(_Query(None, tg_id, []), ctx, tmp["current_flow"])
    data = ctx.user_data.get("_preview_data")
    if not data:
        return {"ok": False, "error": "تعذّرت المعاينة، حاول مرة أخرى"}
    return {"ok": True, "text": _as_shown(format_report_message(data))}
