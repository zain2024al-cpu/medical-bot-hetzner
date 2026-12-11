# services/gs_movement_report.py
# 📊 تقرير حركة الخدمات العامة — الواصلون والمغادرون في فترة، PDF أو Excel.
#
# المحتوى لكل قسم (واصلون / مغادرون):
#   ١) ملخص يومي: التاريخ | المدينة | عدد المرضى | عدد المرافقين  (+ المجموع)
#   ٢) مجموع كل مدينة
#   ٣) الأسماء: التاريخ | المريض | المرافقون | المدينة
#
# ✅ نفس أسلوب services/residency_table_export.py المُثبت على الخادم:
# reportlab + services/pdf_arabic.py، والأعمدة **معكوسة صراحةً** في الـPDF
# (reportlab لا يعكس ترتيب أعمدة RTL)، وExcel يأخذ النص **خاماً** بلا
# إعادة تشكيل (Excel يتولّى العربية بنفسه).
#
# ⚠️ مصادر التاريخ:
#   • الواصل: `ArrivalPatient.arrival_date` (نص "dd/mm/YYYY" يُدخله المستخدم).
#     ⚠️ من **لا تاريخ وصول له** لا يدخل أرقام "الواصلون" إطلاقاً (قرار المالك
#     2026-12-11): يوم التسجيل في البوت ليس يوم الوصول — مرضى قدامى أُدخلوا
#     لاحقاً كانوا يظهرون كواصلين جدد. يُعرَضون في قسم مستقل
#     "واصلون بلا تاريخ وصول" بحسب **يوم تسجيلهم** (أسماء فقط، بلا ملخص).
#   • المغادر: `DepartureRecord.departure_date` (التاريخ المختار، من
#     2026-12-11)، وللسجلات الأقدم ⇒ `created_at` محوَّلاً لتوقيت الهند.
# ⚠️ المدينة: من `ArrivalPatient.city`؛ المغادرة ترثها عبر
# `arrival_patient_ids`. ما لا مدينة له ⇒ "غير محددة".

from __future__ import annotations

import io
import json
import logging
import os
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from modules.general_services.constants import CITY_UNKNOWN_LABEL

logger = logging.getLogger(__name__)

_IST = timedelta(hours=5, minutes=30)

_HERE = os.path.dirname(os.path.abspath(__file__))
_FONTS_DIR = os.path.normpath(os.path.join(_HERE, "..", "assets", "fonts"))
# الخط المضمَّن أولاً: هو الوحيد الموجود فعلاً على الخادم (Linux).
_FONT_CANDIDATES = [
    (os.path.join(_FONTS_DIR, "Arabic-Regular.ttf"), "GsRepAr"),
    ("C:\\Windows\\Fonts\\arial.ttf", "Arial"),
    ("C:\\Windows\\Fonts\\tahoma.ttf", "Tahoma"),
]
_FONT_BOLD_CANDIDATES = [
    (os.path.join(_FONTS_DIR, "Arabic-Bold.ttf"), "GsRepArBd"),
    ("C:\\Windows\\Fonts\\arialbd.ttf", "ArialBd"),
]

KIND_ARRIVALS = "arrivals"
KIND_DEPARTURES = "departures"
KIND_BOTH = "both"
KIND_ARRIVALS_UNDATED = "arrivals_undated"   # قسم داخلي، لا يُختار من القائمة

_KIND_TITLES = {
    KIND_ARRIVALS: "الواصلون",
    KIND_DEPARTURES: "المغادرون",
    KIND_ARRIVALS_UNDATED: "واصلون بلا تاريخ وصول",
}


# ─────────────────────────── البيانات ───────────────────────────

@dataclass
class MovementRow:
    """مريض واحد (واصل أو مغادر) مع مرافقيه."""
    day: date
    name: str
    city: str
    companions: list[str] = field(default_factory=list)


@dataclass
class Section:
    kind: str
    rows: list[MovementRow]

    @property
    def title(self) -> str:
        return _KIND_TITLES[self.kind]

    @property
    def undated(self) -> bool:
        """قسم "بلا تاريخ وصول": التاريخ فيه يوم التسجيل، ويُعرَض أسماءً فقط."""
        return self.kind == KIND_ARRIVALS_UNDATED

    @property
    def total_patients(self) -> int:
        return len(self.rows)

    @property
    def total_companions(self) -> int:
        return sum(len(r.companions) for r in self.rows)

    def daily_summary(self) -> list[tuple[date, str, int, int]]:
        """[(اليوم، المدينة، مرضى، مرافقون)] مرتّبة بالتاريخ ثم المدينة."""
        agg: dict[tuple[date, str], list[int]] = {}
        for r in self.rows:
            k = (r.day, r.city)
            a = agg.setdefault(k, [0, 0])
            a[0] += 1
            a[1] += len(r.companions)
        return [(d, c, v[0], v[1]) for (d, c), v in sorted(agg.items())]

    def city_totals(self) -> list[tuple[str, int, int]]:
        """[(المدينة، مرضى، مرافقون)] — الأكثر مرضى أولاً."""
        agg: dict[str, list[int]] = {}
        for r in self.rows:
            a = agg.setdefault(r.city, [0, 0])
            a[0] += 1
            a[1] += len(r.companions)
        return sorted(((c, v[0], v[1]) for c, v in agg.items()),
                      key=lambda t: (-t[1], t[0]))


def _to_local_day(dt: datetime | None) -> date | None:
    """created_at (UTC بلا منطقة) ⇒ يوم بتوقيت الهند."""
    if dt is None:
        return None
    return (dt + _IST).date()


def _parse_arrival_date(text: str | None) -> date | None:
    """"dd/mm/YYYY" (صيغة تدفق الواصلين) — وأي صيغة شائعة أخرى احتياطاً."""
    s = (text or "").strip()
    if not s:
        return None
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _city(value: str | None) -> str:
    return (value or "").strip() or CITY_UNKNOWN_LABEL


def collect_arrivals(start: date, end: date) -> Section:
    """من يقع **تاريخ وصوله** بين start وend (شاملاً الطرفين)."""
    return _collect_arrivals(start, end, undated=False)


def collect_arrivals_undated(start: date, end: date) -> Section:
    """من لا تاريخ وصول له ويقع **يوم تسجيله** (بتوقيت الهند) في الفترة."""
    return _collect_arrivals(start, end, undated=True)


def _collect_arrivals(start: date, end: date, *, undated: bool) -> Section:
    from db.session import SessionLocal
    from db.models import ArrivalPatient, ArrivalCompanion

    rows: list[MovementRow] = []
    with SessionLocal() as s:
        patients = s.query(ArrivalPatient).all()
        picked = []
        for p in patients:
            arrived = _parse_arrival_date(p.arrival_date)
            if undated:
                day = None if arrived else _to_local_day(p.created_at)
            else:
                day = arrived
            if day is not None and start <= day <= end:
                picked.append((p, day))

        comps_by_pid: dict[int, list[str]] = {}
        ids = [p.id for p, _ in picked]
        if ids:
            for c in (s.query(ArrivalCompanion)
                       .filter(ArrivalCompanion.patient_id.in_(ids))
                       .order_by(ArrivalCompanion.id.asc())):
                comps_by_pid.setdefault(c.patient_id, []).append(c.name or "—")

        for p, day in picked:
            rows.append(MovementRow(
                day=day,
                name=(p.name or "—").strip(),
                city=_city(getattr(p, "city", None)),
                companions=comps_by_pid.get(p.id, []),
            ))

    rows.sort(key=lambda r: (r.day, r.city, r.name))
    return Section(KIND_ARRIVALS_UNDATED if undated else KIND_ARRIVALS, rows)


def collect_departures(start: date, end: date) -> Section:
    """كل مغادر في سجلات مغادرة يقع تاريخها بين start وend."""
    from db.session import SessionLocal
    from db.models import ArrivalPatient, ArrivalCompanion, DepartureRecord

    rows: list[MovementRow] = []
    with SessionLocal() as s:
        records = []
        for rec in s.query(DepartureRecord).all():
            dep = getattr(rec, "departure_date", None)
            day = dep.date() if dep else _to_local_day(rec.created_at)
            if day is not None and start <= day <= end:
                records.append((rec, day))

        for rec, day in records:
            try:
                pids = [int(x) for x in json.loads(rec.arrival_patient_ids or "[]")]
            except (TypeError, ValueError):
                pids = []

            if not pids:
                # سجلات قديمة بنص حرّ بلا ربط بالواصلين: كل سطر اسم، بلا
                # مرافقين ولا مدينة (لا مصدر لهما).
                for line in (rec.patients_text or "").splitlines():
                    name = line.strip(" •-↳\t")
                    if name:
                        rows.append(MovementRow(day=day, name=name, city=CITY_UNKNOWN_LABEL))
                continue

            patients = {p.id: p for p in
                        s.query(ArrivalPatient).filter(ArrivalPatient.id.in_(pids))}
            comps: dict[int, list[str]] = {}
            for c in (s.query(ArrivalCompanion)
                       .filter(ArrivalCompanion.patient_id.in_(pids))
                       .order_by(ArrivalCompanion.id.asc())):
                comps.setdefault(c.patient_id, []).append(c.name or "—")

            for pid in pids:
                p = patients.get(pid)
                if p is None:
                    continue
                rows.append(MovementRow(
                    day=day,
                    name=(p.name or "—").strip(),
                    city=_city(getattr(p, "city", None)),
                    companions=comps.get(pid, []),
                ))

    rows.sort(key=lambda r: (r.day, r.city, r.name))
    return Section(KIND_DEPARTURES, rows)


def collect(kind: str, start: date, end: date) -> list[Section]:
    """الأقسام بترتيب العرض. قسم "بلا تاريخ وصول" يُلحَق بالواصلين فقط إن
    وُجد فيه أحد — لا يدخل في أرقام "الواصلون"."""
    out: list[Section] = []
    if kind in (KIND_ARRIVALS, KIND_BOTH):
        out.append(collect_arrivals(start, end))
        undated = collect_arrivals_undated(start, end)
        if undated.rows:
            out.append(undated)
    if kind in (KIND_DEPARTURES, KIND_BOTH):
        out.append(collect_departures(start, end))
    return out


def report_title(kind: str) -> str:
    if kind == KIND_ARRIVALS:
        return "تقرير الواصلين"
    if kind == KIND_DEPARTURES:
        return "تقرير المغادرين"
    return "تقرير الواصلين والمغادرين"


def period_label(start: date, end: date) -> str:
    if start == end:
        return start.isoformat()
    return f"من {start.isoformat()} إلى {end.isoformat()}"


# ───────────────────────────── PDF ──────────────────────────────

def build_pdf(sections: list[Section], title: str, start: date, end: date) -> io.BytesIO:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import (
        SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, KeepTogether,
    )

    from services.pdf_arabic import ar, ar_wrap, pick_font

    FN = pick_font(_FONT_CANDIDATES)
    FB = pick_font(_FONT_BOLD_CANDIDATES, fallback=FN)

    page = A4
    margin = 1.4 * cm
    content_w = page[0] - 2 * margin

    navy = colors.HexColor("#1F3864")
    head = ParagraphStyle("h", fontName=FB, fontSize=9.5, alignment=TA_CENTER,
                          textColor=navy, leading=12)
    cell = ParagraphStyle("c", fontName=FN, fontSize=9, alignment=TA_CENTER, leading=12)
    cell_b = ParagraphStyle("cb", parent=cell, fontName=FB)
    cell_r = ParagraphStyle("cr", parent=cell, alignment=TA_RIGHT)
    ttl = ParagraphStyle("t", fontName=FB, fontSize=16, alignment=TA_CENTER,
                         textColor=navy, leading=21)
    sub = ParagraphStyle("s", fontName=FN, fontSize=9.5, alignment=TA_CENTER,
                         textColor=colors.HexColor("#666666"), leading=13)
    h2 = ParagraphStyle("h2", fontName=FB, fontSize=12.5, alignment=TA_RIGHT,
                        textColor=navy, leading=17)
    h3 = ParagraphStyle("h3", fontName=FB, fontSize=10.5, alignment=TA_RIGHT,
                        textColor=colors.HexColor("#2E5597"), leading=14)

    def P(txt, st=cell, width=None):
        # ⚠️ مع عرض العمود: اللفّ قبل إعادة الترتيب (ar_wrap) — وإلا لفّ
        # reportlab نصاً معكوساً مسبقاً فظهرت أسطر المرافقين مقلوبة/مبعثرة
        # (تقرير الواصلين 2026-12-10: أول الأسماء ينزل للسطر الثاني).
        if width:
            return Paragraph(ar_wrap(str(txt), st.fontName, st.fontSize, width - 10), st)
        return Paragraph(ar(str(txt)), st)

    base_style = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DCE6F1")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#9BA5B4")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]
    total_fill = ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#F2F6FC"))

    def table(headers, rows, shares, *, total_row=None, right_cols=()):
        """الأعمدة بترتيب القراءة (يمين ← يسار) — تُعكَس هنا للـPDF."""
        widths = [content_w * s for s in shares]
        data = [list(reversed([P(h, head, w) for h, w in zip(headers, widths)]))]
        for r in rows:
            cells = [P(v, cell_r if i in right_cols else cell, widths[i]) for i, v in enumerate(r)]
            data.append(list(reversed(cells)))
        style = list(base_style)
        if total_row is not None:
            data.append(list(reversed([P(v, cell_b, w) for v, w in zip(total_row, widths)])))
            style.append(total_fill)
        t = Table(data, colWidths=[content_w * s for s in reversed(shares)],
                  hAlign="CENTER", repeatRows=1)
        t.setStyle(TableStyle(style))
        return t

    story = [
        Paragraph(ar(title), ttl),
        Spacer(1, 0.15 * cm),
        Paragraph(ar(f"الفترة: {period_label(start, end)}"
                     f"  ·  تاريخ الإصدار: {date.today().isoformat()}"), sub),
        Spacer(1, 0.4 * cm),
    ]

    for n, sec in enumerate(sections):
        if n:
            story.append(Spacer(1, 0.6 * cm))
        # بلا إيموجي: خطوط الخادم لا تملك رموزه فتظهر مربعات في الـPDF
        story.append(Paragraph(ar(sec.title), h2))
        story.append(Paragraph(ar(f"إجمالي المرضى: {sec.total_patients}"
                                  f"  ·  إجمالي المرافقين: {sec.total_companions}"
                                  f"  ·  الإجمالي: {sec.total_patients + sec.total_companions}"), sub))
        story.append(Spacer(1, 0.25 * cm))

        if not sec.rows:
            story.append(Paragraph(ar("لا توجد سجلات في هذه الفترة."), sub))
            continue

        if sec.undated:
            story.append(Paragraph(ar(
                "سُجِّلوا في البوت بلا تاريخ وصول، فلا يدخلون في أرقام الواصلين أعلاه. "
                "التاريخ هنا يوم التسجيل في البوت لا يوم الوصول."), sub))
            story.append(Spacer(1, 0.15 * cm))
            story.append(table(
                ["م", "تاريخ التسجيل", "المريض", "المرافقون", "المدينة"],
                [[i, r.day.isoformat(), r.name,
                  "، ".join(r.companions) if r.companions else "—", r.city]
                 for i, r in enumerate(sec.rows, start=1)],
                [0.06, 0.15, 0.30, 0.33, 0.16],
                right_cols=(2, 3),
            ))
            continue

        # ١) الملخص اليومي
        story.append(Paragraph(ar("الملخص اليومي"), h3))
        story.append(Spacer(1, 0.1 * cm))
        story.append(table(
            ["التاريخ", "المدينة", "عدد المرضى", "عدد المرافقين"],
            [[d.isoformat(), c, p, k] for d, c, p, k in sec.daily_summary()],
            [0.28, 0.32, 0.20, 0.20],
            total_row=["المجموع", "", sec.total_patients, sec.total_companions],
        ))
        story.append(Spacer(1, 0.3 * cm))

        # ٢) حسب المدينة
        story.append(KeepTogether([
            Paragraph(ar("حسب المدينة"), h3),
            Spacer(1, 0.1 * cm),
            table(["المدينة", "عدد المرضى", "عدد المرافقين"],
                  [[c, p, k] for c, p, k in sec.city_totals()],
                  [0.46, 0.27, 0.27]),
        ]))
        story.append(Spacer(1, 0.3 * cm))

        # ٣) الأسماء
        story.append(Paragraph(ar("الأسماء"), h3))
        story.append(Spacer(1, 0.1 * cm))
        story.append(table(
            ["م", "التاريخ", "المريض", "المرافقون", "المدينة"],
            [[i, r.day.isoformat(), r.name,
              "، ".join(r.companions) if r.companions else "—", r.city]
             for i, r in enumerate(sec.rows, start=1)],
            [0.06, 0.15, 0.30, 0.33, 0.16],
            right_cols=(2, 3),
        ))

    def _footer(canvas, doc_):
        canvas.saveState()
        canvas.setFont(FN, 8)
        canvas.setFillColor(colors.HexColor("#888888"))
        canvas.drawRightString(page[0] - margin, 0.7 * cm, ar(f"صفحة {doc_.page}"))
        canvas.restoreState()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=page, leftMargin=margin, rightMargin=margin,
                            topMargin=margin, bottomMargin=1.4 * cm,
                            title=title, author="General Services")
    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    buf.seek(0)
    return buf


# ───────────────────────────── Excel ─────────────────────────────

def build_excel(sections: list[Section], title: str, start: date, end: date) -> io.BytesIO:
    """⚠️ النص **خام** هنا — Excel يتولّى العربية؛ إعادة التشكيل تفكّك الحروف."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    thin = Side(style="thin", color="9BA5B4")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    right = Alignment(horizontal="right", vertical="center", wrap_text=True)
    hdr_fill = PatternFill("solid", fgColor="DCE6F1")
    tot_fill = PatternFill("solid", fgColor="F2F6FC")

    wb = Workbook()
    wb.remove(wb.active)

    def new_sheet(name, ncols, subtitle):
        ws = wb.create_sheet(name[:31])
        ws.sheet_view.rightToLeft = True
        ws.append([title])
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=ncols)
        ws["A1"].font = Font(bold=True, size=14, color="1F3864")
        ws["A1"].alignment = center
        ws.append([subtitle])
        ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=ncols)
        ws["A2"].font = Font(size=9, color="666666")
        ws["A2"].alignment = center
        ws.append([])
        return ws

    def header(ws, cols):
        ws.append(cols)
        for c in ws[ws.max_row]:
            c.font = Font(bold=True, color="1F3864")
            c.fill = hdr_fill
            c.alignment = center
            c.border = border

    def row(ws, values, *, bold=False, right_cols=()):
        ws.append(values)
        for i, c in enumerate(ws[ws.max_row]):
            c.border = border
            c.alignment = right if i in right_cols else center
            if bold:
                c.font = Font(bold=True)
                c.fill = tot_fill

    def widths(ws, ws_widths):
        for i, w in enumerate(ws_widths, start=1):
            ws.column_dimensions[get_column_letter(i)].width = w

    period = f"الفترة: {period_label(start, end)}  ·  تاريخ الإصدار: {date.today().isoformat()}"

    for sec in sections:
        if sec.undated:
            ws = new_sheet(sec.title, 5,
                           f"{period}  ·  التاريخ = يوم التسجيل في البوت لا يوم الوصول"
                           f"  ·  لا يدخلون في أرقام الواصلين")
            header(ws, ["م", "تاريخ التسجيل", "المريض", "المرافقون", "المدينة"])
            for i, r in enumerate(sec.rows, start=1):
                row(ws, [i, r.day.isoformat(), r.name,
                         "، ".join(r.companions) if r.companions else "—", r.city],
                    right_cols=(2, 3))
            widths(ws, [6, 14, 30, 40, 16])
            ws.freeze_panes = "A5"
            ws.auto_filter.ref = f"A4:E{ws.max_row}"
            continue

        # ورقة الملخص: يومي + حسب المدينة
        ws = new_sheet(f"ملخص {sec.title}", 4,
                       f"{sec.title} — {period}  ·  مرضى: {sec.total_patients}"
                       f"  ·  مرافقون: {sec.total_companions}")
        header(ws, ["التاريخ", "المدينة", "عدد المرضى", "عدد المرافقين"])
        for d, c, p, k in sec.daily_summary():
            row(ws, [d.isoformat(), c, p, k])
        row(ws, ["المجموع", "", sec.total_patients, sec.total_companions], bold=True)
        ws.append([])
        header(ws, ["المدينة", "عدد المرضى", "عدد المرافقين", ""])
        ws.cell(row=ws.max_row, column=4).fill = PatternFill()
        ws.cell(row=ws.max_row, column=4).border = Border()
        for c, p, k in sec.city_totals():
            ws.append([c, p, k])
            for cl in ws[ws.max_row][:3]:
                cl.border = border
                cl.alignment = center
        widths(ws, [16, 22, 14, 16])

        # ورقة الأسماء
        ws = new_sheet(f"أسماء {sec.title}", 5, f"{sec.title} — {period}")
        header(ws, ["م", "التاريخ", "المريض", "المرافقون", "المدينة"])
        for i, r in enumerate(sec.rows, start=1):
            row(ws, [i, r.day.isoformat(), r.name,
                     "، ".join(r.companions) if r.companions else "—", r.city],
                right_cols=(2, 3))
        widths(ws, [6, 14, 30, 40, 16])
        ws.freeze_panes = "A5"
        if sec.rows:
            ws.auto_filter.ref = f"A4:E{ws.max_row}"

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def build_filename(kind: str, start: date, end: date, ext: str) -> str:
    label = {KIND_ARRIVALS: "الواصلين", KIND_DEPARTURES: "المغادرين"}.get(kind, "الواصلين_والمغادرين")
    span = start.isoformat() if start == end else f"{start.isoformat()}_{end.isoformat()}"
    return f"تقرير_{label}_{span}.{ext}"
