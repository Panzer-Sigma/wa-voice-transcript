"""Real-dispatch verification for wa-voice-transcriber.

Run with Hermes' own interpreter from the install root:
    python plugins/wa-voice-transcriber/tests/test_gate.py

The FIRST check goes through ``hermes_cli.lifecycle.ainvoke_hook``, the same
path the gateway uses. Calling the hook method directly is a proxy, not a test:
ainvoke_hook introspects the signature and swallows exceptions fail-open, so an
import crash is invisible to direct calls.
"""

from __future__ import annotations

import asyncio
import os
import sys
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

HERMES_HOME = Path(os.environ.get("HERMES_HOME") or (Path(os.environ["LOCALAPPDATA"]) / "hermes"))
PLUGIN_DIR = Path(__file__).resolve().parent.parent
SRC = HERMES_HOME / "hermes-agent"
sys.path.insert(0, str(SRC))
for env in (HERMES_HOME / "installs").glob("*/environments/*/venv/Lib/site-packages"):
    sys.path.append(str(env))

from gateway.platforms.event import MessageType  # noqa: E402

PASS: list[str] = []
FAIL: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    (PASS if ok else FAIL).append(f"{name}{(' — ' + detail) if detail else ''}")
    print(f"{'PASS' if ok else 'FAIL'}  {name}{(' — ' + detail) if detail else ''}", flush=True)


# ---- fakes ---------------------------------------------------------------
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
    def __init__(self, ok=True):
        self.sends: list[tuple] = []
        self._ok = ok

    async def send(self, chat_id, content, reply_to=None, metadata=None):
        self.sends.append((chat_id, content, reply_to, metadata))
        return _Result(success=self._ok)


class _Gateway:
    def __init__(self, adapter):
        self.adapter = adapter
        self.adapters = {}

    def _delivery_adapter_for(self, source):
        return self.adapter


def make_wav(path: Path, seconds=1.0) -> Path:
    """A real (silent) WAV so faster-whisper has decodable input."""
    with wave.open(str(path), "w") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\0\0" * int(16000 * seconds))
    return path


def event(tmp: Path, *, mtype=MessageType.VOICE, chat_type="dm", platform="whatsapp",
          own=False, media=True, mid="MSG1", mime="audio/ogg", sent=None):
    from gateway.platforms.event import MessageEvent

    urls, mimes = ([], [])
    if media:
        clip = make_wav(tmp / f"{mid}.wav")
        urls, mimes = ([str(clip)], [mime])
    return MessageEvent(
        text="", message_type=mtype, message_id=mid,
        source=_Source(chat_type=chat_type, platform=_Platform(platform)),
        media_urls=urls, media_types=mimes,
        metadata={"whatsapp_from_owner": True} if own else {},
        raw_message={"mediaType": "ptt", "fromOwner": own,
                     **({"timestamp": sent} if sent is not None else {})},
    )


# ---- 1. the real dispatch path -------------------------------------------
async def test_real_dispatch(tmp: Path):
    from hermes_cli import plugins
    from hermes_cli.lifecycle import ainvoke_hook

    plugins.has_hook("pre_gateway_dispatch")  # forces discovery
    mgr = plugins.get_plugin_manager()
    hooks = mgr._hooks.get("pre_gateway_dispatch", [])
    names = [getattr(getattr(h, "__self__", h), "__module__", str(h)) for h in hooks]
    mine = [n for n in names if "wa_voice_transcriber" in n or "wa-voice-transcriber" in n]
    check("registered in the live registry", bool(mine), f"subscribers={names}")

    adapter = _Adapter()
    gw = _Gateway(adapter)
    ev = event(tmp, mid="REAL1")
    results = await ainvoke_hook(
        "pre_gateway_dispatch", event=ev, gateway=gw, session_store=None
    )
    skips = [r for r in results if isinstance(r, dict) and r.get("action") == "skip"]
    check("real dispatch drops a DM voice note", bool(skips), f"results={results}")
    await asyncio.sleep(0)
    return skips


# ---- 2..n gate policy ----------------------------------------------------
async def test_policy(tmp: Path):
    # Load the package by path so the hyphenated dir name is importable.
    import importlib.util

    pkg_dir = PLUGIN_DIR  # the copy under test, not necessarily the installed one
    spec = importlib.util.spec_from_file_location(
        "wavt_pkg", pkg_dir / "__init__.py", submodule_search_locations=[str(pkg_dir)]
    )
    pkg = importlib.util.module_from_spec(spec)
    sys.modules["wavt_pkg"] = pkg
    spec.loader.exec_module(pkg)

    from wavt_pkg import filters, poster, settings as settings_mod  # noqa
    from wavt_pkg.gate import _DROP, TranscriptionGate

    # This suite covers the Baileys source; the WhatsRust source has tests/test_whatsrust_source.py.
    s = settings_mod.Settings(**{**settings_mod.load(None).__dict__, "source": "baileys"})
    check("no safety escape hatch in defaults",
          not any(k in settings_mod.DEFAULTS for k in ("drop_turn", "appliance_mode", "passthrough")),
          f"keys={sorted(settings_mod.DEFAULTS)}")

    class FakeT:
        def __init__(self, text="olá mundo", err=None):
            self.text, self.err, self.calls = text, err, 0

        async def transcribe(self, path):
            self.calls += 1
            return self.text, self.err

    # non-WhatsApp passes through
    g = TranscriptionGate(s, FakeT())
    r = await g.handle(event=event(tmp, platform="telegram", mid="TG"), gateway=_Gateway(_Adapter()))
    check("non-WhatsApp passes through untouched", r is None, repr(r))

    # group chat passes through
    r = await g.handle(event=event(tmp, chat_type="group", mid="GRP"), gateway=_Gateway(_Adapter()))
    check("WhatsApp group passes through", r is None, repr(r))

    # DM text is dropped, never answered
    a = _Adapter(); gw = _Gateway(a)
    r = await g.handle(event=event(tmp, mtype=MessageType.TEXT, media=False, mid="TXT"), gateway=gw)
    await asyncio.sleep(0.05)
    check("DM text dropped with no reply", r is _DROP and not a.sends, f"{r} sends={a.sends}")

    # contact voice note: transcript quote-replied
    t = FakeT(); a = _Adapter(); gw = _Gateway(a)
    g = TranscriptionGate(s, t)
    r = await g.handle(event=event(tmp, mid="C1"), gateway=gw)
    for _ in range(50):
        await asyncio.sleep(0.02)
        if a.sends:
            break
    ok = r is _DROP and len(a.sends) == 1 and a.sends[0][2] == "C1" and "olá mundo" in a.sends[0][1]
    check("contact voice note → quote-reply under it", ok, f"{r} sends={a.sends}")

    # owner voice note also transcribed, quoting the owner's own message id
    t = FakeT(); a = _Adapter(); gw = _Gateway(a)
    g = TranscriptionGate(s, t)
    r = await g.handle(event=event(tmp, own=True, mid="O1"), gateway=gw)
    for _ in range(50):
        await asyncio.sleep(0.02)
        if a.sends:
            break
    check("owner's own voice note transcribed + quoted",
          r is _DROP and len(a.sends) == 1 and a.sends[0][2] == "O1", f"{r} sends={a.sends}")

    # dedupe: same message id twice → one transcript
    t = FakeT(); a = _Adapter(); gw = _Gateway(a)
    g = TranscriptionGate(s, t)
    await g.handle(event=event(tmp, mid="DUP"), gateway=gw)
    await g.handle(event=event(tmp, mid="DUP"), gateway=gw)
    for _ in range(50):
        await asyncio.sleep(0.02)
        if a.sends:
            break
    await asyncio.sleep(0.1)
    check("redelivery does not double-post", len(a.sends) == 1 and t.calls == 1,
          f"sends={len(a.sends)} stt_calls={t.calls}")

    # STT failure still drops, no send
    t = FakeT(text=None, err="boom"); a = _Adapter(); gw = _Gateway(a)
    g = TranscriptionGate(s, t)
    r = await g.handle(event=event(tmp, mid="ERR"), gateway=gw)
    await asyncio.sleep(0.2)
    check("STT failure fails closed", r is _DROP and not a.sends, f"{r} sends={a.sends}")

    # send refused still drops
    t = FakeT(); a = _Adapter(ok=False); gw = _Gateway(a)
    g = TranscriptionGate(s, t)
    r = await g.handle(event=event(tmp, mid="REF"), gateway=gw)
    await asyncio.sleep(0.2)
    check("send refused fails closed", r is _DROP, repr(r))

    # a raising transcriber must not leak out of the hook
    class Boom:
        async def transcribe(self, path):
            raise RuntimeError("kaboom")

    g = TranscriptionGate(s, Boom())
    r = await g.handle(event=event(tmp, mid="BOOM"), gateway=_Gateway(_Adapter()))
    await asyncio.sleep(0.2)
    check("raising STT still drops", r is _DROP, repr(r))

    # transcript starting with "/" is neutralized
    body = poster.format_transcript("H", "/slash me")
    check("slash-command transcript neutralized", "\u200b/slash" in body, repr(body))

    # include_own=False still drops (never answers)
    s2 = settings_mod.Settings(**{**s.__dict__, "include_own": False})
    t = FakeT(); a = _Adapter(); gw = _Gateway(a)
    g = TranscriptionGate(s2, t)
    r = await g.handle(event=event(tmp, own=True, mid="NO_OWN"), gateway=gw)
    await asyncio.sleep(0.2)
    check("include_own=False: skipped but still dropped",
          r is _DROP and not a.sends and t.calls == 0, f"{r} sends={a.sends}")

    # backlog replayed after an outage: stale clip skipped, still dropped; fresh one still transcribed
    import time as _time
    now = _time.time()
    t = FakeT(); a = _Adapter(); gw = _Gateway(a)
    g = TranscriptionGate(s, t)
    r = await g.handle(event=event(tmp, mid="STALE", sent=int(now - 3 * 3600)), gateway=gw)
    r_long = await g.handle(event=event(tmp, mid="STALE_LONG", sent={"low": int(now - 3600), "high": 0}), gateway=gw)
    await asyncio.sleep(0.2)
    check("stale backlog clip skipped, still dropped",
          r is _DROP and r_long is _DROP and not a.sends and t.calls == 0, f"{r} sends={a.sends} calls={t.calls}")
    r = await g.handle(event=event(tmp, mid="FRESH", sent=str(int(now - 30))), gateway=gw)
    for _ in range(50):
        await asyncio.sleep(0.02)
        if a.sends:
            break
    check("fresh clip (30s old) still transcribed", len(a.sends) == 1 and a.sends[0][2] == "FRESH", f"sends={a.sends}")

    # oversized clip skipped, still dropped
    s3 = settings_mod.Settings(**{**s.__dict__, "max_bytes": 10})
    t = FakeT(); a = _Adapter(); gw = _Gateway(a)
    g = TranscriptionGate(s3, t)
    r = await g.handle(event=event(tmp, mid="BIG"), gateway=gw)
    await asyncio.sleep(0.2)
    check("oversized clip skipped, still dropped",
          r is _DROP and not a.sends and t.calls == 0, f"{r} sends={a.sends}")


# ---- real local STT on a real clip ---------------------------------------
async def test_real_stt(tmp: Path):
    import importlib.util
    import time

    pkg_dir = PLUGIN_DIR  # the copy under test, not necessarily the installed one
    spec = importlib.util.spec_from_file_location(
        "wavt_pkg2", pkg_dir / "__init__.py", submodule_search_locations=[str(pkg_dir)]
    )
    pkg = importlib.util.module_from_spec(spec)
    sys.modules["wavt_pkg2"] = pkg
    spec.loader.exec_module(pkg)
    from wavt_pkg2.transcriber import Transcriber

    tr = Transcriber(1, "")
    clip = make_wav(tmp / "silence.wav", 1.5)
    t0 = time.time()
    text, err = await tr.transcribe(clip)
    took = time.time() - t0
    # Silence may legitimately produce no text; what matters is that the local
    # backend ran without an import/config error.
    hard_fail = bool(err) and "empty transcript" not in str(err)
    check("local faster-whisper backend runs", not hard_fail,
          f"model={tr.model_name()} text={text!r} err={err!r} {took:.1f}s")


async def main():
    tmp = Path(os.environ.get("TMPDIR") or ".") / "wavt-tests"
    tmp.mkdir(parents=True, exist_ok=True)
    await test_real_dispatch(tmp)
    await test_policy(tmp)
    await test_real_stt(tmp)
    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    if FAIL:
        for f in FAIL:
            print("  FAILED:", f)
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
