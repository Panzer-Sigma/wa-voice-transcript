#!/usr/bin/env bash
# One-shot installer: WhatsRust daemon + wa-voice-transcriber plugin + Hermes config. Idempotent.
#   bash install.sh --owner 5511999999999     # first install (your WhatsApp number, digits only)
#   bash install.sh                           # update: re-run anytime, keeps the owner already set
#   flags: --no-whatsrust (plugin only) --no-check (skip checks) --build (compile WhatsRust instead of downloading it)
# Env: HERMES_HOME (default %LOCALAPPDATA%/hermes on Windows, ~/.hermes elsewhere),
#      WHATSRUST_HOME (default ~/whatsrust), WAVT_MODEL (Parakeet quantization, default Q8_0).
set -euo pipefail
SRC="$(cd "$(dirname "$0")" && pwd)"
HERMES_HOME="${HERMES_HOME:-${LOCALAPPDATA:+$LOCALAPPDATA/hermes}}"
HERMES_HOME="${HERMES_HOME:-$HOME/.hermes}"
WHATSRUST_HOME="${WHATSRUST_HOME:-$HOME/whatsrust}"
DEST="$HERMES_HOME/plugins/wa-voice-transcriber"
ENVF="$HERMES_HOME/.env"
QUANT="${WAVT_MODEL:-Q8_0}"
MODEL_DIR="$HERMES_HOME/models/parakeet"
MODEL="$MODEL_DIR/parakeet-ultra-$QUANT.gguf"
MODEL_URL="https://huggingface.co/handy-computer/parakeet-ultra-gguf/resolve/main/parakeet-ultra-$QUANT.gguf"

OWNER="" WHATSRUST=1 CHECK=1 WR_ARGS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --owner) OWNER="${2//[^0-9]/}"; shift ;;
    --no-whatsrust) WHATSRUST=0 ;;
    --no-check) CHECK=0 ;;
    --build) WR_ARGS+=(--build) ;;
    *) echo "unknown flag: $1"; exit 2 ;;
  esac
  shift
done

say() { printf '\n== %s\n' "$*"; }
need() { command -v "$1" >/dev/null 2>&1 || { echo "missing: $1 ($2)"; exit 1; }; }
# Set KEY=VALUE in .env, replacing an existing line. Never prints the value.
setenv() { touch "$ENVF"; grep -v "^$1=" "$ENVF" > "$ENVF.tmp" || true; echo "$1=$2" >> "$ENVF.tmp"; mv "$ENVF.tmp" "$ENVF"; }

need hermes "install Hermes first: https://hermes-agent.nousresearch.com/docs/getting-started/installation"
need curl "curl"
[ -d "$HERMES_HOME/hermes-agent" ] || { echo "no Hermes source at $HERMES_HOME/hermes-agent (set HERMES_HOME)"; exit 1; }
if [ -z "$OWNER" ]; then OWNER="$(grep -s '^WHATSAPP_ALLOWED_USERS=' "$ENVF" | cut -d= -f2 | cut -d, -f1 || true)"; fi
[ -n "$OWNER" ] || { echo "first install needs your WhatsApp number: bash install.sh --owner 5511999999999"; exit 2; }
NODE="$(ls "$HERMES_HOME"/tools/node-*/node.exe "$HERMES_HOME"/tools/node-*/bin/node 2>/dev/null | head -1 || true)"
NODE="${NODE:-$(command -v node || true)}"
[ -n "$NODE" ] || { echo "missing: node (run 'hermes pm install node')"; exit 1; }
NPM="$(dirname "$NODE")/npm"; [ -x "$NPM" ] || [ -f "$NPM.cmd" ] || NPM="$(command -v npm)"
[ -f "$NPM.cmd" ] && NPM="$NPM.cmd"

say "1/7 WhatsRust daemon (receives the voice notes)"
if [ "$WHATSRUST" = 1 ]; then WHATSRUST_HOME="$WHATSRUST_HOME" bash "$SRC/whatsrust/setup.sh" "${WR_ARGS[@]+"${WR_ARGS[@]}"}"; else echo "skipped (--no-whatsrust)"; fi
WR_EXE="$WHATSRUST_HOME/target/release/whatsrust"; [ -f "$WR_EXE.exe" ] && WR_EXE="$WR_EXE.exe"

say "2/7 copy plugin to $DEST"
mkdir -p "$DEST"
( cd "$SRC" && tar --exclude=.git --exclude=node_modules --exclude=__pycache__ --exclude=docs --exclude=./whatsrust --exclude=./get.sh -cf - . ) | ( cd "$DEST" && tar -xf - )

say "3/7 Parakeet worker dependencies"
( cd "$DEST/parakeet" && PATH="$(dirname "$NODE"):$PATH" "$NPM" ci --silent --no-audit --no-fund )

say "4/7 Parakeet model ($QUANT, ~740 MB for Q8_0; skipped if present)"
if [ -s "$MODEL" ]; then echo "present: $MODEL"; else
  mkdir -p "$MODEL_DIR"
  curl -fL --retry 3 -o "$MODEL.part" "$MODEL_URL" && mv "$MODEL.part" "$MODEL"
fi

say "5/7 Hermes config: plugin, WhatsApp locked to the owner, WhatsRust MCP"
hermes plugins enable wa-voice-transcriber || true
hermes config set plugins.entries.wa-voice-transcriber.settings.engine parakeet
hermes config set plugins.entries.wa-voice-transcriber.settings.language pt,en
hermes config set plugins.entries.wa-voice-transcriber.settings.source whatsrust
[ "$QUANT" = "Q8_0" ] || hermes config set plugins.entries.wa-voice-transcriber.settings.parakeet_model "$MODEL"
# The Baileys bridge only SENDS transcripts; the plugin drops every WhatsApp DM before the agent.
# The owner allowlist is the second lock: if the plugin ever fails to load, contacts still can't reach the agent.
setenv WHATSAPP_ENABLED true
setenv WHATSAPP_MODE bot
setenv WHATSAPP_FORWARD_OWNER_MESSAGES true
setenv WHATSAPP_DM_POLICY allowlist
setenv WHATSAPP_ALLOW_ALL_USERS false
setenv WHATSAPP_ALLOWED_USERS "$OWNER"
hermes config set gateway.allow_all_users false || true
if [ -f "$WR_EXE" ]; then
  hermes config set mcp_servers.whatsrust.command "$(cygpath -m "$WR_EXE" 2>/dev/null || echo "$WR_EXE")"
  hermes config set mcp_servers.whatsrust.args '["mcp"]'
  hermes config set mcp_servers.whatsrust.enabled true
fi

say "6/7 WhatsApp bridge fix (also re-applied at every gateway start)"
"$NODE" "$DEST/bridge/local_patches.mjs" "$HERMES_HOME/hermes-agent/scripts/whatsapp-bridge"

say "7/7 checks"
if [ "$CHECK" = 1 ]; then bash "$DEST/check.sh"; else echo "skipped (--no-check)"; fi

cat <<EOF

Installed. Two one-time links on the phone (WhatsApp > Linked devices > Link a device), then a restart:
  1. WhatsRust (receives):   "$WR_EXE" qr --png "$WHATSRUST_HOME/qr.png"   -> scan qr.png
  2. Hermes bridge (sends):  hermes whatsapp                                -> scan the QR it prints
  3. From a normal terminal: hermes gateway restart
  4. Send yourself a voice note. A "Transcrição:" reply appears under it, and
     $HERMES_HOME/logs/agent.log shows: ... sent=True via=whatsrust>baileys
EOF
