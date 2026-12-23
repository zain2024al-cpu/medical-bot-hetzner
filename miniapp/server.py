"""خادم aiohttp للـ Mini App — يعمل داخل حلقة asyncio نفسها مع البوت.

يُشغَّل من app.py فقط إذا ضُبط MINIAPP_URL. كل نقطة /api تتطلّب initData
موقَّعاً من تيليجرام (miniapp/auth.py) لمستخدم معتمد ومُدرَج في المختبِرين.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path

from aiohttp import web
from aiohttp.abc import AbstractAccessLogger

from miniapp import data as md
from miniapp.auth import KEY_PREFIX, AuthError, read_card_key, validate_init_data
from miniapp.forms import FormError, public_plans, public_schema

logger = logging.getLogger(__name__)

STATIC = Path(__file__).parent / "static"
_APP_KEY = web.AppKey("tg_application", object)
_NONCE_TTL = 600
MAX_UPLOAD = 20 * 1024 * 1024          # حد رفع البوت للمستندات/الصور عملياً
MAX_FILES = 15
_seen_nonces: dict[str, float] = {}
_locks: dict[int, asyncio.Lock] = {}


def _bot_token() -> str:
    from config.settings import BOT_TOKEN
    return BOT_TOKEN or ""


def _user(request) -> int:
    from bot.shared_auth import is_user_approved
    from miniapp.handlers import is_tester
    init = request.headers.get("X-Telegram-Init-Data", "")
    try:
        if init.startswith(KEY_PREFIX):
            uid = read_card_key(init[len(KEY_PREFIX):], _bot_token())
        else:
            uid = int(validate_init_data(init, _bot_token())["id"])
    except AuthError as e:
        raise web.HTTPUnauthorized(text=f"auth: {e}")
    if not is_user_approved(uid) or not is_tester(uid):
        raise web.HTTPForbidden(text="not allowed")
    return uid


def page(name: str) -> web.Response:
    """صفحة من static. بطاقة الدوام تأخذ تنسيق بطاقة التقرير نفسه (مصدر واحد للألوان والشكل)."""
    html = (STATIC / name).read_text(encoding="utf-8")
    if name != "index.html":
        main = (STATIC / "index.html").read_text(encoding="utf-8")
        html = html.replace("/*@shared*/", main.split("<style>", 1)[1].split("</style>", 1)[0])
    resp = web.Response(text=html, content_type="text/html")
    resp.headers["Cache-Control"] = "no-store"
    return resp


async def index(request):
    return page("index.html")


async def attendance_page(request):
    return page("attendance.html")


async def attendance(request):
    from miniapp.attendance import state
    return web.json_response(state(_user(request)))


async def _attendance_post(request, action):
    uid = _user(request)
    try:
        payload = await request.json()
    except Exception:
        raise web.HTTPBadRequest(text="bad json")
    if not isinstance(payload, dict):
        raise web.HTTPBadRequest(text="bad json")
    async with _locks.setdefault(uid, asyncio.Lock()):         # ضغطتان سريعتان ⇒ واحدة بعد الأخرى
        try:
            return web.json_response(await action(request.app[_APP_KEY].bot, uid, payload))
        except FormError as e:
            return web.json_response({"ok": False, "error": str(e)}, status=400)
        except Exception:
            logger.exception("[miniapp] attendance failed uid=%s", uid)
            return web.json_response({"ok": False, "error": "خطأ غير متوقع أثناء الحفظ"}, status=500)


async def attendance_mark(request):
    from miniapp.attendance import mark
    return await _attendance_post(request, mark)


async def attendance_leave(request):
    from miniapp.attendance import request_leave
    return await _attendance_post(request, request_leave)


async def bootstrap(request):
    uid = _user(request)
    pts = md.patients()
    ids = {p["id"] for p in pts}
    hs = md.hospitals(uid)
    return web.json_response({
        "me": md.my_translator_name(uid),
        "patients": pts,
        "top_patients": md.top_patients(uid, ids),
        "hospitals": hs,
        "top_hospitals": md.top_hospitals(uid, hs),
        "departments": md.departments(),
        "translators": md.translators(),
        "schema": public_schema(),
        "top_actions": md.top_actions(uid),
    })


async def departments_top(request):
    uid = _user(request)
    return web.json_response({"top": md.top_departments(uid, request.query.get("hospital", ""))})


async def doctors(request):
    uid = _user(request)
    h, d = request.query.get("hospital", ""), request.query.get("department", "")
    return web.json_response({"items": await md.doctors(h, d), "top": md.top_doctors(uid, h, d)})


async def report(request):
    """تقرير منشور بصيغة البطاقة — لصاحبه أو للأدمن فقط."""
    from miniapp.edit import EditError, load
    uid = _user(request)
    raw = request.query.get("id", "")
    try:
        if not raw.isdecimal():
            raise EditError("رقم تقرير غير صالح")
        return web.json_response(load(uid, int(raw)))
    except EditError as e:
        return web.json_response({"error": str(e)}, status=404)


async def plans(request):
    """خطط الأورام المحفوظة للمريض المختار."""
    _user(request)
    raw = request.query.get("patient", "")
    pid = int(raw) if raw.isdecimal() else 0
    if pid not in {p["id"] for p in md.patients()}:
        return web.json_response({"plans": {}})
    return web.json_response({"plans": public_plans(md.patient_plans(pid))})


def _kind(content_type: str, filename: str) -> str:
    ct = (content_type or "").lower()
    name = (filename or "").lower()
    if ct.startswith("image/") and not name.endswith((".heic", ".heif", ".tif", ".tiff")):
        return "photo"
    if ct.startswith("video/"):
        return "video"
    return "document"


async def upload(request):
    """يرفع ملفاً واحداً إلى تيليجرام ويعيد file_id — نفس شكل مرفقات المحادثة.

    الملف يُرسَل لمحادثة المترجم الخاصة بصمت ثم تُحذف الرسالة فوراً: file_id
    يبقى صالحاً، ولا يبقى أثر في المحادثة. لا يُخزَّن أي ملف على الخادم."""
    from io import BytesIO
    from miniapp.submit import remember_upload
    uid = _user(request)
    reader = await request.multipart()
    part = await reader.next()
    if part is None or part.name != "file":
        raise web.HTTPBadRequest(text="no file")
    filename = part.filename or "file"
    buf = BytesIO()
    while True:
        chunk = await part.read_chunk(256 * 1024)
        if not chunk:
            break
        buf.write(chunk)
        if buf.tell() > MAX_UPLOAD:
            return web.json_response({"ok": False, "error": "الملف أكبر من 20 ميغابايت"}, status=413)
    if not buf.tell():
        return web.json_response({"ok": False, "error": "ملف فارغ"}, status=400)
    buf.seek(0)
    kind = _kind(part.headers.get("Content-Type", ""), filename)
    bot = request.app[_APP_KEY].bot
    try:
        from telegram import InputFile
        f = InputFile(buf, filename=filename)
        if kind == "photo":
            msg = await bot.send_photo(uid, f, disable_notification=True)
            file_id = msg.photo[-1].file_id
        elif kind == "video":
            msg = await bot.send_video(uid, f, disable_notification=True)
            file_id = msg.video.file_id
        else:
            msg = await bot.send_document(uid, f, disable_notification=True)
            file_id = msg.document.file_id
    except Exception:
        logger.exception("[miniapp] upload failed uid=%s", uid)
        return web.json_response({"ok": False, "error": "تعذّر رفع الملف، حاول مرة أخرى"}, status=502)
    try:
        await bot.delete_message(uid, msg.message_id)
    except Exception:
        logger.debug("delete upload message failed", exc_info=True)
    info = {"type": kind, "file_id": file_id}
    if kind == "document":
        info["file_name"] = filename
    remember_upload(uid, info)
    return web.json_response({"ok": True, "file": info})


async def submit(request):
    from miniapp.submit import submit as do_submit
    uid = _user(request)
    try:
        payload = await request.json()
    except Exception:
        raise web.HTTPBadRequest(text="bad json")
    now = time.time()
    for k, t in list(_seen_nonces.items()):
        if now - t > _NONCE_TTL:
            _seen_nonces.pop(k, None)
    nonce = f"{uid}:{payload.get('nonce') or ''}"
    if payload.get("nonce") and nonce in _seen_nonces:
        return web.json_response({"ok": False, "error": "تم إرسال هذا التقرير مسبقاً"}, status=409)
    lock = _locks.setdefault(uid, asyncio.Lock())
    if lock.locked():
        return web.json_response({"ok": False, "error": "جاري حفظ تقرير سابق…"}, status=429)
    async with lock:
        try:
            result = await do_submit(request.app[_APP_KEY], uid, payload)
        except FormError as e:
            return web.json_response({"ok": False, "error": str(e)}, status=400)
        except Exception:
            logger.exception("[miniapp] submit failed uid=%s", uid)
            return web.json_response({"ok": False, "error": "خطأ غير متوقع أثناء الحفظ"}, status=500)
        if payload.get("nonce"):
            _seen_nonces[nonce] = now
    return web.json_response(result, status=200 if result.get("ok") else 500)


async def preview(request):
    """نص التقرير كما سيظهر في المجموعة — لا يحفظ ولا يرسل شيئاً."""
    from miniapp.submit import preview as do_preview
    uid = _user(request)
    try:
        payload = await request.json()
    except Exception:
        raise web.HTTPBadRequest(text="bad json")
    try:
        result = await do_preview(uid, payload)
    except FormError as e:
        return web.json_response({"ok": False, "error": str(e)}, status=400)
    except Exception:
        logger.exception("[miniapp] preview failed uid=%s", uid)
        return web.json_response({"ok": False, "error": "تعذّرت المعاينة، حاول مرة أخرى"}, status=500)
    return web.json_response(result, status=200 if result["ok"] else 500)


@web.middleware
async def _compress(request, handler):
    """gzip للصفحة والبيانات — ثلث الحجم على شبكات الجوال البطيئة."""
    resp = await handler(request)
    if isinstance(resp, web.Response) and resp.body and len(resp.body) > 1024:
        resp.enable_compression()
    return resp


def build_app(tg_application) -> web.Application:
    app = web.Application(client_max_size=MAX_UPLOAD + 1024 * 1024, middlewares=[_compress])
    app[_APP_KEY] = tg_application
    app.router.add_get("/", index)
    app.router.add_get("/attendance", attendance_page)
    app.router.add_get("/api/attendance", attendance)
    app.router.add_post("/api/attendance/mark", attendance_mark)
    app.router.add_post("/api/attendance/leave", attendance_leave)
    app.router.add_get("/api/bootstrap", bootstrap)
    app.router.add_get("/api/departments_top", departments_top)
    app.router.add_get("/api/doctors", doctors)
    app.router.add_get("/api/plans", plans)
    app.router.add_get("/api/report", report)
    app.router.add_post("/api/submit", submit)
    app.router.add_post("/api/preview", preview)
    app.router.add_post("/api/upload", upload)
    return app


class _AccessLog(AbstractAccessLogger):
    """سجل بلا معاملات الرابط: ?k= مفتاح دخول المترجم ولا يُكتب في السجلات."""

    def log(self, request, response, time):
        self.logger.info("%s %s %s %.2fs", request.method, request.path, response.status, time)


async def start(tg_application) -> web.AppRunner | None:
    from miniapp.handlers import miniapp_url
    if not miniapp_url():
        return None
    port = int(os.getenv("MINIAPP_PORT", "8080"))
    host = os.getenv("MINIAPP_HOST", "127.0.0.1")
    runner = web.AppRunner(build_app(tg_application), access_log_class=_AccessLog)
    await runner.setup()
    await web.TCPSite(runner, host, port).start()
    logger.info("[miniapp] serving on http://%s:%s  public=%s", host, port, miniapp_url())
    return runner
