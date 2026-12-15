"""Runs bridge/local_patches.mjs against the installed WhatsApp bridge. Never raises."""

from __future__ import annotations

import logging
import os
import subprocess
from pathlib import Path

logger = logging.getLogger("wa-voice-transcriber")

_PATCHER = Path(__file__).parent / "bridge" / "local_patches.mjs"


def bridge_dir() -> Path:
    home = Path(os.environ.get("HERMES_HOME") or Path(os.environ.get("LOCALAPPDATA", "")) / "hermes")
    return Path(os.environ.get("WAVT_BRIDGE_DIR") or home / "hermes-agent" / "scripts" / "whatsapp-bridge")


def ensure_bridge_patches() -> bool:
    target = bridge_dir()
    if not (target / "package.json").is_file():
        return False
    try:
        from hermes_constants import find_node_executable

        node = find_node_executable("node") or "node"
        r = subprocess.run([node, str(_PATCHER), str(target)], capture_output=True, text=True,
                           timeout=30, stdin=subprocess.DEVNULL, check=False)
    except BaseException as exc:
        logger.warning("bridge patch check failed to run: %r", exc)
        return False
    log = logger.info if r.returncode == 0 else logger.warning
    for line in (r.stdout + r.stderr).splitlines():
        log("%s", line)
    return r.returncode == 0
