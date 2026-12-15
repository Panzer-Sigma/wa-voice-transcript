#!/usr/bin/env bash
# Every check for the WhatsApp transcriber, in the order a failure is cheapest to read.
# Same command locally and in CI: `bash plugins/wa-voice-transcriber/check.sh`.
# Env: HERMES_HOME (default %LOCALAPPDATA%/hermes or ~/.hermes), NODE, PYTHON.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && (pwd -W 2>/dev/null || pwd))"  # -W: native path for node.exe on Windows
HERMES_HOME="${HERMES_HOME:-${LOCALAPPDATA:+$LOCALAPPDATA/hermes}}"
HERMES_HOME="${HERMES_HOME:-$HOME/.hermes}"
NODE="${NODE:-$(ls "$HERMES_HOME"/tools/node-*/node* 2>/dev/null | head -1 || true)}"
NODE="${NODE:-node}"
PYTHON="${PYTHON:-$(ls "$HERMES_HOME"/tools/python-*/python* 2>/dev/null | head -1 || true)}"
PYTHON="${PYTHON:-python3}"
export WAVT_BRIDGE_DIR="${WAVT_BRIDGE_DIR:-$HERMES_HOME/hermes-agent/scripts/whatsapp-bridge}"

echo "== 0/5 gate registers inside Hermes' plugin load budget (else DMs reach the agent)"
(cd "$HERMES_HOME/hermes-agent" && "$PYTHON" "$HERE/tests/test_load_budget.py")

echo "== 1/5 bridge patch guard (crash regression, update self-heal, no bare .pipe)"
"$NODE" --test "$HERE/bridge/baileys_download_error.test.mjs"

echo "== 2/5 bridge suite"
(cd "$WAVT_BRIDGE_DIR" && "$NODE" --test)

echo "== 3/5 desktop chat attachments (no false fallback warning)"
(cd "$HERMES_HOME/hermes-agent" && "$PYTHON" "$HERE/tests/test_desktop_media.py")

echo "== 5/5 whatsrust source (event stream in, quoted reply out)"
(cd "$HERMES_HOME/hermes-agent" && "$PYTHON" "$HERE/tests/test_whatsrust_source.py")

echo "== 4/5 transcriber gate (real dispatch, policy, local STT)"
(cd "$HERMES_HOME/hermes-agent" && "$PYTHON" "$HERE/tests/test_gate.py")
