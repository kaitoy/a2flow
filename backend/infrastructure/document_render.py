"""Render a Markdown document as PDF or Word (``.docx``) bytes.

Backs the built-in ``convert_session_file`` tool (:mod:`infrastructure.builtin_mcp`),
which turns a document a run drafted -- an application form, a customer report --
into the file people actually send. The Markdown is reduced to a short list of
blocks first (:func:`parse_blocks`), and each writer lays those out; that keeps the
two formats in agreement about what a document contains.

What survives the conversion: headings, paragraphs with bold and italic text,
bulleted and numbered lists (nested), tables, code blocks and horizontal rules.
Links keep their text; images keep their alt text.

PDF text in Japanese, Chinese or Korean is set in one of the CID fonts built into
reportlab, picked from the scripts the document uses (:func:`_pdf_font`). Those
fonts are referenced, not embedded, so the file stays small but relies on the
viewer having a matching font -- every mainstream viewer does. Any other document
is set in DejaVu Sans, bundled in ``fonts/`` and embedded (only the glyphs used):
reportlab's standard Helvetica covers Latin-1 alone, so arrows, check marks,
Greek or Cyrillic would come out blank. Code blocks wrap rather than run off the
page.
"""

import re
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from typing import Literal
from xml.sax.saxutils import escape

from docx import Document
from docx.shared import Pt
from docx.text.paragraph import Paragraph as DocxParagraph
from markdown_it import MarkdownIt
from markdown_it.token import Token
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    HRFlowable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from reportlab.platypus.flowables import Flowable

#: The output formats :func:`render` produces.
DocumentFormat = Literal["pdf", "docx"]

#: MIME type recorded for each output format.
CONTENT_TYPES: dict[DocumentFormat, str] = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}

#: Left indent of one list nesting level, in points.
_INDENT_PT = 14


@dataclass
class Run:
    """A stretch of text sharing one style."""

    text: str
    bold: bool = False
    italic: bool = False


@dataclass
class Block:
    """One block of the document, in reading order.

    ``kind`` is ``heading`` (``level`` 1-6), ``paragraph``, ``item`` (a list
    item: ``level`` is its nesting depth from 0 and ``marker`` its bullet or
    number), ``code`` (``text``), ``table`` (``rows``, the first being the
    header) or ``rule``.
    """

    kind: Literal["heading", "paragraph", "item", "code", "table", "rule"]
    runs: list[Run] = field(default_factory=list)
    level: int = 0
    marker: str = ""
    text: str = ""
    rows: list[list[list[Run]]] = field(default_factory=list)


def _runs(inline: Token) -> list[Run]:
    """Flatten an inline token's children into styled runs."""
    runs: list[Run] = []
    bold = italic = False
    for child in inline.children or []:
        if child.type == "strong_open":
            bold = True
        elif child.type == "strong_close":
            bold = False
        elif child.type == "em_open":
            italic = True
        elif child.type == "em_close":
            italic = False
        elif child.type in ("text", "code_inline", "html_inline", "image"):
            runs.append(Run(child.content, bold, italic))
        elif child.type == "softbreak":
            runs.append(Run(" ", bold, italic))
        elif child.type == "hardbreak":
            runs.append(Run("\n", bold, italic))
    return runs


def parse_blocks(markdown: str) -> list[Block]:
    """Reduce a Markdown document to the blocks the writers lay out.

    Args:
        markdown: The document's text.

    Returns:
        Its blocks in reading order.
    """
    tokens = MarkdownIt("commonmark").enable("table").parse(markdown)
    blocks: list[Block] = []
    # One entry per open list: the next number, or None for a bulleted list.
    lists: list[int | None] = []
    pending_marker: str | None = None
    heading_level = 0
    table: list[list[list[Run]]] | None = None
    for token in tokens:
        kind = token.type
        if kind == "bullet_list_open":
            lists.append(None)
        elif kind == "ordered_list_open":
            lists.append(int(str(token.attrs.get("start", 1))))
        elif kind in ("bullet_list_close", "ordered_list_close"):
            lists.pop()
        elif kind == "list_item_open":
            number = lists[-1]
            pending_marker = "•" if number is None else f"{number}."
            if number is not None:
                lists[-1] = number + 1
        elif kind == "heading_open":
            heading_level = int(token.tag[1:])
        elif kind == "table_open":
            table = []
        elif kind == "table_close" and table is not None:
            blocks.append(Block("table", rows=table))
            table = None
        elif kind == "tr_open" and table is not None:
            table.append([])
        elif kind == "inline":
            runs = _runs(token)
            if table is not None:
                table[-1].append(runs)
            elif heading_level:
                blocks.append(Block("heading", runs, level=heading_level))
                heading_level = 0
            elif lists:
                # A list item's first paragraph carries its marker; a later
                # paragraph of the same item continues under it unmarked.
                blocks.append(
                    Block(
                        "item", runs, level=len(lists) - 1, marker=pending_marker or ""
                    )
                )
                pending_marker = None
            else:
                blocks.append(Block("paragraph", runs))
        elif kind in ("fence", "code_block"):
            blocks.append(Block("code", text=token.content.rstrip("\n")))
        elif kind == "hr":
            blocks.append(Block("rule"))
    return blocks


# --- PDF -------------------------------------------------------------------

_HANGUL = re.compile(r"[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]")
_KANA = re.compile(r"[\u3040-\u30ff\u31f0-\u31ff\uff66-\uff9f]")
_HAN = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")

#: Bundled fonts: DejaVu Sans (``fonts/LICENSE-DejaVu.txt``).
_FONT_DIR = Path(__file__).parent / "fonts"

#: Font of a document with no CJK text, and its normal, bold, italic and
#: bold-italic faces in the order ``registerFontFamily`` takes them.
_LATIN_FONT = "DejaVuSans"
_LATIN_FACES = (
    _LATIN_FONT,
    f"{_LATIN_FONT}-Bold",
    f"{_LATIN_FONT}-Oblique",
    f"{_LATIN_FONT}-BoldOblique",
)


def _pdf_font(markdown: str) -> str:
    """Pick the font a PDF of ``markdown`` is set in, registering it if needed.

    ponytail: one font per document, chosen by script (Hangul, then kana, then
    Han, else DejaVu Sans); a document mixing Korean with Japanese renders the
    Japanese in the Korean font's glyphs, and a CJK document's symbols outside
    its CID font fall back to nothing. Per-run font switching if that matters.

    Args:
        markdown: The document's text.

    Returns:
        A reportlab font name usable in paragraph styles.
    """
    registered = pdfmetrics.getRegisteredFontNames()
    if _HANGUL.search(markdown):
        name = "HYGothic-Medium"
    elif _KANA.search(markdown):
        name = "HeiseiKakuGo-W5"
    elif _HAN.search(markdown):
        name = "STSong-Light"
    else:
        if _LATIN_FONT not in registered:
            for face in _LATIN_FACES:
                pdfmetrics.registerFont(TTFont(face, str(_FONT_DIR / f"{face}.ttf")))
            pdfmetrics.registerFontFamily(_LATIN_FONT, *_LATIN_FACES)
        return _LATIN_FONT
    if name not in registered:
        pdfmetrics.registerFont(UnicodeCIDFont(name))
        # CID fonts have no bold or italic face; mapping them onto themselves
        # lets <b>/<i> markup render instead of failing to find a face.
        pdfmetrics.registerFontFamily(
            name, normal=name, bold=name, italic=name, boldItalic=name
        )
    return name


def _markup(runs: list[Run]) -> str:
    """Render runs as the mini-markup reportlab paragraphs take."""
    parts = []
    for run in runs:
        text = escape(run.text).replace("\n", "<br/>")
        if run.bold:
            text = f"<b>{text}</b>"
        if run.italic:
            text = f"<i>{text}</i>"
        parts.append(text)
    return "".join(parts)


def _code_paragraph(text: str, style: ParagraphStyle) -> Paragraph:
    """Lay out a code block so that its long lines wrap.

    A Paragraph rather than ``Preformatted``, which never wraps: a line wider
    than the page would be cut off. Non-breaking spaces keep the indentation,
    and a line with no room left breaks mid-word.
    """
    markup = escape(text.replace("\t", "    ")).replace(" ", "&nbsp;")
    return Paragraph(markup.replace("\n", "<br/>"), style)


def _render_pdf(markdown: str) -> bytes:
    """Lay the document out as an A4 PDF."""
    font = _pdf_font(markdown)
    wrap = "LTR" if font == _LATIN_FONT else "CJK"
    sheet = getSampleStyleSheet()

    def style(base: str, **overrides: object) -> ParagraphStyle:
        return ParagraphStyle(
            f"{base}-doc",
            parent=sheet[base],
            fontName=font,
            bulletFontName=font,
            wordWrap=wrap,
            **overrides,
        )

    body = style("BodyText", leading=15)
    headings = {level: style(f"Heading{level}") for level in range(1, 7)}
    code = style("Code", fontSize=9, leading=12, backColor=colors.whitesmoke)
    story: list[Flowable] = []
    for block in parse_blocks(markdown):
        if block.kind == "heading":
            story.append(Paragraph(_markup(block.runs), headings[block.level]))
        elif block.kind == "paragraph":
            story.append(Paragraph(_markup(block.runs), body))
        elif block.kind == "item":
            indent = _INDENT_PT * (block.level + 1)
            item = ParagraphStyle(
                "item", parent=body, leftIndent=indent + 10, bulletIndent=indent
            )
            story.append(
                Paragraph(_markup(block.runs), item, bulletText=block.marker or None)
            )
        elif block.kind == "code":
            story.append(_code_paragraph(block.text, code))
        elif block.kind == "rule":
            story.append(HRFlowable(width="100%", color=colors.grey))
        elif block.kind == "table" and block.rows:
            width = max(len(row) for row in block.rows)
            data = [
                [Paragraph(_markup(cell), body) for cell in row]
                + [""] * (width - len(row))
                for row in block.rows
            ]
            table = Table(data, repeatRows=1, hAlign="LEFT")
            table.setStyle(
                TableStyle(
                    [
                        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                        ("BACKGROUND", (0, 0), (-1, 0), colors.whitesmoke),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ]
                )
            )
            story.append(table)
            story.append(Spacer(0, 6))
    buffer = BytesIO()
    SimpleDocTemplate(
        buffer, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm
    ).build(story)
    return buffer.getvalue()


# --- Word ------------------------------------------------------------------


def _add_runs(paragraph: DocxParagraph, runs: list[Run]) -> None:
    """Append styled runs to a python-docx paragraph."""
    for run in runs:
        added = paragraph.add_run(run.text)
        added.bold = run.bold or None
        added.italic = run.italic or None


def _render_docx(markdown: str) -> bytes:
    """Lay the document out as a Word document."""
    document = Document()
    for block in parse_blocks(markdown):
        if block.kind == "heading":
            _add_runs(document.add_heading(level=block.level), block.runs)
        elif block.kind == "paragraph":
            _add_runs(document.add_paragraph(), block.runs)
        elif block.kind == "item":
            # The marker is written as text rather than through Word's list
            # numbering, which would run on from one list into the next.
            paragraph = document.add_paragraph()
            paragraph.paragraph_format.left_indent = Pt(_INDENT_PT * (block.level + 1))
            prefix = [Run(f"{block.marker}\t")] if block.marker else []
            _add_runs(paragraph, prefix + block.runs)
        elif block.kind == "code":
            paragraph = document.add_paragraph()
            run = paragraph.add_run(block.text)
            run.font.name = "Consolas"
        elif block.kind == "rule":
            document.add_paragraph("―" * 20)
        elif block.kind == "table" and block.rows:
            width = max(len(row) for row in block.rows)
            table = document.add_table(rows=len(block.rows), cols=width)
            table.style = "Table Grid"
            for r, row in enumerate(block.rows):
                for c, cell in enumerate(row):
                    runs = [Run(x.text, x.bold or r == 0, x.italic) for x in cell]
                    _add_runs(table.cell(r, c).paragraphs[0], runs)
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def render(markdown: str, fmt: DocumentFormat) -> bytes:
    """Render a Markdown document in the requested format.

    Args:
        markdown: The document's text.
        fmt: ``"pdf"`` or ``"docx"``.

    Returns:
        The rendered file's bytes.
    """
    return _render_pdf(markdown) if fmt == "pdf" else _render_docx(markdown)
