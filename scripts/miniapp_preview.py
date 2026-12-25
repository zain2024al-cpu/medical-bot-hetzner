"""معاينة شكل نموذج الـ Mini App في المتصفح ببيانات وهمية — بلا بوت ولا قاعدة.

    python scripts/miniapp_preview.py     ثم افتح http://127.0.0.1:8090/?demo=1

الإرسال هنا لا يحفظ شيئاً: يعرض فقط ما كان سيُرسَل. للتجربة الحقيقية افتح
النموذج من البوت التجريبي داخل تيليجرام.
"""
import json
import sys
from pathlib import Path

from aiohttp import web

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from miniapp.forms import FormError, build_action_fields, build_gate_fields, public_plans, public_schema  # noqa: E402

DEPTS = [
    {"name": "الجراحة", "main": True, "subs": ["الجراحة العامة", "جراحة العظام", "جراحة التجميل", "جراحة المسالك البولية"]},
    {"name": "الباطنية", "main": True, "subs": ["أمراض القلب", "الكلى", "الجهاز الهضمي"]},
    {"name": "الأورام", "main": False, "subs": []},
    {"name": "التخدير", "main": False, "subs": []},
    {"name": "الأذن والأنف والحنجرة", "main": False, "subs": []},
]
BOOT = {
    "me": "ادريس",
    "patients": [{"id": i, "name": n} for i, n in enumerate(
        ["محمد أحمد علي", "سالم عبدالله", "فاطمة حسن", "علي ناصر", "خالد سعيد", "محمد صالح", "محمود يوسف", "أمل إبراهيم"], 1)],
    "top_patients": [1, 2, 3, 4, 5],
    "hospitals": ["Apollo Chennai", "MIOT Hospital", "Gleneagles", "Kauvery", "Fortis Malar", "Manipal Hospital, Old Airport Road"],
    "top_hospitals": ["Apollo Chennai", "MIOT Hospital", "Gleneagles"],
    "departments": DEPTS,
    "translators": ["ادريس", "معتز", "هاشم", "مصطفى"],
    "schema": public_schema(),
    "top_actions": ["new_consult", "periodic_followup", "oncology"],
}
# المريض 1: كيماوي 2 من 6، ومناعي مكتمل 4 من 4
PLANS = {1: {"chemo": {"id": 1, "mode": "sessions", "total_sessions": 6, "current_session": 2, "cycle_has_sessions": 3},
             "immuno": {"id": 2, "mode": "sessions", "total_sessions": 4, "current_session": 4, "cycle_has_sessions": None}}}


async def index(r):
    resp = web.FileResponse(ROOT / "miniapp" / "static" / "index.html")
    resp.headers["Cache-Control"] = "no-store"
    return resp


ATT = {"name": "ادريس", "day": "2026-12-24", "day_label": "الخميس 24-12-2026", "kind": None, "reports": 0, "locked": False,
       "leave": {"min": "2026-12-17", "max": "2027-03-24", "max_days": 30, "max_files": 5,
                 "file_kinds": [{"key": "exam", "label": "جدول الاختبارات"}, {"key": "permission", "label": "ورقة الإذن"},
                                {"key": "other", "label": "مرفق آخر"}]}}


async def att_page(r):
    from miniapp.server import page
    return page("attendance.html")


async def att(r):
    q = r.headers.get("Referer", "")            # ‎/attendance?demo=1&sun=1 ⇒ يوم عطلة
    ATT.update(reports=2 if "rep=1" in q else 0, off="sun=1" in q, day_label="الأحد 27-12-2026" if "sun=1" in q else "الخميس 24-12-2026")
    return web.json_response(ATT)


async def att_mark(r):
    p = await r.json()
    ATT["kind"] = None if p.get("on") is False else p["kind"]
    ATT["at"] = "10:32" if ATT["kind"] else None
    return web.json_response({"ok": True, "state": ATT})


async def att_leave(r):
    print("WOULD REQUEST LEAVE:", json.dumps(await r.json(), ensure_ascii=False), flush=True)
    return web.json_response({"ok": True, "id": 12, "notified": True})


async def boot(r):
    return web.json_response(BOOT)


async def dtop(r):
    return web.json_response({"top": ["جراحة العظام", "أمراض القلب"] if r.query.get("hospital") else []})


async def docs(r):
    items = {"جراحة العظام": ["Dr. Kumar", "Dr. Rajesh", "Dr. Priya"],
             "أمراض القلب": ["Dr. Anand", "Dr. Suresh Babu"]}.get(r.query.get("department"), [])
    return web.json_response({"items": items, "top": items[:1]})


async def plans(r):
    return web.json_response({"plans": public_plans(PLANS.get(int(r.query.get("patient") or 0), {}))})


async def report(r):
    return web.json_response({
        "id": 7, "report_date": "2026-12-20T09:05", "patient": {"id": 99, "name": "مريض مسافر"}, "hospital": "MIOT Hospital",
        "department": "جراحة العظام", "doctor": "Dr. Kumar", "translator": "معتز", "action": "emergency",
        "lenient": ["diagnosis"], "values": {
            "complaint": "ألم", "decision": "قرار", "status": "تم الترقيد", "admission_notes": "خطة",
            "admission_type": "الرقود", "room_number": "7",
            "followup": {"date": "2027-01-05", "time": "10:15"}, "followup_reason": "مراجعة"}})


async def submit(r):
    p = await r.json()
    if p.get("edit_id"):
        print("WOULD EDIT:", json.dumps(p, ensure_ascii=False))
        return web.json_response({"ok": True, "report_id": 7, "edited": True, "republished": True})
    try:
        out = build_action_fields(p.get("action"), p.get("values"),
                                  PLANS.get((p.get("patient") or {}).get("id")))
        g, wants_files = build_gate_fields(p.get("action"), p.get("gate"))
        if wants_files and not p["gate"].get("files"):
            raise FormError("أرفق ملفاً واحداً على الأقل")
    except FormError as e:
        return web.json_response({"ok": False, "error": str(e)}, status=400)
    print("WOULD SAVE:", json.dumps({**p, "_mapped": {**out, **g}}, ensure_ascii=False, default=str))
    return web.json_response({"ok": True, "report_id": 0,
                              "message": "معاينة فقط — لم يُحفظ شيء"})


async def preview(r):
    """نص تقريبي للشكل فقط — النص الحقيقي من miniapp/submit.py::preview."""
    p = await r.json()
    v = p.get("values") or {}
    line = "━" * 20
    body = "\n\n".join(f"{k}: {x}" for k, x in v.items() if isinstance(x, str))
    return web.json_response({"ok": True, "text": "\n".join([
        "✏️ تقرير معدل" if p.get("edit_id") else "🆕 تقرير جديد", "", "📅🕐 التاريخ: الخميس 24 ديسمبر 2026 - 10:30 صباحاً", "",
        f"👤 اسم المريض: {(p.get('patient') or {}).get('name')}", f"🏥 المستشفى: {p.get('hospital')}",
        f"🏷️ القسم: {p.get('department')}", f"👨‍⚕️ اسم الطبيب: {p.get('doctor')}", f"📌 نوع الإجراء: {p.get('action')}",
        "", line, "", body, "", line, "", f"👨‍⚕️ المترجم: {p.get('translator')}"])})


async def upload(r):
    import asyncio, uuid
    part = await (await r.multipart()).next()
    size = len(await part.read())
    await asyncio.sleep(0.8)
    ct = part.headers.get("Content-Type", "")
    kind = "photo" if ct.startswith("image/") else "video" if ct.startswith("video/") else "document"
    print("WOULD UPLOAD:", part.filename, size, "bytes", flush=True)
    return web.json_response({"ok": True, "file": {"type": kind, "file_id": "demo-" + uuid.uuid4().hex[:8],
                                                   "file_name": part.filename}})


app = web.Application(client_max_size=25 * 1024 * 1024)
app.router.add_get("/", index)
app.router.add_get("/attendance", att_page)
app.router.add_get("/api/attendance", att)
app.router.add_post("/api/attendance/mark", att_mark)
app.router.add_post("/api/attendance/leave", att_leave)
app.router.add_get("/api/bootstrap", boot)
app.router.add_get("/api/departments_top", dtop)
app.router.add_get("/api/doctors", docs)
app.router.add_get("/api/plans", plans)
app.router.add_get("/api/report", report)
app.router.add_post("/api/submit", submit)
app.router.add_post("/api/preview", preview)
app.router.add_post("/api/upload", upload)

if __name__ == "__main__":
    web.run_app(app, host="127.0.0.1", port=8090)
