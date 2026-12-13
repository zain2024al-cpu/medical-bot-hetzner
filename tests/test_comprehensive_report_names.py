"""التقرير الشامل: أسماء المرضى في جدول التفاصيل كاملة وبترتيب أسطر صحيح."""
from datetime import date

import fitz

from services.comprehensive_report_pdf import build_comprehensive_pdf
from services.reports_repository import compute_stats


def _pdf(reps):
    raw = build_comprehensive_pdf(reps, compute_stats(reps), "نوفمبر 2026").getvalue()
    return fitz.open(stream=raw, filetype="pdf")


def test_long_patient_name_not_truncated_and_lines_in_order():
    name = "عبده حسين حسين علي مبخوت"
    reps = [{"report_date": date(2026, 11, 2), "patient_name": name,
             "hospital_name": "Aster Whitefield Hospital, Bangalore",
             "department": "العلاج الطبيعي والتأهيل", "doctor_name": "Dr. Aravind P R",
             "medical_action": "استشارة أخيرة", "doctor_decision": "التشخيص النهائي: متابعة."}]
    d = _pdf(reps)
    page = d[-1]
    text = page.get_text()
    assert "…" not in text                                 # لا قصّ
    # كلمات الاسم كلها موجودة، وأسطره من الأعلى للأسفل بترتيب الاسم
    from arabic_reshaper import reshape
    words = name.split()
    tops = []
    for w in (words[0], words[-1]):
        hits = page.search_for(reshape(w)) or page.search_for(w)
        assert hits, w
        tops.append(min(h.y0 for h in hits))
    assert tops[0] <= tops[1]                               # «عبده» فوق «مبخوت»
