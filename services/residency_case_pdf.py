# services/residency_case_pdf.py
# PDF لـ"🖨️ طباعة ملف الحالة" — ملف واحد منظّم يجمع المريض وكل مرافقيه.
# التخطيط (أُعيد تصميمه 2026-12-12 بعد شكوى «غير منظم وعشوائي»):
#   الصفحة 1: شريط العنوان + جدول بيانات الحالة + جدول الملخّص.
#   ثم لكل شخص صفحة جديدة: شريط الاسم/الصفة ← بطاقة (الصورة + جدول
#   البيانات) ← أقسام (وثائق الوصول، الإقامة، الوثائق) كل وثيقة في إطار
#   بتسمية لا تنفصل عن صورتها.
#
# ✅ دالة نقية متزامنة بلا أي استدعاء Telegram/DB داخلها — تستقبل قاموس
# `case` جاهزاً (بايتات الصور/الملفات مُنزَّلة مسبقاً من المتصل غير
# المتزامن في modules/residency/flow.py عبر bot.get_file+download_to_memory)
# لتشغيلها بأمان داخل asyncio.to_thread دون تعارض حلقات الأحداث.
#
# نفس نمط النص العربي السليم المُثبَت في services/pharmacy_evacuation_pdf.py
# (reshape+bidi صريح + خط عربي حقيقي مسجَّل)، مُعاد كتابته هنا محلياً
# استقلالاً لكل ملف PDF كما جرت العادة في هذا المشروع.
#
# ✅ الصورة الشخصية/ملف الإصدار/كل وثيقة قد تصل صورة أو ملف PDF حقيقي
# (Form C الرسمية غالباً PDF) — تُصنَّف بايتات كل مرفق فعلياً
# (_classify_attachment)، فالصور تُضمَّن مباشرة داخل النص، وملفات PDF
# الحقيقية تُدمَج كصفحات كاملة في نهاية الملف عبر pypdf (نفس نمط
# bot/handlers/admin/admin_patient_attachments_bundle.py) بدل إسقاطها.

from __future__ import annotations

import io
import logging
import os
import re

logger = logging.getLogger(__name__)

# ✅ نمط محارف العربية انتقل إلى services/pdf_arabic.py::ARABIC_RE
# (كان معرَّفاً هنا بنسخة مستقلة تباعدت عن البقية).

_HERE = os.path.dirname(os.path.abspath(__file__))
_FONTS_DIR = os.path.normpath(os.path.join(_HERE, "..", "assets", "fonts"))

_FONT_CANDIDATES = [
    ("C:\\Windows\\Fonts\\arial.ttf", "Arial"),
    ("C:\\Windows\\Fonts\\tahoma.ttf", "Tahoma"),
    (os.path.join(_FONTS_DIR, "Arabic-Regular.ttf"), "ResCaseArFont"),
]
_FONT_BOLD_CANDIDATES = [
    ("C:\\Windows\\Fonts\\arialbd.ttf", "ArialBd"),
    ("C:\\Windows\\Fonts\\tahomabd.ttf", "TahomaBd"),
    (os.path.join(_FONTS_DIR, "Arabic-Bold.ttf"), "ResCaseArFontBd"),
]

_MARGIN_CM = 2.0


def _pick_font(candidates: list[tuple[str, str]], fallback: str = "Helvetica") -> str:
    """غلاف رقيق حول services/pdf_arabic.py::pick_font — المصدر الموحّد.
    قوائم الخطوط (_FONT_CANDIDATES) تبقى في كل ملف كما هي."""
    from services.pdf_arabic import pick_font as _shared_pick_font
    return _shared_pick_font(candidates, fallback)


def _ar(text) -> str:
    """غلاف رقيق حول services/pdf_arabic.py::ar — المصدر الموحّد.
    (كانت نسخة مستقلة؛ انظر شرح سبب التوحيد في ذلك الملف.)"""
    from services.pdf_arabic import ar as _shared_ar
    return _shared_ar(text)


def _ar_wrap(text, font_name: str, font_size: float, max_width_pts: float) -> str:
    """غلاف رقيق حول services/pdf_arabic.py::ar_wrap — المصدر الموحّد."""
    from services.pdf_arabic import ar_wrap as _shared_ar_wrap
    return _shared_ar_wrap(text, font_name, font_size, max_width_pts)


def _colors():
    from reportlab.lib import colors
    return {
        "primary":   colors.HexColor("#37474F"),
        "light_bg":  colors.HexColor("#ECEFF1"),
        "zebra":     colors.HexColor("#F7F8F9"),
        "grid":      colors.HexColor("#CCCCCC"),
        "text_dark": colors.HexColor("#212121"),
        "text_gray": colors.HexColor("#777777"),
        "white":     colors.white,
        "frame":     colors.HexColor("#333333"),
    }


def _classify_attachment(data: bytes | None) -> str:
    """يفرّق بين ملف PDF حقيقي (يُدمَج كصفحات كاملة لاحقاً — Form C
    الرسمية غالباً PDF لا صورة) وصورة (تُضمَّن مباشرة داخل النص) وأي نوع
    آخر غير مدعوم للمعاينة داخل هذا الملف. لا يعتمد على امتداد الملف
    (غير متوفر أصلاً من Telegram file_id) بل على محتوى البايتات نفسها."""
    if not data:
        return "none"
    if data[:5] == b"%PDF-":
        return "pdf"
    try:
        from reportlab.lib.utils import ImageReader

        reader = ImageReader(io.BytesIO(data))
        iw, ih = reader.getSize()
        if iw and ih:
            return "image"
    except Exception:
        pass
    return "unknown"


def _embed_image(img_bytes: bytes, max_w_pts: float, max_h_pts: float):
    """يبني عنصر Image محافِظاً على نسبة الأبعاد ضمن الحد الأقصى
    المُعطى، أو None إن تعذّرت قراءة البايتات فعلياً رغم تصنيفها صورة."""
    try:
        from reportlab.lib.utils import ImageReader
        from reportlab.platypus import Image

        reader = ImageReader(io.BytesIO(img_bytes))
        iw, ih = reader.getSize()
        if not iw or not ih:
            return None
        scale = min(max_w_pts / iw, max_h_pts / ih, 1.0)
        return Image(io.BytesIO(img_bytes), width=iw * scale, height=ih * scale)
    except Exception as exc:
        logger.warning(f"[residency_case_pdf] embed image failed: {exc}")
        return None


def build_case_pdf(case: dict) -> io.BytesIO:
    """
    case = {
        "root_id": int, "case_no": str, "patient_name": str,
        "companion_count": int, "created_at": str,
        "people": [
            {
                "name": str, "role": str,               # "المريض" | "مرافق"
                "status_text": str,                       # نص الحالة الجاهز (أيقونة + تسمية)
                "photo_bytes": bytes | None,               # None = فئة "الصورة الشخصية" غير مطلوبة
                "expiry_date": str,                        # قد تكون فارغة (معلومة نصّية دائماً)
                "arrival_docs": {                            # مفاتيح المطلوب فقط منها — الغائب لا يُعرَض إطلاقاً
                    "passport": bytes | None, "visa": bytes | None, "tickets": bytes | None,
                },
                "residence_doc": {                           # None = فئة "صورة الإقامة" غير مطلوبة
                    "source": "من الوصول" | "إصدار رسمي" | None,  # None = مطلوبة لكن لا مصدر لدى الشخص
                    "date": str, "file_bytes": bytes | None,
                } | None,
                "documents": [{"label": str, "file_bytes": bytes | None}],
            }, ...
        ],
    }
    """
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import cm
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.enums import TA_RIGHT, TA_CENTER
    from reportlab.platypus import (
        SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, KeepTogether, PageBreak,
    )

    C = _colors()
    FN = _pick_font(_FONT_CANDIDATES)
    FNB = _pick_font(_FONT_BOLD_CANDIDATES, FN)

    margin = _MARGIN_CM * cm
    content_width = A4[0] - (2 * margin)

    def S(name, **kw):
        kw.setdefault("fontName", FN)
        return ParagraphStyle(name, **kw)

    ST = {
        "title":  S("title", fontSize=17, leading=22, alignment=TA_CENTER, textColor=C["primary"], fontName=FNB),
        "h2":     S("h2",    fontSize=13, leading=17, alignment=TA_RIGHT,  textColor=C["primary"], fontName=FNB),
        "body":   S("body",  fontSize=10, leading=15, alignment=TA_RIGHT,  textColor=C["text_dark"]),
        "body_b": S("bodyb", fontSize=10, leading=15, alignment=TA_RIGHT,  textColor=C["text_dark"], fontName=FNB),
        "th":     S("th",    fontSize=9,  leading=12, alignment=TA_CENTER, textColor=C["text_dark"], fontName=FNB),
        "td_c":   S("tdc",   fontSize=9,  leading=12, alignment=TA_CENTER, textColor=C["text_dark"]),
        # ⚠️ كان TA_CENTER: أسطر مثل "لا توجد إقامة مرفوعة." تظهر في وسط
        # الصفحة وسط نصّ كلّه يمينيّ — تبدو تائهة وغير مرتبطة بعنوانها.
        "note":   S("note",  fontSize=9,  leading=12, alignment=TA_RIGHT, textColor=C["text_gray"]),
        "note_c": S("notec", fontSize=9,  leading=12, alignment=TA_CENTER, textColor=C["text_gray"]),
        "title_w": S("titlew", fontSize=18, leading=23, alignment=TA_CENTER, textColor=C["white"], fontName=FNB),
        "bar":    S("bar",   fontSize=13, leading=17, alignment=TA_RIGHT,  textColor=C["white"], fontName=FNB),
        "sec":    S("sec",   fontSize=11.5, leading=15, alignment=TA_RIGHT, textColor=C["primary"], fontName=FNB),
        "cap_meta": S("capm", fontSize=9.5, leading=13, alignment=0, textColor=C["text_dark"]),
        "cap_key":  S("capk", fontSize=9, leading=13, alignment=TA_RIGHT, textColor=C["text_gray"]),
        "cap":    S("cap",   fontSize=10, leading=13, alignment=TA_RIGHT,  textColor=C["text_dark"], fontName=FNB),
        "th_w":   S("thw",   fontSize=9,  leading=12, alignment=TA_CENTER, textColor=C["white"], fontName=FNB),
        "td_r":   S("tdr",   fontSize=10, leading=13, alignment=TA_RIGHT,  textColor=C["text_dark"]),
        "td_lbl": S("tdl",   fontSize=9.5, leading=13, alignment=TA_RIGHT, textColor=C["primary"], fontName=FNB),
    }

    def P(txt, style_key="body") -> Paragraph:
        return Paragraph(_ar(txt), ST[style_key])

    def P_wrap(txt, style_key, max_width_pts) -> Paragraph:
        style = ST[style_key]
        usable_width = max(max_width_pts - 10, 20)
        wrapped = _ar_wrap(txt, style.fontName, style.fontSize, usable_width)
        return Paragraph(wrapped, style)

    def _on_page(canvas, doc):
        canvas.saveState()
        w, h = A4
        frame_margin = 0.5 * cm
        canvas.setStrokeColor(C["frame"])
        canvas.setLineWidth(0.6)
        canvas.rect(frame_margin, frame_margin, w - 2 * frame_margin, h - 2 * frame_margin, fill=0, stroke=1)
        canvas.setFillColor(C["text_gray"])
        canvas.setFont(FN, 8)
        canvas.drawRightString(w - 1.8 * cm, 0.7 * cm, _ar(f"صفحة {doc.page}"))
        canvas.restoreState()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        leftMargin=margin, rightMargin=margin,
        topMargin=margin, bottomMargin=margin,
    )
    story = []

    def _clean_status(text) -> str:
        """«تم التقديم(قيد الانتظار)» ⇒ «تم التقديم — قيد الانتظار».
        ⚠️ الأقواس الملاصقة لنص عربي تنقلب بخوارزمية bidi فتظهر في الطباعة
        «(الحالة الحالية: تم التقديم)قيد الانتظار» — رُصِد في ملف حقيقي."""
        t = re.sub(r"\s*\(([^)]*)\)\s*", r" — \1 ", str(text or ""))
        return re.sub(r"\s+", " ", t).strip(" —")

    def _bar(text, style_key="bar", bg=None, pad=6):
        """شريط عنوان ملوَّن بعرض الصفحة."""
        t = Table([[P(text, style_key)]], colWidths=[content_width])
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), bg or C["primary"]),
            ("TOPPADDING", (0, 0), (-1, -1), pad), ("BOTTOMPADDING", (0, 0), (-1, -1), pad),
            ("RIGHTPADDING", (0, 0), (-1, -1), 8), ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ]))
        return t

    def _section_title(text):
        """عنوان قسم داخل ملف الشخص: نص غامق بخط سفلي."""
        t = Table([[P(text, "sec")]], colWidths=[content_width])
        t.setStyle(TableStyle([
            ("LINEBELOW", (0, 0), (-1, -1), 1.2, C["primary"]),
            ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("RIGHTPADDING", (0, 0), (-1, -1), 2), ("LEFTPADDING", (0, 0), (-1, -1), 2),
        ]))
        return t

    def _kv_table(rows, width, label_ratio=0.38):
        """جدول «عنوان | قيمة» — العنوان يمين (عمود أخير) بخلفية رمادية."""
        lw = width * label_ratio
        data = [[P_wrap(v if v not in (None, "") else "—", "td_r", width - lw), P(k, "td_lbl")]
                for k, v in rows]
        t = Table(data, colWidths=[width - lw, lw])
        t.setStyle(TableStyle([
            ("BACKGROUND", (1, 0), (1, -1), C["light_bg"]),
            ("GRID", (0, 0), (-1, -1), 0.4, C["grid"]),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6), ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ]))
        return t

    # ── الصفحة الأولى: الرأس + بيانات الحالة + الملخّص ─────────────────────────
    story.append(_bar(f"ملف الحالة رقم {case.get('case_no', '')}", "title_w", pad=10))
    story.append(Spacer(1, 0.4 * cm))
    half = content_width / 2
    info_l = _kv_table([("عدد المرافقين", str(case.get("companion_count", 0))),
                        ("تاريخ الإصدار", case.get("created_at", ""))], half - 0.2 * cm)
    info_r = _kv_table([("اسم المريض", case.get("patient_name", "")),
                        ("رقم الحالة", str(case.get("case_no", "")))], half - 0.2 * cm)
    grid = Table([[info_l, info_r]], colWidths=[half, half])
    grid.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                              ("LEFTPADDING", (0, 0), (-1, -1), 0),
                              ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    story.append(grid)
    story.append(Spacer(1, 0.6 * cm))

    people = case.get("people", [])
    photo_max = (4.2 * cm, 5.0 * cm)
    # صور الوثائق: عرض ثابت تقريباً وارتفاع أقصى 9.5سم (انظر قياسات سابقة —
    # الارتفاع الأكبر يصنع صفحات شبه فارغة).
    file_max = (content_width - 1.0 * cm, 9.5 * cm)

    pdf_attachments: list[tuple[str, bytes]] = []

    def _doc_box(label: str, data: bytes | None, person_name: str, meta: list | None = None):
        """كل وثيقة في إطار: شريط تسمية رمادي فوق محتواها (صورة/ملاحظة).
        يُعاد كـKeepTogether فلا تنفصل التسمية عن صورتها أبداً."""
        kind = _classify_attachment(data)
        body = None
        if kind == "image":
            img = _embed_image(data, *file_max)
            if img is not None:
                img.hAlign = "CENTER"
                body = img
            else:
                body = P("تعذّر عرض الصورة — راجعها داخل البوت", "note_c")
        elif kind == "pdf":
            pdf_attachments.append((f"{person_name} — {label}", data))
            body = P("ملف PDF — صفحاته مرفقة في نهاية هذا الملف", "note_c")
        elif kind == "none":
            body = P("لا يوجد ملف مرفوع بعد", "note_c")
        else:
            body = P("نوع ملف غير مدعوم للمعاينة — راجعه داخل البوت", "note_c")
        # التاريخ في خلية مستقلة يسار شريط التسمية — دمجه بالنص العربي مع
        # الشرطات كان يقلبه («2026-08-27-» بدل «27-08-2026»).
        # ⚠️ وكل (عنوان، تاريخ) في خليتين منفصلتين: التاريخ وحده في خلية يُعرَض
        # سليماً، أما ملاصقاً لنص عربي فتقلبه bidi مقاطعَ («2026-11-25»).
        meta = meta or []
        cap_row = []
        for k, v in reversed(meta):
            cap_row += [P(v or "—", "cap_meta"), P(k, "cap_key")]
        cap_row.append(P(label, "cap"))
        meta_w = 5.0 * cm * len(meta)
        widths = []
        for _ in meta:
            widths += [2.6 * cm, 2.4 * cm]
        widths.append(content_width - meta_w)
        t = Table([cap_row, [body] + [""] * (len(cap_row) - 1)], colWidths=widths)
        t.setStyle(TableStyle([
            ("SPAN", (0, 1), (-1, 1)),
            ("VALIGN", (0, 0), (-1, 0), "MIDDLE"),
            ("BOX", (0, 0), (-1, -1), 0.6, C["grid"]),
            ("BACKGROUND", (0, 0), (-1, 0), C["light_bg"]),
            ("LINEBELOW", (0, 0), (-1, 0), 0.4, C["grid"]),
            ("ALIGN", (0, 1), (-1, 1), "CENTER"),
            ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 8), ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ]))
        # ⚠️ قائمة لا KeepTogether: يُغلَّف مرة واحدة في `_section`. تداخل
        # KeepTogether داخل KeepTogether كان يدفع القسم كله لصفحة جديدة رغم
        # اتساع المكان (صفحة الشخص الأولى بقيت شبه فارغة — قِيس فعلياً).
        return [t, Spacer(1, 0.3 * cm)]

    def _section(title: str, boxes: list) -> list:
        """عنوان القسم مقروناً بأول وثيقة فيه — لا يبقى عنوان معلَّقاً أسفل
        صفحة؛ وكل وثيقة بعدها مقرونة بتسميتها (الجدول نفسه قد ينكسر بين
        صفّ التسمية وصفّ الصورة لولا ذلك)."""
        head = _section_title(title)
        if not boxes:
            return [head, Spacer(1, 0.3 * cm)]
        if not isinstance(boxes[0], list):          # سطر ملاحظة لا إطار
            return [KeepTogether([head, Spacer(1, 0.15 * cm), boxes[0]]), Spacer(1, 0.4 * cm)]
        first = boxes[0]
        out = [KeepTogether([head, Spacer(1, 0.2 * cm)] + first)]
        for b in boxes[1:]:
            out.append(KeepTogether(b) if isinstance(b, list) else b)
        return out

    _ARRIVAL_ORDER = [("passport", "جواز السفر"), ("visa", "التأشيرة"),
                      ("tickets", "التذاكر")]

    def _same_bytes(a, b) -> bool:
        """مقارنة بالمحتوى — الصورة الشخصية قد تكون مرفوعة أيضاً كوثيقة."""
        return bool(a) and bool(b) and len(a) == len(b) and a == b

    def _is_photo_label(label: str) -> bool:
        t = (label or "").replace("ة", "ه")
        return "شخصي" in t and "صور" in t

    # ── تجهيز بيانات كل شخص (الصورة/الوثائق) قبل الرسم — يحتاجها الملخّص أيضاً ──
    prepared = []
    for person in people:
        _photo_on = person.get("photo_selected", True)
        _docs_on = person.get("docs_selected", True)
        photo_bytes = person.get("photo_bytes")
        _docs_all = list(person.get("documents", []))
        # الصورة قد تكون مرفوعة كوثيقة بدل حقل الصورة ⇒ تُرقّى (إن اختيرت)
        if _photo_on and photo_bytes is None:
            for _d in _docs_all:
                if _is_photo_label(_d.get("label", "")) and _d.get("file_bytes"):
                    photo_bytes = _d["file_bytes"]
                    break
        kept = [d for d in _docs_all
                if not (photo_bytes is not None and (
                    _same_bytes(d.get("file_bytes"), photo_bytes)
                    or _is_photo_label(d.get("label", ""))))]
        # Form C أولاً ثم البقية بترتيب إضافتها
        kept.sort(key=lambda d: 0 if (d.get("doc_type") == "form_c"
                                      or "form c" in (d.get("label", "") or "").lower()) else 1)
        prepared.append((person, _photo_on, _docs_on, photo_bytes, kept))

    # ── جدول الملخّص (الصفحة الأولى) ──────────────────────────────────────────
    REVERSED_LABELS = ["عدد الوثائق", "آخر إصدار", "حالة الإقامة", "الصفة", "الشخص"]
    col_pct = {"عدد الوثائق": 0.13, "آخر إصدار": 0.17, "حالة الإقامة": 0.27, "الصفة": 0.13, "الشخص": 0.30}
    col_widths = [content_width * col_pct[lbl] for lbl in REVERSED_LABELS]
    table_data = [[P(lbl, "th_w") for lbl in REVERSED_LABELS]]
    for person, _p_on, _docs_on, _pb, kept in prepared:
        _rdoc = person.get("residence_doc")
        last_issue = (_rdoc.get("date") if _rdoc and _rdoc.get("source") else None) or "—"
        # «0» كذب إن لم تُطلَب فئة الوثائق أصلاً ⇒ «—»
        _docs_n = str(len(person.get("documents", []))) if _docs_on else "—"
        table_data.append([
            P(_docs_n, "td_c"), P(last_issue, "td_c"),
            P_wrap(_clean_status(person.get("status_text", "")), "td_c", col_widths[2]),
            P(person["role"], "td_c"),
            P_wrap(person["name"], "td_c", col_widths[4]),
        ])
    t = Table(table_data, colWidths=col_widths, hAlign="CENTER", repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), C["primary"]),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [C["white"], C["zebra"]]),
        ("GRID", (0, 0), (-1, -1), 0.4, C["grid"]),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5), ("LEFTPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(_section_title("ملخّص الحالة"))
    story.append(Spacer(1, 0.25 * cm))
    story.append(t)

    # ── ملف كل شخص: يبدأ بصفحة جديدة ─────────────────────────────────────────
    for idx, (person, _photo_on, _docs_on, photo_bytes, kept) in enumerate(prepared, start=1):
        story.append(PageBreak())
        story.append(_bar(f"{idx}. {person['name']} — {person['role']}", "bar"))
        story.append(Spacer(1, 0.35 * cm))

        # (1) بطاقة: الصورة الشخصية يميناً + جدول البيانات يساراً
        _rdoc = person.get("residence_doc")
        last_issue = (_rdoc.get("date") if _rdoc and _rdoc.get("source") else None) or "—"
        rows = [("الصفة", person["role"]),
                ("الحالة الحالية", _clean_status(person.get("status_text", "")))]
        if person.get("expiry_date"):
            rows.append(("انتهاء الإقامة الحالية", person["expiry_date"]))
        rows.append(("آخر إصدار", last_issue))
        if _docs_on:
            rows.append(("عدد الوثائق", str(len(kept))))

        photo_w = 4.8 * cm
        img = (_embed_image(photo_bytes, *photo_max)
               if (_photo_on and _classify_attachment(photo_bytes) == "image") else None)
        if not _photo_on:
            info = _kv_table(rows, content_width)
            story.append(info)
        else:
            if img is not None:
                img.hAlign = "CENTER"
                photo_cell = [img, Spacer(1, 0.1 * cm), P("الصورة الشخصية", "note_c")]
            elif photo_bytes:
                # موجودة لكن ليست صورة قابلة للتضمين (PDF مثلاً) ⇒ تُرفق آخر الملف
                if _classify_attachment(photo_bytes) == "pdf":
                    pdf_attachments.append((f"{person['name']} — الصورة الشخصية", photo_bytes))
                photo_cell = P("الصورة الشخصية مرفقة كملف", "note_c")
            else:
                photo_cell = P("لا توجد صورة شخصية", "note_c")
            info = _kv_table(rows, content_width - photo_w - 0.3 * cm)
            card = Table([[info, photo_cell]],
                         colWidths=[content_width - photo_w, photo_w])
            card.setStyle(TableStyle([
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("ALIGN", (1, 0), (1, 0), "CENTER"),
                ("BOX", (1, 0), (1, 0), 0.6, C["grid"]),
                ("LEFTPADDING", (0, 0), (0, 0), 0), ("RIGHTPADDING", (0, 0), (0, 0), 0),
                ("TOPPADDING", (1, 0), (1, 0), 4), ("BOTTOMPADDING", (1, 0), (1, 0), 4),
            ]))
            story.append(card)
        story.append(Spacer(1, 0.5 * cm))

        # (2) وثائق الوصول: جواز ← تأشيرة ← تذاكر
        arrival_docs = person.get("arrival_docs") or {}
        if arrival_docs:
            boxes = [_doc_box(label, arrival_docs.get(key), person["name"])
                     for key, label in _ARRIVAL_ORDER if key in arrival_docs]
            story.extend(_section("وثائق الوصول", boxes))

        # (3) آخر إقامة مرفوعة
        residence_doc = person.get("residence_doc")
        if residence_doc is not None:
            if residence_doc.get("source"):
                _date = residence_doc.get("date") or "—"
                boxes = [_doc_box(f"صورة الإقامة ({residence_doc['source']})",
                                  residence_doc.get("file_bytes"), person["name"],
                                  meta=[("تاريخ الإصدار:", _date)])]
            else:
                boxes = [_doc_box("صورة الإقامة", None, person["name"])]
            story.extend(_section("الإقامة (الأحدث)", boxes))

        # (3-ب) الإصدارات السابقة — عند طلبها فقط («طُلِبت ولا يوجد» تُذكَر صراحةً)
        if person.get("prevres_selected"):
            _prev = person.get("prev_issuances") or []
            if not _prev:
                story.extend(_section("الإصدارات السابقة", [P("لا توجد إصدارات سابقة محفوظة.", "note")]))
            else:
                boxes = [_doc_box(f"إقامة سابقة {_i}", _iss.get("file_bytes"), person["name"],
                                  meta=[("صدرت:", _iss.get("date")), ("تنتهي:", _iss.get("expiry"))])
                         for _i, _iss in enumerate(_prev, start=1)]
                story.extend(_section(f"الإصدارات السابقة ({len(_prev)})", boxes))

        # (4) Form C ثم بقية الوثائق
        if _docs_on:
            if not kept:
                story.extend(_section("الوثائق (0)", [P("لا توجد وثائق مضافة.", "note")]))
            else:
                boxes = [_doc_box(d["label"], d.get("file_bytes"), person["name"]) for d in kept]
                story.extend(_section(f"الوثائق ({len(kept)})", boxes))


    doc.build(story, onFirstPage=_on_page, onLaterPages=_on_page)
    buf.seek(0)

    if not pdf_attachments:
        logger.info(f"[residency_case_pdf] built  root_id={case.get('root_id')}  people={len(people)}  size={buf.getbuffer().nbytes:,}  pdf_attachments=0")
        return buf

    # ── دمج صفحات مرفقات PDF الحقيقية في نهاية الملف ──────────────────────────
    from pypdf import PdfReader, PdfWriter
    from reportlab.pdfgen import canvas as canvas_mod

    def _divider_page_bytes(label: str) -> bytes:
        """صفحة كاملة لعبارة تعريف — تُستعمَل **فقط** حين لا توجد صفحة
        محتوى حقيقية لدمج شريط عليها (المرفق تعذّر فتحه أصلاً). ليست
        الحالة الشائعة — انظر `_stamp_attachment_banner` لتلك."""
        dbuf = io.BytesIO()
        c = canvas_mod.Canvas(dbuf, pagesize=A4)
        w, h = A4
        c.setFont(FNB, 15)
        c.setFillColor(C["primary"])
        c.drawCentredString(w / 2, h / 2 + 0.4 * cm, _ar("📎 مرفق"))
        c.setFont(FN, 12)
        c.setFillColor(C["text_dark"])
        c.drawCentredString(w / 2, h / 2 - 0.4 * cm, _ar(label))
        c.showPage()
        c.save()
        dbuf.seek(0)
        return dbuf.getvalue()

    _BANNER_H = 1.15 * cm

    def _stamp_attachment_banner(first_page, label: str) -> None:
        """يعرّف صاحب المرفق بشريط رأس ضيّق على أول صفحة منه — بدل صفحة
        A4 كاملة لسطرين (كانت تصنع ٤ صفحات فارغة من ١١ في ملف اختباري
        حقيقي: إقامة+Form C لكل من مريض ومرافقه، أُبلِغ عنه صراحةً).

        ⚠️ **لا يُغطّى أي جزء من المستند الأصلي**: القماش (mediabox) يُوسَّع
        لأعلى بمقدار الشريط فقط قبل الدمج. الإحداثيات في PDF تنبت من
        الزاوية السفلى اليسرى، فالمحتوى القائم (0..ph) يبقى في مكانه
        تماماً، والمساحة الجديدة (ph..ph+الشريط) تظهر **فوقه** فارغة —
        فيُرسَم الشريط فيها حصراً بلا تراكب مع أي جزء من الوثيقة الأصلية
        (ختم رسمي، رأسية حكومية، ونحوها). جُرِّب فعلياً بمقارنة محتوى
        الصفحة قبل وبعد — سليم بايتاً بايت.
        """
        pw = float(first_page.mediabox.width)
        ph = float(first_page.mediabox.height)
        new_h = ph + _BANNER_H

        obuf = io.BytesIO()
        c = canvas_mod.Canvas(obuf, pagesize=(pw, new_h))
        c.setFillColor(C["primary"])
        c.rect(0, ph, pw, _BANNER_H, stroke=0, fill=1)
        c.setFont(FNB, 10.5)
        c.setFillColor(C["white"])
        c.drawCentredString(pw / 2, ph + _BANNER_H / 2 - 0.13 * cm, _ar(f"📎 {label}"))
        c.showPage()
        c.save()
        obuf.seek(0)

        first_page.mediabox.upper_right = (pw, new_h)
        if first_page.cropbox is not None:
            first_page.cropbox.upper_right = (pw, new_h)
        first_page.merge_page(PdfReader(obuf).pages[0])

    writer = PdfWriter()
    for page in PdfReader(buf).pages:
        writer.add_page(page)

    for label, raw in pdf_attachments:
        try:
            pages = list(PdfReader(io.BytesIO(raw)).pages)
            if not pages:
                raise ValueError("PDF بلا صفحات")
        except Exception as exc:
            logger.warning(f"[residency_case_pdf] failed to merge pdf attachment {label!r}: {exc}")
            for page in PdfReader(io.BytesIO(_divider_page_bytes(f"{label} — تعذّر فتح الملف"))).pages:
                writer.add_page(page)
            continue

        _stamp_attachment_banner(pages[0], label)
        for page in pages:
            writer.add_page(page)

    out = io.BytesIO()
    writer.write(out)
    out.seek(0)
    logger.info(f"[residency_case_pdf] built  root_id={case.get('root_id')}  people={len(people)}  size={out.getbuffer().nbytes:,}  pdf_attachments={len(pdf_attachments)}")
    return out
