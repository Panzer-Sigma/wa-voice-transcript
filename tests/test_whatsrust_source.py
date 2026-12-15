"""The WhatsRust source, end to end against a fake WhatsRust daemon.

A local HTTP server plays WhatsRust: it streams SSE ``inbound`` events and records every
``POST /send`` (the Baileys bridge). The real WhatsRustSource consumes it, with a stub transcriber.

Checks what a user can observe: a DM voice note gets exactly one quoted transcript, and nothing
else (groups, texts, stale clips, repeats, voice notes without a saved file) gets a reply.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, ".")

CLIP = Path(tempfile.mkstemp(suffix=".ogg")[1])
CLIP.write_bytes(b"OggS" + b"\0" * 64)
NOW = int(time.time())


def voice(mid, *, group=False, own=False, path: str | None = str(CLIP), age=0):
    return {"sequence": 1, "bridge_id": "default", "id": mid,
            "jid": "120363@g.us" if group else "5511900000000@s.whatsapp.net",
            "sender": "5511900000000", "sender_raw": "1234@lid", "timestamp": NOW - age,
            "is_from_me": own, "is_group": group,
            "content": {"type": "audio", "mime": "audio/ogg", "seconds": 2, "is_voice": True, "path": path}}


EVENTS = [
    voice("DM1"),                                                    # contact DM → reply
    voice("DM1"),                                                    # redelivery → no second reply
    voice("OWN1", own=True),                                         # owner's own note → reply
    voice("GRP1", group=True),                                       # group → ignored
    voice("OLD1", age=3600),                                         # backlog → ignored
    voice("NOFILE", path=None),                                      # no saved file → ignored
    {**voice("TXT1"), "content": {"type": "text", "body": "oi"}},   # text → ignored
]
REPLIES: list[dict] = []


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for e in EVENTS:
            self.wfile.write(f"event: inbound\ndata: {json.dumps(e)}\n\n".encode())
        self.wfile.write(b"event: heartbeat\ndata: {}\n\n")
        self.wfile.flush()
        time.sleep(3)

    def do_POST(self):
        REPLIES.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"ok":true,"id":"X"}')


def main() -> int:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    os.environ["WAVT_WHATSRUST_URL"] = os.environ["WAVT_BAILEYS_URL"] = f"http://127.0.0.1:{srv.server_address[1]}"

    spec = importlib.util.spec_from_file_location("wavt_wr", PLUGIN / "__init__.py",
                                                  submodule_search_locations=[str(PLUGIN)])
    sys.modules["wavt_wr"] = pkg = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pkg)
    from wavt_wr import settings as settings_mod, whatsrust_source as ws

    ws.LOCK_PORT = 0  # an ephemeral port: never collides with the live gateway's consumer

    class Stub:
        def _run(self, path):
            return "olá mundo", None

    s = settings_mod.load(None)
    ok = ws.WhatsRustSource(s, Stub()).start()
    deadline = time.time() + 10
    while time.time() < deadline and len(REPLIES) < 2:
        time.sleep(0.1)
    time.sleep(1)  # let any wrong extra reply land

    ids = sorted(r["replyTo"] for r in REPLIES)
    failures = 0
    for name, cond, detail in [
        ("source started", ok, ok),
        ("one reply per DM voice note, nothing else", ids == ["DM1", "OWN1"], ids),
        ("reply quotes the note in its own chat", all(r["chatId"].endswith("@s.whatsapp.net") for r in REPLIES), REPLIES[:1]),
        ("reply carries the transcript", all("olá mundo" in r["message"] for r in REPLIES), [r["message"] for r in REPLIES]),
    ]:
        print(f"{'PASS' if cond else 'FAIL'}  {name} — {detail}")
        failures += not cond
    print(f"{4 - failures} passed, {failures} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
