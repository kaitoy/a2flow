"""Tests for source fetching/extraction and OKF rendering of knowledge pages."""

import asyncio
import io
import subprocess
import sys
import threading
import zipfile
import zlib
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

import httpx
import pytest
import yaml
from hypothesis import given, reject
from hypothesis import strategies as st

from infrastructure.knowledge_extract import (
    ExtractedDocument,
    KnowledgeExtractError,
    KnowledgeFetchError,
    extract_markdown,
    fetch_url,
    is_supported_file,
    split_chunks,
)
from infrastructure.okf import (
    OKF_VERSION,
    build_bundle,
    normalize_page_path,
    render_index,
    render_page,
)
from infrastructure.url_safety import UnsafeUrlError


@dataclass
class _Page:
    """A stand-in satisfying :class:`infrastructure.okf.PageLike`."""

    path: str
    title: str
    type: str = "Concept"
    description: str = ""
    body: str = "Body."
    meta: dict[str, Any] = field(default_factory=dict)


# ---------- extraction ----------


async def _extract(data: bytes, **kwargs: Any) -> ExtractedDocument:
    """Convert ``data`` as a tenant with slots to spare, as most tests need."""
    return await extract_markdown(data, tenant_id="tenant", slots=8, **kwargs)


async def test_extract_html_keeps_structure_and_title() -> None:
    html = b"<html><head><title>VPN</title></head><body><h1>Setup</h1><p>Use <b>443</b>.</p></body></html>"
    doc = await _extract(html, max_chars=1000, content_type="text/html; charset=utf-8")
    assert doc.title == "VPN"
    assert "# Setup" in doc.markdown
    assert "**443**" in doc.markdown


async def test_extract_text_file_by_extension() -> None:
    doc = await _extract("日本語のメモ".encode(), max_chars=1000, file_name="memo.txt")
    assert doc.markdown == "日本語のメモ"


async def test_extract_refuses_text_longer_than_the_limit() -> None:
    with pytest.raises(KnowledgeExtractError, match="longer than 3 characters"):
        await _extract("日本語のメモ".encode(), max_chars=3, file_name="memo.txt")


async def test_extract_gives_up_after_the_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "infrastructure.knowledge_extract._CONVERT_TIMEOUT_SECONDS", 0.01
    )
    with pytest.raises(KnowledgeExtractError, match="took longer than"):
        await _extract(b"memo", max_chars=1000, file_name="memo.txt")


async def test_each_tenant_converts_at_most_its_slots_at_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started: list[str] = []
    entered = threading.Condition()
    release = threading.Event()

    def child(request: str, data: bytes) -> subprocess.CompletedProcess[bytes]:
        """Stand in for the converter: note the start, then hold until released."""
        with entered:
            started.append(data.decode())
            entered.notify_all()
        release.wait(timeout=10)
        return subprocess.CompletedProcess([], 0, b'{"markdown": "ok", "title": null}')

    def wait_for_starts(count: int) -> bool:
        with entered:
            return entered.wait_for(lambda: len(started) >= count, timeout=10)

    monkeypatch.setattr("infrastructure.knowledge_extract._run_child", child)
    # Tenant ids of their own, so no other test's slots are involved.
    busy, other = f"busy-{uuid4()}", f"other-{uuid4()}"
    jobs = [
        asyncio.create_task(
            extract_markdown(name.encode(), max_chars=10, tenant_id=tenant, slots=2)
        )
        for name, tenant in [("a1", busy), ("a2", busy), ("a3", busy), ("b1", other)]
    ]
    try:
        assert await asyncio.to_thread(wait_for_starts, 3)
        # The busy tenant's third conversion waits for one of its own two to
        # end, while the other tenant's did not wait behind it.
        assert sorted(started) == ["a1", "a2", "b1"]
    finally:
        release.set()
    await asyncio.gather(*jobs)
    assert sorted(started) == ["a1", "a2", "a3", "b1"]


async def test_extract_rejects_a_zip_bomb_before_inflating_it() -> None:
    # MarkItDown bounds the ZIP members it reads itself, on every platform.
    bomb = io.BytesIO()
    with (
        zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as archive,
        archive.open("word/document.xml", "w", force_zip64=True) as entry,
    ):
        zeros = bytes(1 << 20)
        for _ in range(1024):  # 1 GiB once inflated, about 1 MiB as uploaded
            entry.write(zeros)

    with pytest.raises(KnowledgeExtractError, match="limit exceeded"):
        await _extract(bomb.getvalue(), max_chars=1000, file_name="bomb.docx")


def _pdf_with_one_page_of(inflated_bytes: int) -> bytes:
    """Return a one-page PDF whose content stream inflates to ``inflated_bytes``.

    The page holds only blanks, but a FlateDecode stream is inflated by the
    PDF parser itself, outside the ZIP limits MarkItDown applies.
    """
    deflate = zlib.compressobj(9)
    blanks = b" " * (1 << 20)
    stream = (
        b"".join(deflate.compress(blanks) for _ in range(inflated_bytes >> 20))
        + deflate.flush()
    )
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R >>",
        b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(stream)
        + stream
        + b"\nendstream",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(pdf)
    pdf += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    pdf += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    pdf += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref,
    )
    return bytes(pdf)


@pytest.mark.skipif(
    sys.platform != "linux", reason="the memory cap is enforced on Linux only"
)
async def test_extract_stops_a_decompression_bomb_at_the_memory_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "infrastructure.knowledge_extract._CONVERT_MAX_MEMORY_BYTES", 512 << 20
    )
    # Under the same cap an ordinary PDF still converts, so the bomb below
    # fails for inflating, not because the cap starves every conversion.
    await _extract(_pdf_with_one_page_of(1 << 20), max_chars=1000, file_name="a.pdf")

    bomb = _pdf_with_one_page_of(1 << 30)  # about 1 MiB as uploaded
    with pytest.raises(KnowledgeExtractError, match="MemoryError"):
        await _extract(bomb, max_chars=1000, file_name="bomb.pdf")


def test_supported_file_types() -> None:
    assert is_supported_file("Manual.PDF")
    assert is_supported_file("spec.docx")
    assert not is_supported_file("deck.pptx")
    assert not is_supported_file("noextension")


def test_split_chunks_cuts_at_paragraph_breaks() -> None:
    text = "a" * 60 + "\n\n" + "b" * 60 + "\n\n" + "c" * 10
    assert split_chunks(text, 100) == ["a" * 60, "b" * 60 + "\n\n" + "c" * 10]


def test_split_chunks_hard_cuts_a_long_paragraph() -> None:
    assert split_chunks("x" * 250, 100) == ["x" * 100, "x" * 100, "x" * 50]


@given(text=st.text(st.sampled_from("ab \n")) | st.text(), size=st.integers(1, 20))
def test_split_chunks_keeps_all_text_within_the_size(text: str, size: int) -> None:
    """Only whitespace is lost, at the cuts."""
    parts = split_chunks(text, size)
    assert all(part.strip() and len(part) <= size for part in parts)
    assert "".join("".join(parts).split()) == "".join(text.split())


# ---------- fetching ----------


async def test_fetch_follows_redirects_and_rechecks_every_hop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    checked: list[str] = []
    monkeypatch.setattr(
        "infrastructure.knowledge_extract.assert_public_http_url", checked.append
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/old":
            return httpx.Response(301, headers={"location": "/new"})
        return httpx.Response(200, text="hi", headers={"content-type": "text/plain"})

    fetched = await fetch_url(
        "https://example.com/old",
        max_bytes=100,
        timeout=5,
        transport=httpx.MockTransport(handler),
    )
    assert fetched.data == b"hi"
    assert fetched.url == "https://example.com/new"
    assert checked == ["https://example.com/old", "https://example.com/new"]


async def test_fetch_refuses_a_redirect_to_a_private_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "http://169.254.169.254/"})

    with pytest.raises(UnsafeUrlError):
        await fetch_url(
            "https://example.com/",
            max_bytes=100,
            timeout=5,
            transport=httpx.MockTransport(handler),
        )


async def test_fetch_refuses_a_host_that_rebinds_to_a_private_address(
    rebinding_url: tuple[str, list[str]],
) -> None:
    url, requested = rebinding_url

    with pytest.raises(UnsafeUrlError, match="disallowed address"):
        await fetch_url(f"{url}/page", max_bytes=100, timeout=5)

    assert requested == []


async def test_fetch_refuses_an_oversized_body() -> None:
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, content=b"x" * 101)
    )
    with pytest.raises(KnowledgeFetchError, match="larger than"):
        await fetch_url(
            "https://example.com/", max_bytes=100, timeout=5, transport=transport
        )


async def test_fetch_reports_an_http_error() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(404))
    with pytest.raises(KnowledgeFetchError, match="404"):
        await fetch_url(
            "https://example.com/", max_bytes=100, timeout=5, transport=transport
        )


# ---------- OKF ----------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("/topics/vpn-setup.md", "/topics/vpn-setup.md"),
        ("topics/vpn-setup", "/topics/vpn-setup.md"),
        ("/glossary.md", "/glossary.md"),
    ],
)
def test_normalize_page_path_accepts(raw: str, expected: str) -> None:
    assert normalize_page_path(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "/topics/index.md",
        "/log.md",
        "/Topics/VPN.md",
        "/a/b/c/d/too-deep.md",
        "/topics/../secrets.md",
        "/topics/with space.md",
    ],
)
def test_normalize_page_path_rejects(raw: str) -> None:
    with pytest.raises(ValueError):
        normalize_page_path(raw)


@given(st.from_regex(r"/?([a-z0-9-]{1,4}/){0,4}[a-z0-9-]{1,6}(\.md)?", fullmatch=True))
def test_normalize_page_path_is_idempotent(raw: str) -> None:
    """A canonical path is its own canonical form, so it is a stable key."""
    try:
        path = normalize_page_path(raw)
    except ValueError:
        reject()
    assert normalize_page_path(path) == path


def test_render_page_puts_okf_frontmatter_first() -> None:
    page = _Page(
        path="/topics/vpn.md",
        title="VPN",
        description="How remote access works.",
        body="Port 443.[^src-1]\n\n[^src-1]: Manual",
        meta={"sources": [{"id": "src-1", "resource": "manual.pdf"}], "tags": ["net"]},
    )
    rendered = render_page(page)
    head, body = rendered.split("---\n", 2)[1:]
    front = yaml.safe_load(head)
    assert list(front)[:3] == ["type", "title", "description"]
    assert front["sources"] == [{"id": "src-1", "resource": "manual.pdf"}]
    assert front["tags"] == ["net"]
    assert body.strip().startswith("Port 443.")


def test_root_index_lists_pages_and_sections() -> None:
    pages = [
        _Page(path="/overview.md", title="Overview", description="Start here."),
        _Page(path="/procedures/vpn-setup.md", title="VPN setup"),
        _Page(path="/procedures/remote/ssh.md", title="SSH"),
    ]
    root = render_index(pages, "/", title="IT", description="IT knowledge.")
    head, rest = root.split("---\n", 2)[1:]
    assert yaml.safe_load(head) == {"okf_version": OKF_VERSION}
    assert rest.startswith("# IT")
    assert "* [Overview](/overview.md) - Start here." in root
    assert "* [Procedures](/procedures/index.md) - 2 pages" in root
    assert "ssh" not in root

    sub = render_index(pages, "/procedures/", title="IT")
    assert sub.startswith("# Procedures")
    assert "okf_version" not in sub
    assert "* [VPN setup](/procedures/vpn-setup.md)" in sub
    assert "* [Remote](/procedures/remote/index.md) - 1 page" in sub


def test_bundle_has_an_index_per_directory() -> None:
    pages = [
        _Page(path="/overview.md", title="Overview"),
        _Page(path="/procedures/vpn-setup.md", title="VPN setup"),
    ]
    archive = zipfile.ZipFile(io.BytesIO(build_bundle(pages, title="IT")))
    assert sorted(archive.namelist()) == [
        "index.md",
        "overview.md",
        "procedures/index.md",
        "procedures/vpn-setup.md",
    ]
    assert archive.read("overview.md").decode().startswith("---\ntype: Concept\n")
