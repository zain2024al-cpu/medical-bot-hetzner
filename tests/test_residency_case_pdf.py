"""🖨️ ملف الحالة (الإقامات) — التخطيط المنظَّم (2026-12-12)."""
import io

import fitz
from PIL import Image
from reportlab.pdfgen import canvas

from services.residency_case_pdf import build_case_pdf


def _png(w=600, h=400, color=(120, 160, 200)):
    b = io.BytesIO()
    Image.new("RGB", (w, h), color).save(b, "PNG")
    return b.getvalue()


def _pdf():
    b = io.BytesIO()
    c = canvas.Canvas(b)
    c.drawString(100, 700, "FORM C")
    c.showPage()
    c.save()
    return b.getvalue()


def _text(pdf_bytes):
    return [p.get_text() for p in fitz.open(stream=pdf_bytes, filetype="pdf")]


def _case():
    return {"root_id": 1, "case_no": "5", "patient_name": "مريض", "companion_count": 1,
            "created_at": "25-11-2026", "people": [
                {"name": "مريض اختبار", "role": "المريض", "status_text": "تم التقديم(قيد الانتظار)",
                 "photo_bytes": _png(300, 400), "expiry_date": "29-09-2026",
                 "arrival_docs": {"passport": _png(), "visa": _png(), "tickets": None},
                 "residence_doc": {"source": "إصدار رسمي", "date": "27-08-2026", "file_bytes": _png(500, 700)},
                 "documents": [{"label": "Form C", "file_bytes": _pdf(), "doc_type": "form_c"}]},
                {"name": "مرافق اختبار", "role": "مرافق", "status_text": "نشط",
                 "photo_bytes": None, "arrival_docs": {}, "residence_doc": None, "documents": []},
            ]}


def test_layout_cover_then_one_page_per_person_then_pdf_attachment():
    pages = _text(build_case_pdf(_case()).getvalue())
    # غلاف + صفحة(ات) المريض + صفحة المرافق + صفحة Form C المدمَجة
    assert len(pages) >= 4
    assert "FORM C" in pages[-1]
    # كل شخص يبدأ بصفحة جديدة: الغلاف لا يحمل وثائق، والمرافق ليس في صفحات المريض
    assert not any("FORM C" in p for p in pages[:-1])


def test_dates_rendered_in_their_own_cells():
    joined = "".join(_text(build_case_pdf(_case()).getvalue()))
    for d in ("25-11-2026", "27-08-2026", "29-09-2026"):
        assert d in joined, d
