from services.pdf_arabic import pick_font


def test_windows_only_bold_list_falls_back_to_bundled_font():
    """على خادم لينكس لا توجد خطوط ويندوز ⇒ يجب ألا نسقط إلى Helvetica (مربعات)."""
    name = pick_font([("/nonexistent/tahomabd.ttf", "TahomaBd"),
                      ("/nonexistent/arialbd.ttf", "ArialBd")])
    assert name == "BundledArBd"


def test_regular_fallback():
    assert pick_font([("/nonexistent/x.ttf", "Tahoma")]) == "BundledAr"
