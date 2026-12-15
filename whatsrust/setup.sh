#!/usr/bin/env bash
# Builds and installs the WhatsRust daemon the transcriber listens to. Idempotent: re-run to update.
#   bash whatsrust/setup.sh               # prebuilt binary (Windows/Linux x86_64) or build, + autostart (Windows)
#   bash whatsrust/setup.sh --no-autostart
#   bash whatsrust/setup.sh --build       # always build from the pinned sources (needs rustup)
# Env: WHATSRUST_HOME (default: $HOME/whatsrust; the patched library goes next to it, as
#      ../whatsapp-rust, because .cargo/config.toml points there by relative path),
#      WAVT_RELEASE_URL (where prebuilt binaries come from; default: this repo's latest release).
#
# Result: WHATSRUST_HOME/target/release/whatsrust(.exe), a daemon on 127.0.0.1:7270, and on
# Windows a "WhatsRust Daemon" logon task that restarts it 15 s after any exit.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && (pwd -W 2>/dev/null || pwd))"  # -W: native path, so git.exe/cargo.exe can read it on Windows
WR="${WHATSRUST_HOME:-$HOME/whatsrust}"
WR="$(cygpath -m "$WR" 2>/dev/null || echo "$WR")"
LIB="$(dirname "$WR")/whatsapp-rust"
WR_URL=https://github.com/199-biotechnologies/whatsrust
WR_REV=3dc30159cab57dbba497875974217361f6373451
LIB_URL=https://github.com/199-biotechnologies/whatsapp-rust
LIB_REV=9fb13a7bb1f91c3e32eccc517db2566068f15f33
RELEASE_URL="${WAVT_RELEASE_URL:-https://github.com/Panzer-Sigma/wa-voice-transcript/releases/latest/download}"

AUTOSTART=1 BUILD=0
for a in "$@"; do
  case "$a" in
    --no-autostart) AUTOSTART=0 ;;
    --build) BUILD=1 ;;
    *) echo "unknown flag: $a"; exit 2 ;;
  esac
done

say() { printf '\n== %s\n' "$*"; }
need() { command -v "$1" >/dev/null 2>&1 || { echo "missing: $1 ($2)"; exit 1; }; }

# Release asset built by .github/workflows/release.yml from the same pins and patches; empty if none fits.
ASSET=""
case "$(uname -s)-$(uname -m)" in
  MINGW*-x86_64|MSYS*-x86_64|CYGWIN*-x86_64) ASSET=whatsrust-windows-x86_64.exe ;;
  Linux-x86_64) ASSET=whatsrust-linux-x86_64 ;;
esac

# Puts the prebuilt binary where a source build would. Returns 1 to fall back to building.
fetch_prebuilt() {
  [ "$BUILD" = 0 ] && [ -n "$ASSET" ] || return 1
  local out="$WR/target/release/whatsrust" tmp
  case "$ASSET" in *.exe) out="$out.exe" ;; esac
  tmp="$(mktemp -d)"
  if ! curl -fsSL --retry 3 -o "$tmp/$ASSET" "$RELEASE_URL/$ASSET" || ! curl -fsSL --retry 3 -o "$tmp/SHA256SUMS" "$RELEASE_URL/SHA256SUMS"; then
    rm -rf "$tmp"; echo "no prebuilt binary, building instead"; return 1
  fi
  ( cd "$tmp" && grep " $ASSET\$" SHA256SUMS | sha256sum -c --quiet - ) || { rm -rf "$tmp"; echo "checksum mismatch: refusing the download"; exit 1; }
  mkdir -p "$WR/target/release"
  if [ -f "$out" ]; then mv -f "$out" "${out%.exe}.prev.exe" 2>/dev/null || true; fi  # a running exe can't be overwritten on Windows
  mv "$tmp/$ASSET" "$out"; chmod +x "$out"; rm -rf "$tmp"
  echo "prebuilt: $out (from $RELEASE_URL)"
}

if fetch_prebuilt; then
  say "1/4 sources: skipped (prebuilt binary)"
  say "2/4 build: skipped (prebuilt binary; --build compiles from source)"
else
need git "https://git-scm.com"
need cargo "install rustup: https://rustup.rs (the nightly toolchain is pinned by the repo and installs itself)"

# Clone at the pinned commit and apply our patch once. A tree that already carries the patch is left alone.
checkout() {  # dir url rev patch marker
  local dir=$1 url=$2 rev=$3 patch=$4 marker=$5
  if [ ! -d "$dir/.git" ]; then git clone -q "$url" "$dir"; fi
  if grep -rqs "$marker" "$dir/src"; then echo "already patched: $dir"; return; fi
  git -C "$dir" fetch -q origin "$rev" 2>/dev/null || true
  git -C "$dir" checkout -q "$rev"
  git -C "$dir" apply --whitespace=nowarn "$patch"
  echo "patched: $dir"
}

say "1/4 sources (pinned upstream + local patches)"
checkout "$LIB" "$LIB_URL" "$LIB_REV" "$HERE/patches/whatsapp-rust.patch" "request_missing_app_state_keys"
checkout "$WR" "$WR_URL" "$WR_REV" "$HERE/patches/whatsrust.patch" "WHATSRUST_VOICE_DIR"
mkdir -p "$WR/.cargo"
cp "$HERE/cargo-config.toml" "$WR/.cargo/config.toml"   # gitignored upstream: without it the patched library is ignored

say "2/4 build (5-8 min the first time)"
EXE="$WR/target/release/whatsrust"; [ -f "$EXE.exe" ] && EXE="$EXE.exe"
if [ -f "$EXE" ]; then mv -f "$EXE" "${EXE%.exe}.prev.exe" 2>/dev/null || true; fi  # a running exe can't be overwritten on Windows
( cd "$WR" && cargo build --release --bin whatsrust )
fi
EXE="$WR/target/release/whatsrust"; [ -f "$EXE.exe" ] && EXE="$EXE.exe"
grep -aq WHATSRUST_VOICE_DIR "$EXE" || { echo "binary lacks the voice-note patch"; exit 1; }

say "3/4 autostart"
mkdir -p "$WR/scripts/autostart"
cp "$HERE/autostart/run-daemon.cmd" "$HERE/autostart/run-hidden.vbs" "$WR/scripts/autostart/"
if [ "$AUTOSTART" = 0 ]; then
  echo "skipped"
elif command -v schtasks.exe >/dev/null 2>&1; then
  VBS="$(cygpath -w "$WR/scripts/autostart/run-hidden.vbs" 2>/dev/null || echo "$WR/scripts/autostart/run-hidden.vbs")"
  schtasks.exe //Create //F //TN "WhatsRust Daemon" //SC ONLOGON //RL LIMITED //TR "wscript.exe \"$VBS\"" >/dev/null
  # Start now unless a daemon already answers (its supervisor loop picks up the new exe on next restart).
  curl -s -m3 http://127.0.0.1:7270/api/status >/dev/null || schtasks.exe //Run //TN "WhatsRust Daemon" >/dev/null
  echo "scheduled task 'WhatsRust Daemon' installed"
else
  echo "not Windows: run '$EXE' under your service manager (systemd/launchd), working dir $WR"
fi

say "4/4 status"
if [ "$AUTOSTART" = 1 ]; then for _ in $(seq 1 20); do curl -s -m3 http://127.0.0.1:7270/api/status && break; sleep 3; done; else echo "skipped (--no-autostart)"; fi
cat <<EOF

WhatsRust built: $EXE
If the status above says "connected":false, link it once (phone: WhatsApp > Linked devices > Link a device):
  "$EXE" qr --png "$WR/qr.png"     # then open qr.png and scan it
EOF
