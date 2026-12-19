"""Tests for ``infrastructure.document_render``: Markdown to PDF / Word."""

import pytest
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.pdfbase import pdfmetrics

from infrastructure.document_render import (
    Run,
    _code_paragraph,
    _pdf_font,
    parse_blocks,
    render,
)

_DOC = """# 申請書

申請者: **山田**、*営業部*

| 項目 | 内容 |
|---|---|
| 機種 | X1 |

3. 出張用
4. デモ用
   - 顧客先
- 補足

```
code
```

---
"""


def test_parse_blocks_keeps_structure_and_inline_styles() -> None:
    blocks = parse_blocks(_DOC)
    assert [b.kind for b in blocks] == [
        "heading",
        "paragraph",
        "table",
        "item",
        "item",
        "item",
        "item",
        "code",
        "rule",
    ]
    assert blocks[1].runs[1] == Run("山田", bold=True)
    assert blocks[1].runs[3] == Run("営業部", italic=True)
    assert [[[r.text for r in cell] for cell in row] for row in blocks[2].rows] == [
        [["項目"], ["内容"]],
        [["機種"], ["X1"]],
    ]
    # Numbering follows the list's start; nesting shows in the level.
    assert [(b.marker, b.level) for b in blocks[3:7]] == [
        ("3.", 0),
        ("4.", 0),
        ("•", 1),
        ("•", 0),
    ]
    assert blocks[7].text == "code"


@pytest.mark.parametrize(
    ("text", "font"),
    [
        ("plain", "DejaVuSans"),
        ("ひらがな", "HeiseiKakuGo-W5"),
        ("报告", "STSong-Light"),
        ("보고서", "HYGothic-Medium"),
    ],
)
def test_pdf_font_follows_the_script(text: str, font: str) -> None:
    assert _pdf_font(text) == font


def test_non_cjk_pdf_font_has_glyphs_beyond_latin_1() -> None:
    """The bundled font draws the symbols and scripts Helvetica cannot."""
    sample = "✓ → Αλφα Кирилл ü"
    face = pdfmetrics.getFont(_pdf_font(sample)).face
    assert all(ord(c) in face.charToGlyph for c in sample if not c.isspace())
    assert _pdf_font(sample).encode() in render(sample, "pdf")


def test_code_block_lines_wrap_instead_of_running_off_the_page() -> None:
    style = getSampleStyleSheet()["Code"]
    paragraph = _code_paragraph("x" * 200 + "\n\tindented", style)
    paragraph.wrap(170 * 72 / 25.4, 10_000)  # A4 less 20 mm margins
    assert len(paragraph.blPara.lines) > 2


def test_render_produces_both_formats() -> None:
    assert render(_DOC, "pdf").startswith(b"%PDF-")
    assert render(_DOC, "docx").startswith(b"PK")
