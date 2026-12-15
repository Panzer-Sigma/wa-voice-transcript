#!/usr/bin/env bash
# One-line install: clones (or updates) this repo, then runs install.sh with your arguments.
#   curl -fsSL https://raw.githubusercontent.com/Panzer-Sigma/wa-voice-transcript/main/get.sh | bash -s -- --owner 5511999999999
# Env: WAVT_DIR (where the repo is cloned; default ~/wa-voice-transcript).
set -euo pipefail
REPO=https://github.com/Panzer-Sigma/wa-voice-transcript.git
DIR="${WAVT_DIR:-$HOME/wa-voice-transcript}"
command -v git >/dev/null 2>&1 || { echo "missing: git (https://git-scm.com)"; exit 1; }
if [ -d "$DIR/.git" ]; then git -C "$DIR" pull -q --ff-only; else git clone -q "$REPO" "$DIR"; fi
exec bash "$DIR/install.sh" "$@"
