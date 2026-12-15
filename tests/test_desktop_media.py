"""Desktop chat attachments: a MEDIA: file counts as delivered and logs no fallback warning.

Run from the Hermes source dir (``cd $HERMES_HOME/hermes-agent``) so ``gateway`` imports.
Fails on a stock Hermes without the plugin's fix, passes with it applied.
"""
from __future__ import annotations

import asyncio
import importlib.util
import logging
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, ".")
for _env in (Path(os.environ.get("HERMES_HOME") or Path(os.environ.get("LOCALAPPDATA", "")) / "hermes")
             / "installs").glob("*/environments/*/venv/Lib/site-packages"):
    sys.path.append(str(_env))  # Hermes' own deps (ruamel etc.), same as test_gate.py
PLUGIN = Path(__file__).resolve().parent.parent


def _load_fix():
    spec = importlib.util.spec_from_file_location("wavt_desktop_media", PLUGIN / "desktop_media.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run(apply_fix: bool) -> list[str]:
    from gateway.session_local import LocalSessionAdapter

    if apply_fix:
        print("apply():", _load_fix().apply())
    problems, records = [], []
    handler = logging.Handler()
    handler.emit = records.append
    logging.getLogger().addHandler(handler)
    attachment = Path(tempfile.mkdtemp()) / "attachment.png"
    attachment.write_bytes(b"x")
    adapter = LocalSessionAdapter(SimpleNamespace(runner=None))
    for method, kw in (("send_image_file", "image_path"), ("send_document", "file_path"),
                       ("send_video", "video_path"), ("send_voice", "audio_path")):
        records.clear()
        result = asyncio.run(getattr(adapter, method)(chat_id="local-1", **{kw: str(attachment)}))
        warned = [r.getMessage() for r in records if "fallback" in r.getMessage()]
        if not result.success or warned:
            problems.append(f"{method}: success={result.success} warnings={warned}")
    return problems


if __name__ == "__main__":
    problems = run(apply_fix="--without-fix" not in sys.argv)
    for p in problems:
        print("FAIL ", p)
    print("PASS  desktop media delivered without fallback" if not problems else f"{len(problems)} failed")
    raise SystemExit(1 if problems else 0)
