"""Fetching and text extraction for knowledge sources.

A knowledge source reaches the ingest agent as Markdown: an uploaded PDF, Word
document, HTML page, or text file -- or a web page fetched from its URL -- is
converted by `MarkItDown <https://github.com/microsoft/markitdown>`_, which
keeps headings, lists, and tables, the structure the agent needs to tell
topics apart. Documents are untrusted, and conversion is where a small file can
grow into a huge one -- a Word file's zip inflates, a PDF stream decompresses --
so it never runs in the server's own process: each conversion runs in a child
process of its own, capped in memory and time (:func:`extract_markdown`).

Fetching a URL follows the same SSRF rules as every other outbound request
this app makes to a user-supplied address: the URL passed the
:func:`infrastructure.url_safety.assert_public_http_url` check when it was
registered, and each hop -- the first request and every redirect, which is
followed by hand for exactly this reason -- is checked again right before
connecting, and the socket each hop opens is checked once more
(:func:`infrastructure.url_safety.guard_peer_address`), since the HTTP client
resolves the host again for itself.
"""

import asyncio
import io
import json
import logging
import subprocess
import sys
from collections import defaultdict
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from email.message import Message
from pathlib import Path, PurePosixPath
from urllib.parse import urljoin, urlsplit

import httpx
from markitdown import MarkItDown, StreamInfo

from infrastructure.url_safety import assert_public_http_url, guard_peer_address

if sys.platform == "linux":
    import resource

#: File extensions accepted for upload, i.e. the formats the converter reads
#: without optional extras beyond the ``pdf`` and ``docx`` ones installed.
SUPPORTED_EXTENSIONS = frozenset(
    {".pdf", ".docx", ".txt", ".md", ".markdown", ".html", ".htm", ".csv", ".json"}
)

#: How many redirects one fetch follows before giving up.
_MAX_REDIRECTS = 5

#: Sent with every fetch, so a site operator can tell what is reading the page.
_USER_AGENT = "A2Flow knowledge ingest (+https://kaitoy.github.io/a2flow/)"

#: Most memory one conversion may allocate on top of what the loaded converter
#: already holds, enforced on the child process it runs in (``RLIMIT_DATA``,
#: Linux only). A Word file or PDF can inflate far past the size it was
#: uploaded at.
# ponytail: fixed caps; make them settings when an operator needs other values.
_CONVERT_MAX_MEMORY_BYTES = 1 << 30

#: How long one conversion may run before its child process is killed.
_CONVERT_TIMEOUT_SECONDS = 600

#: The backend's root, the child process's working directory, so that
#: ``python -m`` finds this module.
_BACKEND_DIR = Path(__file__).resolve().parents[1]

#: Waits on the conversion child processes, so their waits of up to ten minutes
#: stay off the default executor that every :func:`asyncio.to_thread` caller
#: shares. Sized far past what memory allows, so it is no limit of its own: the
#: per-tenant slots (:func:`_tenant_slot`) are the only one.
# ponytail: nothing caps conversions across tenants (a deliberate choice, so no
# tenant ever waits on another's), so their memory grows with the number of
# tenants converting at once; add a process-wide cap if that ever runs out.
_convert_pool = ThreadPoolExecutor(
    max_workers=256, thread_name_prefix="knowledge-convert"
)

logger = logging.getLogger(__name__)


@dataclass
class _TenantSlots:
    """One tenant's conversions running in this process, and a wake-up for its waiters."""

    running: int = 0
    freed: asyncio.Event = field(default_factory=asyncio.Event)


#: Slots by tenant id. Only this process's event loop touches them, so they need
#: no lock: nothing awaits between checking ``running`` and changing it.
_slots: defaultdict[str, _TenantSlots] = defaultdict(_TenantSlots)


@asynccontextmanager
async def _tenant_slot(tenant_id: str, limit: int) -> AsyncIterator[None]:
    """Hold one of a tenant's conversion slots, waiting while all are taken.

    Args:
        tenant_id: The tenant converting.
        limit: How many conversions the tenant may run at once, read fresh for
            each conversion so a changed setting applies to the next one.
    """
    slots = _slots[tenant_id]
    while slots.running >= limit:
        await slots.freed.wait()
    slots.running += 1
    try:
        yield
    finally:
        slots.running -= 1
        # Wake every waiter to check again: the first to run takes the slot,
        # and the rest wait on the fresh event. Nothing here awaits, so a
        # cancelled conversion cannot leave its slot taken.
        slots.freed.set()
        slots.freed = asyncio.Event()


class KnowledgeFetchError(Exception):
    """Raised when a source URL cannot be fetched or is too large."""


class KnowledgeExtractError(Exception):
    """Raised when a document cannot be converted to Markdown."""


@dataclass(frozen=True)
class FetchedDocument:
    """The raw bytes of a fetched web page and how the server described them."""

    data: bytes
    content_type: str | None
    url: str


@dataclass(frozen=True)
class ExtractedDocument:
    """A source converted to Markdown."""

    markdown: str
    title: str | None


def is_supported_file(file_name: str) -> bool:
    """Return whether an upload's extension is one the converter reads."""
    return PurePosixPath(file_name.lower()).suffix in SUPPORTED_EXTENSIONS


async def fetch_url(
    url: str,
    *,
    max_bytes: int,
    timeout: float,
    transport: httpx.AsyncBaseTransport | None = None,
) -> FetchedDocument:
    """Download a web page, re-checking every hop against the SSRF rules.

    Args:
        url: The page to fetch.
        max_bytes: Largest body accepted; a larger one is abandoned mid-stream.
        timeout: Per-request timeout, in seconds.
        transport: HTTP transport to send through; the network by default
            (tests pass a mock).

    Returns:
        The page's bytes, its ``Content-Type``, and the URL it was served from.

    Raises:
        UnsafeUrlError: If a hop resolves, or connects, to a non-public
            address.
        KnowledgeFetchError: On a non-2xx answer, too many redirects, or a
            body over ``max_bytes``.
        httpx.HTTPError: On a network failure.
    """
    current = url
    async with httpx.AsyncClient(
        follow_redirects=False,
        timeout=timeout,
        headers={"User-Agent": _USER_AGENT},
        transport=transport,
        event_hooks={"request": [guard_peer_address]},
    ) as client:
        for _ in range(_MAX_REDIRECTS + 1):
            await asyncio.to_thread(assert_public_http_url, current)
            async with client.stream("GET", current) as response:
                if response.is_redirect:
                    location = response.headers.get("location")
                    if not location:
                        raise KnowledgeFetchError(f"{current} redirected nowhere")
                    current = urljoin(current, location)
                    continue
                if response.status_code >= 400:
                    raise KnowledgeFetchError(
                        f"{current} answered HTTP {response.status_code}"
                    )
                buffer = bytearray()
                async for chunk in response.aiter_bytes():
                    buffer.extend(chunk)
                    if len(buffer) > max_bytes:
                        raise KnowledgeFetchError(
                            f"{current} is larger than {max_bytes} bytes"
                        )
                return FetchedDocument(
                    bytes(buffer), response.headers.get("content-type"), current
                )
    raise KnowledgeFetchError(f"{url} redirected more than {_MAX_REDIRECTS} times")


def _stream_info(
    file_name: str | None, content_type: str | None, url: str | None
) -> StreamInfo:
    """Describe a document to the converter from its name, media type, and URL."""
    mimetype = charset = None
    if content_type:
        header = Message()
        header["content-type"] = content_type
        mimetype = header.get_content_type()
        charset = header.get_content_charset()
    name = file_name or (PurePosixPath(urlsplit(url).path).name if url else "")
    extension = PurePosixPath(name.lower()).suffix or None
    return StreamInfo(
        mimetype=mimetype,
        charset=charset,
        extension=extension,
        filename=file_name,
        url=url,
    )


def _run_child(request: str, data: bytes) -> subprocess.CompletedProcess[bytes]:
    """Run :func:`_main` in a child process and wait for it; blocking."""
    return subprocess.run(
        [sys.executable, "-m", "infrastructure.knowledge_extract", request],
        input=data,
        capture_output=True,
        timeout=_CONVERT_TIMEOUT_SECONDS,
        cwd=_BACKEND_DIR,
        check=False,
    )


async def extract_markdown(
    data: bytes,
    *,
    max_chars: int,
    tenant_id: str,
    slots: int,
    file_name: str | None = None,
    content_type: str | None = None,
    url: str | None = None,
) -> ExtractedDocument:
    """Convert a document to Markdown in a child process.

    The conversion runs in :func:`_main`, capped at
    :data:`_CONVERT_MAX_MEMORY_BYTES` of memory (on Linux only) and
    killed after :data:`_CONVERT_TIMEOUT_SECONDS`, so a document built to
    inflate -- a zip bomb inside a Word file, a PDF stream that decompresses to
    gigabytes -- fails on its own instead of taking the server down with it.
    A tenant runs at most ``slots`` conversions at once in this process; more
    wait for one of that tenant's own to end, never for another tenant's.

    Args:
        data: The document's bytes.
        max_chars: Longest Markdown accepted; a longer conversion fails.
        tenant_id: The tenant whose source this is, whose slots it takes.
        slots: How many conversions the tenant may run at once.
        file_name: The uploaded file's name, whose extension picks the converter.
        content_type: The declared media type, used when the name has no
            extension (typically a fetched web page).
        url: Where the document was fetched from, if anywhere.

    Returns:
        The Markdown text and, when the document declares one, its title.

    Raises:
        KnowledgeExtractError: If the document is corrupt or unreadable, its
            Markdown is longer than ``max_chars``, or converting it ran out of
            memory or time; the ingest job records the message on the source.
    """
    request = json.dumps(
        {
            "file_name": file_name,
            "content_type": content_type,
            "url": url,
            "max_chars": max_chars,
            "max_memory": _CONVERT_MAX_MEMORY_BYTES,
        }
    )
    loop = asyncio.get_running_loop()
    try:
        async with _tenant_slot(tenant_id, slots):
            completed = await loop.run_in_executor(
                _convert_pool, _run_child, request, data
            )
    except subprocess.TimeoutExpired:
        raise KnowledgeExtractError(
            "Converting the document took longer than "
            f"{_CONVERT_TIMEOUT_SECONDS} seconds"
        ) from None
    try:
        reply = json.loads(completed.stdout)
    except ValueError:
        # Killed, or crashed before it could answer. Its stderr can carry
        # server paths, so it is logged here and not shown to the tenant.
        logger.warning(
            "Knowledge converter exited with code %s: %s",
            completed.returncode,
            completed.stderr[-2000:].decode(errors="replace"),
        )
        raise KnowledgeExtractError(
            "The document converter stopped unexpectedly "
            f"(exit code {completed.returncode})"
        ) from None
    if "error" in reply:
        raise KnowledgeExtractError(reply["error"])
    return ExtractedDocument(markdown=reply["markdown"], title=reply["title"])


def split_chunks(text: str, size: int) -> list[str]:
    """Split text into parts of at most ``size`` characters, at paragraph breaks.

    A cut falls on the last blank line before the limit when there is one in
    the second half of the window, so a part rarely ends mid-paragraph; a
    paragraph longer than half a window is cut where the window ends.

    Args:
        text: The document's Markdown.
        size: Maximum characters per part.

    Returns:
        The non-empty parts, in order.
    """
    parts: list[str] = []
    while len(text) > size:
        cut = text.rfind("\n\n", 0, size)
        if cut < size // 2:
            cut = size
        parts.append(text[:cut].strip())
        text = text[cut:]
    if text.strip():
        parts.append(text.strip())
    return [p for p in parts if p]


def _main() -> None:
    """Convert the document on stdin and write the outcome to stdout as JSON.

    The child-process half of :func:`extract_markdown`, run as
    ``python -m infrastructure.knowledge_extract <request>``. ``<request>`` is a
    JSON object carrying the document's ``file_name``, ``content_type`` and
    ``url``, the ``max_chars`` of Markdown accepted, and the ``max_memory`` the
    conversion may allocate. The reply is ``{"markdown": ..., "title": ...}``,
    or ``{"error": <reason>}`` for a conversion that failed. Running out of
    memory is one such failure: MarkItDown reports a converter's
    ``MemoryError`` as a failed conversion attempt, by name.
    """
    request = json.loads(sys.argv[1])
    converter = MarkItDown(enable_plugins=False)
    # ponytail: memory is capped on Linux only; elsewhere just the timeout
    # applies (a Job Object would cap it on Windows, if that ever hosts a real
    # deployment).
    if sys.platform == "linux":
        # RLIMIT_DATA also counts what a process has only reserved -- every
        # thread's stack and buffers, so it grows with the core count: a loaded
        # converter holds ~850 MB of it on 16 cores with ~120 MB resident. The
        # cap goes on top of that, measured after loading starts those threads.
        with open("/proc/self/statm") as statm:
            loaded = int(statm.read().split()[5]) * resource.getpagesize()
        limit = loaded + request["max_memory"]
        resource.setrlimit(resource.RLIMIT_DATA, (limit, limit))
    reply_to = sys.stdout.buffer
    # A converter that prints must not corrupt the reply.
    sys.stdout = sys.stderr
    reply: dict[str, str | None]
    try:
        info = _stream_info(
            request["file_name"], request["content_type"], request["url"]
        )
        result = converter.convert_stream(
            io.BytesIO(sys.stdin.buffer.read()), stream_info=info
        )
    except Exception as exc:  # every failure goes back to the parent
        reply = {"error": str(exc) or type(exc).__name__}
    else:
        markdown = result.markdown.strip()
        max_chars = request["max_chars"]
        if len(markdown) > max_chars:
            reply = {
                "error": f"The converted document is longer than {max_chars} characters"
            }
        else:
            reply = {"markdown": markdown, "title": result.title}
    reply_to.write(json.dumps(reply, ensure_ascii=False).encode())


if __name__ == "__main__":
    _main()
