"""
Reads a syllabus file (Word .docx, PDF, or plain text) and sorts its text into the parts
of a master course: description, objectives, required texts, policies, grade weights.

Syllabi are written many ways, so this is a best guess: the Administrator always sees
what was found, and can fix it, before anything is saved. The whole syllabus text is
always kept as the master's syllabus, and the original file is attached too.
"""

import io
import logging
import os
import re
from dataclasses import dataclass, field
from decimal import Decimal

SUPPORTED = (".docx", ".pdf", ".txt", ".md", ".pptx")


class SyllabusError(Exception):
    pass


# Heading words for each part. A heading is a short line that starts with one of these.
HEADINGS = {
    "description": [r"course description", r"description", r"course overview", r"overview", r"purpose of (the|this) course",
                    r"course purpose"],
    "objectives": [r"course objectives", r"objectives", r"learning objectives", r"learning outcomes",
                   r"student learning outcomes", r"course outcomes", r"outcomes", r"course goals", r"goals"],
    "required_texts": [r"required texts?", r"required textbooks?", r"textbooks?", r"required readings?", r"course texts?",
                       r"texts?", r"required books?", r"books?", r"required materials?"],
    "grading": [r"grading( scale| policy| criteria)?", r"course grade", r"evaluation", r"method of evaluation",
                r"assessment", r"grade (breakdown|distribution|weights?)"],
    "assignments": [r"assignments?", r"course requirements", r"requirements", r"course assignments"],
    "policies": [r"course policies", r"policies", r"attendance( policy)?", r"late (work|assignments?)( policy)?",
                 r"academic (honesty|integrity)", r"plagiarism"],
    "outline": [r"course outline", r"outline"],
    "schedule": [r"(course |class )?schedule", r"weekly (schedule|outline)", r"calendar",
                 r"course calendar", r"topics"],
}
_HEADING_RES = [
    (part, re.compile(rf"^\s*(?:[ivx]+\.|\d+\.|[a-z]\.)?\s*(?:{pattern})\s*:?\s*$", re.I))
    for part, patterns in HEADINGS.items() for pattern in patterns
]
# "Papers ........ 40%", "Midterm exam - 25 %", "Participation: 10%"
_WEIGHT_RE = re.compile(r"^\s*[-•*•\d.)]*\s*(?P<name>[A-Za-z][A-Za-z0-9 &/,'()\-]{1,80}?)\s*[:.\-–—\s]*\s*(?P<pct>\d{1,3}(?:\.\d+)?)\s*%\s*$")
_COURSE_CODE_RE = re.compile(r"\b([A-Z]{2,4})\s*[-_ ]?\s*(\d{3,4})\b")
_BULLET_RE = re.compile(r"^\s*(?:[-•*•▪◦]|\d+[.)]|[a-z][.)])\s+")


@dataclass
class ParsedSyllabus:
    text: str = ""
    course_code: str = ""                 # e.g. "BTH 1200", if one was found that matches the catalog
    title_line: str = ""
    parts: dict = field(default_factory=dict)          # part name -> text
    grade_weights: list = field(default_factory=list)  # [(name, Decimal percent)]
    notes: list = field(default_factory=list)          # things the Administrator should check
    is_outline: bool = False                           # an RLST "Course Outline" rather than a full syllabus

    @property
    def weights_total(self):
        return sum((w for _, w in self.grade_weights), Decimal(0))


# ---------------------------------------------------------------- text from files

def _docx_text(data):
    try:
        import docx
    except ImportError as exc:  # pragma: no cover
        raise SyllabusError("Reading Word files needs the python-docx package (pip install -r requirements.txt).") from exc
    try:
        document = docx.Document(io.BytesIO(data))
    except Exception as exc:
        raise SyllabusError("This Word file could not be opened. Is it a .docx file?") from exc
    lines = []
    # Paragraphs and tables in document order.
    body = document.element.body
    for child in body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            lines.append("".join(node.text or "" for node in child.iter() if node.tag.endswith("}t")))
        elif tag == "tbl":
            for row in child.iter():
                if not row.tag.endswith("}tr"):
                    continue
                cells = []
                for cell in row.iter():
                    if cell.tag.endswith("}tc"):
                        text = " ".join("".join(n.text or "" for n in p.iter() if n.tag.endswith("}t"))
                                        for p in cell.iter() if p.tag.endswith("}p")).strip()
                        cells.append(text)
                lines.append("  ".join(c for c in cells if c))
    return "\n".join(lines)


def _pdf_text(data):
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover
        raise SyllabusError("Reading PDF files needs the pypdf package (pip install -r requirements.txt).") from exc
    logging.getLogger("pypdf").setLevel(logging.ERROR)
    try:
        reader = PdfReader(io.BytesIO(data))
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    except Exception as exc:
        raise SyllabusError("This PDF could not be read.") from exc
    if not text.strip():
        raise SyllabusError("This PDF has no text in it (it may be a scan). Please use the Word version instead.")
    return text


def _pptx_text(data):
    try:
        from pptx import Presentation
    except ImportError as exc:  # pragma: no cover
        raise SyllabusError("Reading PowerPoint files needs the python-pptx package (pip install -r requirements.txt).") from exc
    try:
        deck = Presentation(io.BytesIO(data))
    except Exception as exc:
        raise SyllabusError("This PowerPoint file could not be opened. Is it a .pptx file?") from exc
    lines = []
    for slide in deck.slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                for paragraph in shape.text_frame.paragraphs:
                    text = "".join(run.text for run in paragraph.runs).strip()
                    if text:
                        lines.append(text)
        lines.append("")
    return "\n".join(lines)


def extract_text(filename, data):
    ext = os.path.splitext(filename)[1].lower()
    if ext == ".docx":
        text = _docx_text(data)
    elif ext == ".pdf":
        text = _pdf_text(data)
    elif ext == ".pptx":
        text = _pptx_text(data)
    elif ext in (".txt", ".md"):
        text = data.decode("utf-8", errors="replace")
    elif ext == ".ppt":
        raise SyllabusError("Old PowerPoint (.ppt) files can't be read. Open it in PowerPoint and save it as .pptx.")
    elif ext == ".doc":
        raise SyllabusError("Old Word (.doc) files can't be read. Open it in Word and save it as .docx.")
    else:
        raise SyllabusError(f"Can't read {ext or 'this kind of'} files. Use Word (.docx), PDF or text.")
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace(" ", " ")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


# ---------------------------------------------------------------- sorting the text

def _heading_part(line):
    stripped = line.strip()
    if not stripped or len(stripped) > 60:
        return None
    for part, regex in _HEADING_RES:
        if regex.match(stripped):
            return part
    return None


def find_course_code(filename, text, known_codes):
    """The first catalog course code in the file name, then in the text. known_codes: {"BTH1200": "BTH 1200"}."""
    for source in (os.path.splitext(filename)[0].upper(), text[:3000].upper()):
        for subject, number in _COURSE_CODE_RE.findall(source):
            code = known_codes.get(f"{subject}{number}")
            if code:
                return code
    return ""


_ROMAN = {"1": "i", "2": "ii", "3": "iii", "4": "iv", "5": "v"}


def normalize_title(text):
    """'Church History 1' and 'Church History I' match; so do '&' and 'and'; punctuation and case are ignored."""
    text = text.lower().replace("&", " and ")
    text = re.sub(r"\([^)]*\)", " ", text)              # "Historical Books I (Joshua-Judges)" -> "historical books i"
    words = re.findall(r"[a-z0-9]+", text)
    return " ".join(_ROMAN.get(w, w) for w in words)


def find_course_by_title(filename, text, titles):
    """
    Match the file name or the first line against catalog titles. titles: {code: title}.
    Exact match first; then a title that starts with the name ("Foundations of Christian Doctrine" ->
    "Foundations of Christian Doctrine I"), but only when that is the first of a numbered series.
    Returns (code, note).
    """
    by_title = {}
    for code, title in titles.items():
        by_title.setdefault(normalize_title(title), []).append(code)
    stem = re.sub(r"^[0-9a-f]{8}[-_]", "", os.path.splitext(os.path.basename(filename))[0])   # upload prefixes
    stem = re.sub(r"[_]+", " ", stem)
    first_line = next((line for line in text.splitlines() if line.strip()), "")[:120]
    for candidate in (stem, first_line):
        name = normalize_title(candidate)
        if not name:
            continue
        if len(by_title.get(name, [])) == 1:
            return by_title[name][0], ""
        starts = sorted((t, codes) for t, codes in by_title.items() if t.startswith(name + " ") and len(codes) == 1)
        if starts and starts[0][0] == name + " i":
            code = starts[0][1][0]
            return code, f"Matched “{candidate.strip()}” to {code} {titles[code]} (the first of {len(starts)} parts). Check this."
    return "", ""


def grade_weights(text):
    weights = []
    for line in text.splitlines():
        match = _WEIGHT_RE.match(line)
        if match:
            name = re.sub(r"[\s.:\-–—]+$", "", match.group("name")).strip()
            pct = Decimal(match.group("pct"))
            if name and Decimal(0) < pct <= Decimal(100) and not re.match(r"^[a-df][+-]?(\s|$)", name, re.I):
                weights.append((name[:100], pct))
    return weights


def tidy_list(text):
    """Remove bullets and numbering so each item is one clean line."""
    out = []
    for line in text.splitlines():
        line = _BULLET_RE.sub("", line).strip()
        if line:
            out.append(line)
    return "\n".join(out)


def parse(filename, data, known_codes, titles=None):
    text = extract_text(filename, data)
    if not text:
        raise SyllabusError("The file is empty.")
    result = ParsedSyllabus(text=text)
    result.course_code = find_course_code(filename, text, known_codes)
    if not result.course_code and titles:
        result.course_code, note = find_course_by_title(filename, text, titles)
        if note:
            result.notes.append(note)
    result.title_line = next((line.strip() for line in text.splitlines() if line.strip()), "")[:200]

    current = None
    chunks = {}
    books = []
    for line in text.splitlines():
        # RLST course outlines name the textbook on one line: "Book: Christianity Through the Centuries by Earle E. Cairns"
        book = re.match(r"^\s*(?:required )?(?:text ?)?books?\s*:\s*(.+)$", line, re.I)
        if book:
            books.append(book.group(1).strip())
            continue
        part = _heading_part(line)
        if part:
            if part in chunks:            # a second "Attendance" / "Late work" heading: keep it as a sub-heading
                chunks[part].append("")
                chunks[part].append(line.strip())
            current = part
            chunks.setdefault(part, [])
            continue
        if current:
            chunks[current].append(line)
    for part, lines in chunks.items():
        body = "\n".join(lines).strip()
        if body:
            result.parts[part] = body

    if books:
        existing = result.parts.get("required_texts", "")
        result.parts["required_texts"] = "\n".join(books + ([existing] if existing else []))

    for part in ("objectives", "required_texts"):
        if part in result.parts:
            result.parts[part] = tidy_list(result.parts[part])

    source = result.parts.get("grading") or result.parts.get("assignments") or ""
    result.grade_weights = grade_weights(source)
    if not result.grade_weights:
        result.grade_weights = grade_weights(text)

    if not result.course_code:
        result.notes.append("No catalog course (a code like BTH 1200, or a catalog title) was found in the file name "
                            "or the first page. Choose the course.")
    result.is_outline = "outline" in result.parts or (bool(books) and len(result.parts) <= 2)
    if result.is_outline:
        result.notes.append("This looks like a course outline: it is kept as the syllabus text. Add the description, "
                            "objectives and policies here if you want them (the catalog description is used otherwise).")
    else:
        for part, label in (("description", "course description"), ("objectives", "objectives"),
                            ("required_texts", "required texts")):
            if part not in result.parts:
                result.notes.append(f"No {label} heading was found.")
    if result.grade_weights and result.weights_total != 100:
        result.notes.append(f"The grade weights found add up to {result.weights_total:g}%, not 100%.")
    return result


# ---------------------------------------------------------------- saving

TEXT_PARTS = ("description", "objectives", "required_texts", "policies")
LABELS = {"description": "description", "objectives": "objectives", "required_texts": "required texts",
          "policies": "policies", "grading": "grading", "assignments": "assignments", "outline": "course outline",
          "schedule": "schedule"}


def clean_filename(filename):
    """Drop the 8-character id some upload tools put in front: 'ddca5d60-Church_History_1.pptx' -> 'Church_History_1.pptx'."""
    return re.sub(r"^[0-9a-f]{8}[-_]", "", os.path.basename(filename))


def title_from_filename(filename):
    """'ddca5d60-Church_History_1.pptx' -> 'Church History 1'."""
    stem = os.path.splitext(clean_filename(filename))[0]
    return re.sub(r"[_]+", " ", stem).strip()[:200] or "Course material"


def save_to_master(master, *, values, weights, filename, data, user=None, replace_weights=False):
    """
    Put the checked parts into the master. values: {part: text} for the parts to fill
    (plus "syllabus" for the full text). weights: [(name, percent)]. The original file is attached.
    Grade categories are added only if the master has none yet (or replace_weights is True and
    no master assignment uses them).
    """
    from django.core.files.base import ContentFile
    from django.db import transaction

    from .models import MasterGradeCategory

    with transaction.atomic():
        for part, text in values.items():
            setattr(master, part, text)
        if data:
            if master.syllabus_file:
                master.syllabus_file.delete(save=False)
            master.syllabus_file.save(os.path.basename(filename), ContentFile(data), save=False)
            master.syllabus_file_name = os.path.basename(filename)[:255]
        master.imported_from = os.path.basename(filename)[:255]
        master.updated_by = user
        master.save()
        added = 0
        if weights:
            existing = master.grade_categories.all()
            if replace_weights and not master.assignments.filter(category__isnull=False).exists():
                existing.delete()
            if not master.grade_categories.exists():
                for name, pct in weights:
                    _, made = MasterGradeCategory.objects.get_or_create(master=master, name=name, defaults={"weight": pct})
                    added += made
    return added
