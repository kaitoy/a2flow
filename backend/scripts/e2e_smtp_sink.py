"""A tiny SMTP server that saves every message it receives, for the browser e2e suite.

Usage (from ``backend/``)::

    uv run python -m scripts.e2e_smtp_sink <mail-dir> [port]

``e2e/start.sh`` runs it on 127.0.0.1:2525 and points the backend's ``SMTP_*``
settings at it, so the suite can read the sign-up confirmation link, see a
notification email reach ``sent``, and send a test email, with no real relay.
Each message is written to ``<mail-dir>/<n>.eml`` exactly as the client sent
it. Only the commands the backend's sender uses are understood; anything else
is acknowledged and ignored, and nothing is ever relayed.
"""

import itertools
import socketserver
import sys
import threading
from pathlib import Path

_counter = itertools.count(1)
_counter_lock = threading.Lock()


class _SmtpHandler(socketserver.StreamRequestHandler):
    """Speak just enough SMTP to accept a message and store it."""

    mail_dir: Path

    def _reply(self, line: str) -> None:
        """Send one reply line."""
        self.wfile.write(f"{line}\r\n".encode())

    def handle(self) -> None:
        """Run one SMTP conversation until QUIT or the client hangs up."""
        self._reply("220 e2e-smtp-sink ready")
        while line := self.rfile.readline():
            verb = line.decode(errors="replace").strip().split(" ", 1)[0].upper()
            if verb == "EHLO":
                self._reply("250-e2e-smtp-sink")
                self._reply("250 8BITMIME")
            elif verb == "DATA":
                self._reply("354 end with <CRLF>.<CRLF>")
                self._store(self._read_data())
                self._reply("250 stored")
            elif verb == "QUIT":
                self._reply("221 bye")
                return
            else:
                self._reply("250 ok")

    def _read_data(self) -> bytes:
        """Read the message body up to the lone ``.`` line, undoing dot-stuffing."""
        lines = []
        while (line := self.rfile.readline()) not in (b".\r\n", b".\n", b""):
            lines.append(line[1:] if line.startswith(b"..") else line)
        return b"".join(lines)

    def _store(self, message: bytes) -> None:
        """Write the message to the next numbered file."""
        with _counter_lock:
            n = next(_counter)
        (self.mail_dir / f"{n}.eml").write_bytes(message)


def main() -> None:
    """Serve on 127.0.0.1, saving messages under the directory given as the first argument."""
    mail_dir = Path(sys.argv[1])
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 2525
    mail_dir.mkdir(parents=True, exist_ok=True)
    _SmtpHandler.mail_dir = mail_dir
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    with socketserver.ThreadingTCPServer(("127.0.0.1", port), _SmtpHandler) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
