"""End-to-end: a real Opus voice note through the gate, with real local STT.

Measures per-clip transcription time and asserts the transcript actually comes
back as a quote-reply on the voice note's message id.
"""

from __future__ import annotations

import asyncio
import importlib.util
import os
import statistics
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

HERMES_HOME = Path(os.environ.get("HERMES_HOME") or (Path(os.environ["LOCALAPPDATA"]) / "hermes"))
SRC = HERMES_HOME / "hermes-agent"
sys.path.insert(0, str(SRC))
for env in (HERMES_HOME / "installs").glob("*/environments/*/venv/Lib/site-packages"):
    sys.path.append(str(env))

from gateway.platforms.event import MessageEvent, MessageType  # noqa: E402

CLIP = Path(sys.argv[1]) if len(sys.argv) > 1 else (
    HERMES_HOME / "cache" / "scratch" / "wavt_speech.ogg"
)


class _Platform:
    def __init__(self, value):
        self.value = value


@dataclass
class _Source:
    chat_id: str = "5511999999999@s.whatsapp.net"
    chat_type: str = "dm"
    platform: Any = field(default_factory=lambda: _Platform("whatsapp"))


@dataclass
class _Result:
    success: bool = True
    error: Optional[str] = None


class _Adapter:
    def __init__(self):
        self.sends: list[tuple] = []

    async def send(self, chat_id, content, reply_to=None, metadata=None):
        self.sends.append((chat_id, content, reply_to, metadata))
        return _Result()


class _Gateway:
    def __init__(self, adapter):
        self.adapter = adapter

    def _delivery_adapter_for(self, source):
        return self.adapter


def load_pkg():
    pkg_dir = HERMES_HOME / "plugins" / "wa-voice-transcriber"
    spec = importlib.util.spec_from_file_location(
        "wavt_e2e", pkg_dir / "__init__.py", submodule_search_locations=[str(pkg_dir)]
    )
    pkg = importlib.util.module_from_spec(spec)
    sys.modules["wavt_e2e"] = pkg
    spec.loader.exec_module(pkg)
    return pkg


async def main():
    if not CLIP.is_file():
        print(f"FAIL  clip not found: {CLIP}")
        return 1
    load_pkg()
    from wavt_e2e import settings as settings_mod
    from wavt_e2e.gate import _DROP, TranscriptionGate
    from wavt_e2e.transcriber import Transcriber

    s = settings_mod.Settings(**{**settings_mod.load(None).__dict__, "source": "baileys"})
    tr = Transcriber(s.concurrency, s.language)
    print(f"model={tr.model_name()} clip={CLIP.name} ({CLIP.stat().st_size} bytes)")

    times: list[float] = []
    failures = 0
    for i, own in enumerate([False, True, False]):
        adapter = _Adapter()
        gw = _Gateway(adapter)
        gate = TranscriptionGate(s, tr)
        ev = MessageEvent(
            text="", message_type=MessageType.VOICE, message_id=f"E2E{i}",
            source=_Source(), media_urls=[str(CLIP)], media_types=["audio/ogg"],
            metadata={"whatsapp_from_owner": True} if own else {},
            raw_message={"mediaType": "ptt", "fromOwner": own},
        )
        t0 = time.time()
        verdict = await gate.handle(event=ev, gateway=gw)
        returned = time.time() - t0
        for _ in range(3000):
            await asyncio.sleep(0.02)
            if adapter.sends:
                break
        took = time.time() - t0
        ok = verdict is _DROP and len(adapter.sends) == 1 and adapter.sends[0][2] == f"E2E{i}"
        if ok:
            times.append(took)
        else:
            failures += 1
        body = adapter.sends[0][1] if adapter.sends else "(nothing sent)"
        print(f"{'PASS' if ok else 'FAIL'}  clip {i} own={own} "
              f"dispatch_returned_in={returned*1000:.0f}ms transcript_in={took:.1f}s")
        print(f"      -> {body!r}")

    if times:
        print(f"\nmedian transcription+send: {statistics.median(times):.1f}s "
              f"over {len(times)} clips (model={tr.model_name()})")
    print(f"{len(times)} passed, {failures} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
