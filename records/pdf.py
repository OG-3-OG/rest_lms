"""
Transcript PDFs, drawn with ReportLab.

Three kinds:
- OFFICIAL: issued by the registrar to a third party, with a verification code and signature line.
- UNOFFICIAL: issued to the student, marked "Unofficial" on every page.
- PREVIEW: a staff working copy, marked "Not a transcript" on every page.
"""

from io import BytesIO

from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from xml.sax.saxutils import escape

from .models import RecordsSettings

OFFICIAL, UNOFFICIAL, PREVIEW = "official", "unofficial", "preview"
WATERMARK = {UNOFFICIAL: "UNOFFICIAL", PREVIEW: "NOT A TRANSCRIPT"}
TITLE = {OFFICIAL: "Official Transcript", UNOFFICIAL: "Unofficial Transcript", PREVIEW: "Academic Record (staff preview)"}
SCHOOL = "Redeeming Love School of Theology"
BRAND = colors.HexColor("#5b2a86")

styles = getSampleStyleSheet()
BODY = ParagraphStyle("body", parent=styles["Normal"], fontSize=9, leading=11)
SMALL = ParagraphStyle("small", parent=BODY, fontSize=7.5, leading=9, textColor=colors.HexColor("#52606d"))
HEAD = ParagraphStyle("head", parent=styles["Title"], fontSize=15, leading=18, textColor=BRAND, spaceAfter=2)
SUB = ParagraphStyle("sub", parent=BODY, alignment=TA_CENTER)
H2 = ParagraphStyle("h2", parent=styles["Heading2"], fontSize=10.5, leading=13, spaceBefore=8, spaceAfter=3, textColor=BRAND)


def p(text, style=BODY):
    return Paragraph(escape(str(text)).replace("\n", "<br/>"), style)


def _table(rows, widths, header=True, align_right_from=None):
    table = Table(rows, colWidths=widths, repeatRows=1 if header else 0, hAlign="LEFT")
    style = [
        ("FONT", (0, 0), (-1, -1), "Helvetica", 8.5),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
    ]
    if header:
        style += [("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8.5), ("LINEBELOW", (0, 0), (-1, 0), 0.5, colors.grey)]
    if align_right_from is not None:
        style.append(("ALIGN", (align_right_from, 0), (-1, -1), "RIGHT"))
    table.setStyle(TableStyle(style))
    return table


def _gpa(value):
    return f"{value:.2f}" if value is not None else "-"


def _summary_row(label, s):
    return [label, "", str(s.attempted), str(s.earned), str(s.gpa_credits), f"{s.quality_points:.1f}", _gpa(s.gpa)]


def render(transcript, mode=PREVIEW, request=None):
    """Returns the PDF as bytes."""
    settings = RecordsSettings.load()
    student = transcript.student
    issued = timezone.localtime(request.issued_at) if request and request.issued_at else timezone.localtime()
    buffer = BytesIO()

    def decorate(canvas, doc):
        canvas.saveState()
        width, height = LETTER
        if mode in WATERMARK:
            canvas.setFont("Helvetica-Bold", 54)
            canvas.setFillColor(colors.Color(0.36, 0.16, 0.53, alpha=0.08))
            canvas.translate(width / 2, height / 2)
            canvas.rotate(40)
            canvas.drawCentredString(0, 0, WATERMARK[mode])
            canvas.rotate(-40)
            canvas.translate(-width / 2, -height / 2)
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(colors.HexColor("#52606d"))
        left = f"{student.user.get_full_name() or student.user.username} · {student.student_number} · {TITLE[mode]}"
        if request and request.verification_code:
            left += f" · Verification code {request.verification_code}"
        canvas.drawString(0.6 * inch, 0.45 * inch, left)
        canvas.drawRightString(width - 0.6 * inch, 0.45 * inch, f"Page {doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(
        buffer, pagesize=LETTER, leftMargin=0.6 * inch, rightMargin=0.6 * inch, topMargin=0.55 * inch,
        bottomMargin=0.7 * inch, title=f"{TITLE[mode]} - {student.student_number}", author=SCHOOL,
    )
    story = [p(SCHOOL, HEAD)]
    if settings.school_address:
        story.append(p(settings.school_address, SUB))
    story += [p(TITLE[mode].upper(), SUB), Spacer(1, 8)]

    name = student.user.get_full_name() or student.user.username
    info = [
        [p("Student", SMALL), p(name), p("Student number", SMALL), p(student.student_number)],
        [p("Date of birth", SMALL), p(f"{student.date_of_birth:%B %-d, %Y}" if student.date_of_birth else "-"),
         p("Date issued", SMALL), p(f"{issued:%B %-d, %Y}")],
    ]
    if request and mode == OFFICIAL:
        info.append([p("Issued to", SMALL), p(request.recipient_name), p("Copies", SMALL), p(request.copies)])
    story.append(_table(info, [1.0 * inch, 2.6 * inch, 1.1 * inch, 2.5 * inch], header=False))

    # Programs and degrees conferred
    story.append(p("Programs", H2))
    rows = [["Program", "Status", "Started", "Conferred", "Honors"]]
    for e in transcript.enrollments:
        rows.append([
            p(e.program.name), e.get_status_display(), f"{e.started_on:%b %Y}" if e.started_on else "-",
            f"{e.completed_on:%B %-d, %Y}" if e.completed_on and e.status == "completed" else "-", e.honors or "-",
        ])
    if len(rows) == 1:
        rows.append(["No programs on record", "", "", "", ""])
    story.append(_table(rows, [2.9 * inch, 0.9 * inch, 0.8 * inch, 1.3 * inch, 1.3 * inch]))

    # Transfer and life-experience credit
    if transcript.transfer_credits:
        story.append(p("Transfer and life-experience credit (not in the RLST GPA)", H2))
        rows = [["Source", "Course at the other school", "RLST equivalent", "Grade", "Credits"]]
        for t in transcript.transfer_credits:
            rows.append([
                p("Life experience" if t.is_life_experience else t.institution), p(t.description or "-"),
                p(f"{t.course.code} {t.course.title}" if t.course else f"{t.get_level_display()} elective credit"),
                t.grade, str(t.credits),
            ])
        rows.append(["", "", "Total transfer credit", "", str(sum(t.credits for t in transcript.transfer_credits))])
        story.append(_table(rows, [1.6 * inch, 2.0 * inch, 2.3 * inch, 0.6 * inch, 0.7 * inch], align_right_from=4))

    # Coursework by term
    story.append(p("Redeeming Love School of Theology coursework", H2))
    widths = [0.8 * inch, 3.0 * inch, 0.6 * inch, 0.6 * inch, 0.65 * inch, 0.75 * inch, 0.8 * inch]
    if not transcript.terms:
        story.append(p("No courses on record."))
    for block in transcript.terms:
        rows = [[str(block.term), "Course title", "Grade", "Att.", "Earned", "Qual. pts", ""]]
        for a in block.attempts:
            mark = ""
            if a.replaced:
                mark = " (R)"
            elif a.is_retake:
                mark = " (retake)"
            rows.append([
                a.course.code, p(a.course.title + mark), a.grade_display, str(a.attempted_credits or "-"),
                str(a.earned_credits or "-"), f"{a.quality_points:.1f}" if a.counts_in_gpa else "-", "",
            ])
        rows.append(["", "Term totals", "", str(block.term_summary.attempted), str(block.term_summary.earned),
                     f"{block.term_summary.quality_points:.1f}", f"GPA {_gpa(block.term_summary.gpa)}"])
        rows.append(["", "Cumulative", "", str(block.cumulative.attempted), str(block.cumulative.earned),
                     f"{block.cumulative.quality_points:.1f}", f"GPA {_gpa(block.cumulative.gpa)}"])
        if block.standing and block.standing.standing != "good":
            rows.append(["", p(block.standing.get_standing_display()), "", "", "", "", ""])
        table = _table(rows, widths, align_right_from=3)
        table.setStyle(TableStyle([
            ("ALIGN", (2, 0), (2, -1), "CENTER"),
            ("LINEABOVE", (0, len(block.attempts) + 1), (-1, len(block.attempts) + 1), 0.3, colors.lightgrey),
            ("FONT", (0, len(block.attempts) + 1), (-1, -1), "Helvetica-Oblique", 8),
        ]))
        story += [KeepTogether([table]), Spacer(1, 4)]

    # Totals
    t = transcript.totals
    story.append(p("Totals", H2))
    rows = [
        ["RLST credits attempted", str(t.attempted), "Cumulative RLST GPA", _gpa(t.gpa)],
        ["RLST credits earned", str(t.earned), "GPA credits / quality points", f"{t.gpa_credits} / {t.quality_points:.1f}"],
        ["Transfer credits", str(t.transfer), "Total credits earned", str(t.total_earned)],
    ]
    story.append(_table(rows, [1.8 * inch, 0.8 * inch, 2.2 * inch, 1.2 * inch], header=False))

    story += [Spacer(1, 8), p(
        "Grades: A 90-100 (4 quality points), B 80-89 (3), C 70-79 (2), D 65-69 (1, no credit), F 64 or below (0). "
        "Not in the GPA: S/U satisfactory/unsatisfactory, WP/WF withdrawn passing/failing, I incomplete, AU audit, "
        "IP in progress. (R) = grade replaced by a later retake; both grades stay on the transcript and only the "
        "retake grade is in the GPA. Transfer and life-experience credit is not in the RLST GPA.", SMALL)]
    if mode == OFFICIAL:
        story += [Spacer(1, 26), _table([
            ["_______________________________________", f"{issued:%B %-d, %Y}"],
            [settings.registrar_title, "Date"],
        ], [3.6 * inch, 2.0 * inch], header=False), Spacer(1, 6), p(
            "This transcript is released at the student's written request under the Family Educational Rights and "
            "Privacy Act (FERPA) and may not be released to another party without the student's written consent. "
            f"Official only in a sealed envelope from the school. Verification code: {request.verification_code if request else '-'}.",
            SMALL)]
    elif mode == UNOFFICIAL:
        story += [Spacer(1, 6), p("Unofficial transcript issued to the student. Not valid in a sealed-envelope request.", SMALL)]
    else:
        story += [Spacer(1, 6), p(f"Staff preview printed {issued:%B %-d, %Y %-I:%M %p}. Not a transcript; "
                                  "transcripts are issued through a transcript request.", SMALL)]
    doc.build(story, onFirstPage=decorate, onLaterPages=decorate)
    return buffer.getvalue()
