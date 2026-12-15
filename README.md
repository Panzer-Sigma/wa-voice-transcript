# wa-voice-transcriber

[![check](https://github.com/Panzer-Sigma/wa-voice-transcript/actions/workflows/check.yml/badge.svg)](https://github.com/Panzer-Sigma/wa-voice-transcript/actions/workflows/check.yml) [![License](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](LICENSE) [![Release](https://img.shields.io/github/v/release/Panzer-Sigma/wa-voice-transcript)](https://github.com/Panzer-Sigma/wa-voice-transcript/releases)

<p align="center"><img src="docs/demo.gif" width="480" alt="Recording a WhatsApp voice note; a few seconds later a quoted reply with the transcript appears under it"></p>

A [Hermes Agent](https://hermes-agent.nousresearch.com/) plugin that transcribes every WhatsApp voice note in your DMs, yours and your contacts', on your own machine. Each transcript is posted as a quoted reply under the voice note, in the same chat. The AI agent is never involved.

## How it differs from Hermes' built-in transcription

Hermes core transcribes a voice note as the first step of an agent turn: only senders allowed to talk to the agent are transcribed, and the agent then answers. To get transcripts of your contacts' voice notes from core, you would have to let those contacts talk to your agent. This plugin separates transcription from the agent:

| | Hermes core (checked against v0.23.3) | wa-voice-transcript |
|---|---|---|
| Whose voice notes are transcribed | Only senders on the agent's allowlist (transcription runs after the authorization check) | Every DM, both directions: yours and your contacts' |
| What happens next | The transcript becomes the agent's input, and the agent replies | Nothing else. The agent never runs for WhatsApp DMs, so it can't answer a contact and no LLM tokens are spent |
| How the transcript appears | A separate `🎙️ "…"` echo message | A quoted reply under the voice note it belongs to |
| Speech engine | Local faster-whisper by default, or an API provider | Always local: Parakeet (transcribe.cpp GGUF), with faster-whisper as fallback. No API key, audio never leaves the host |
| Receiving messages | The Baileys bridge only | WhatsRust receives and the Baileys bridge sends, so transcripts keep coming when the bridge stops getting live messages. Also fixes a bridge crash on cut-off media downloads, with a CI test |

## Features

- **Local speech-to-text.** Parakeet is the main engine and faster-whisper is the fallback. No audio leaves the machine.
- **Every DM, both directions.** It transcribes the voice notes you send and the ones your contacts send. Groups are skipped.
- **The AI never answers your contacts.** Every WhatsApp DM is dropped before Hermes' agent runs, and Hermes' WhatsApp access is locked to your own number as a second safeguard.
- **No backlog floods.** Voice notes older than 10 minutes are skipped, so a reconnect after an outage doesn't post a pile of late transcripts.

Setting it up on another machine with an LLM agent? Give it [`llms.txt`](llms.txt). It has the same steps written as a checklist with verification commands.

## How it works

Two WhatsApp linked devices on your account each do one job:

```text
 your phone ── voice note ──►  WhatsRust daemon (Rust, 127.0.0.1:7270)
                                 saves the clip to whatsrust/voice_notes/<id>.ogg
                                 announces it on GET /api/events (SSE)
                                         │
                                         ▼
                               wa-voice-transcriber (inside the Hermes gateway)
                                 Parakeet → text
                                         │
                                         ▼
 your phone ◄── quoted reply ──  Hermes WhatsApp bridge (Baileys, 127.0.0.1:3000)  POST /send
```

Why two devices:

| Job | Device | Why |
|---|---|---|
| **Receive** | WhatsRust | It kept receiving everything while the Baileys bridge went "deaf" twice. In that state the bridge stays connected, but WhatsApp stops delivering live messages to it. |
| **Send** | Baileys bridge | The phone could not decrypt WhatsRust's sends. They showed as *"Waiting for this message"*. Bridge sends always display correctly. |

WhatsRust also gives Hermes its `whatsrust_*` MCP tools: search, history, digests. The Baileys bridge still feeds every WhatsApp DM to the plugin's `pre_gateway_dispatch` gate, which drops them all. That gate is what keeps the agent from ever replying in WhatsApp.

## What is in this repository

| Path | What it is |
|---|---|
| `__init__.py`, `gate.py`, `filters.py`, `settings.py` | Plugin wiring, the drop-everything DM gate, and settings |
| `whatsrust_source.py` | Reads WhatsRust's event stream and posts transcripts through the bridge |
| `transcriber.py`, `parakeet_engine.py`, `parakeet/` | Speech-to-text: the Parakeet worker (Node) with faster-whisper as fallback |
| `poster.py` | Transcript formatting, plus the quote-reply used by the legacy `baileys` source |
| `bridge/local_patches.mjs`, `bridge_patches.py` | A crash fix for the Hermes WhatsApp bridge, re-applied at every gateway start |
| `desktop_media.py` | Silences a false attachment warning in Hermes Desktop chats |
| `whatsrust/setup.sh` | Downloads the prebuilt WhatsRust, or clones it and its library at pinned commits, applies our patches and builds. Installs autostart |
| `whatsrust/patches/*.patch` | Local changes to WhatsRust (saving voice notes, safe reads, contact names) and to the whatsapp-rust library (app-state key fix) |
| `whatsrust/cargo-config.toml` | Points the WhatsRust build at the patched library. It is gitignored upstream, so it lives here |
| `whatsrust/autostart/` | Windows supervisor: a hidden logon task that restarts the daemon 15 s after any exit |
| `install.sh`, `get.sh` | One command that sets up everything above and configures Hermes. `get.sh` clones the repo first, for the one-line install |
| `.github/workflows/release.yml` | Builds WhatsRust from the pinned sources on Windows and Linux and attaches the binaries to each release |
| `check.sh`, `tests/` | Every check: load budget, bridge fix, bridge suite, desktop fix, gate policy, WhatsRust source |
| `llms.txt` | The setup guide for an LLM agent |

The repository holds no WhatsApp session, credentials, `.env`, logs, message database or speech model. A new machine links its own devices and downloads the model.

## Requirements

| Need | Notes |
|---|---|
| Windows 10/11 with Git Bash | Linux and macOS work for everything except the autostart task, which you replace with systemd or launchd |
| [Hermes Agent](https://hermes-agent.nousresearch.com/) 0.23+, installed from source | `install.ps1` / `install.sh`. The plugin uses `HERMES_HOME/hermes-agent` |
| Git, curl | |
| Rust via [rustup](https://rustup.rs), only to build from source | Not needed on Windows or Linux x86_64: the installer downloads a prebuilt WhatsRust from the latest release and checks its SHA-256. Elsewhere, or with `--build`, it compiles WhatsRust on a pinned nightly toolchain in 5–8 min |
| ~1 GB disk (~3 GB with a source build) | ~740 MB speech model, ~2 GB Rust build |
| A phone with WhatsApp | You link two extra devices: WhatsRust and Hermes Agent |

Hermes ships Node.js and ffmpeg in `HERMES_HOME/tools`. `HERMES_HOME` is `%LOCALAPPDATA%\hermes` on Windows and `~/.hermes` elsewhere.

## Install

One line, in Git Bash on Windows or any shell on Linux/macOS. Put your WhatsApp number, digits only, after `--owner`:

```bash
curl -fsSL https://raw.githubusercontent.com/Panzer-Sigma/wa-voice-transcript/main/get.sh | bash -s -- --owner 5511999999999
```

`get.sh` clones the repository to `~/wa-voice-transcript` (or updates it), then runs `install.sh` with the same arguments. To do it by hand:

```bash
gh repo clone Panzer-Sigma/wa-voice-transcript
cd wa-voice-transcript
bash install.sh --owner 5511999999999      # add --build to compile WhatsRust instead of downloading it
```

The installer runs seven steps:

1. Sets up WhatsRust in `~/whatsrust` and installs the **WhatsRust Daemon** logon task. On Windows and Linux x86_64 it downloads the prebuilt binary from the latest release. Otherwise it builds from the pinned sources, with the patched library in `~/whatsapp-rust`.
2. Copies the plugin to `HERMES_HOME/plugins/wa-voice-transcriber`.
3. Installs the Parakeet worker's npm dependencies.
4. Downloads the Parakeet model to `HERMES_HOME/models/parakeet/`. It skips the download if the file is already there.
5. Configures Hermes:
   - enables the plugin with `engine=parakeet`, `language=pt,en` and `source=whatsrust`
   - registers the `whatsrust` MCP server
   - writes the WhatsApp settings to `HERMES_HOME/.env`: `WHATSAPP_ENABLED`, `WHATSAPP_MODE=bot`, `WHATSAPP_FORWARD_OWNER_MESSAGES`, and the owner-only allowlist
6. Applies the WhatsApp bridge fix.
7. Runs every check.

Then link both devices once. On the phone, go to **WhatsApp > Linked devices > Link a device** for each:

```bash
~/whatsrust/target/release/whatsrust.exe qr --png ~/whatsrust/qr.png   # open qr.png and scan it (WhatsRust)
hermes whatsapp                                                         # scan the QR it prints (Hermes Agent)
hermes gateway restart                                                  # from a normal terminal, not a Hermes chat
```

Send yourself a voice note. A `🎙️ Transcrição:` reply appears under it, and `HERMES_HOME/logs/agent.log` shows:

```text
wa-voice-transcriber: chat=5511…@s.whatsapp.net msg=AC… chars=42 own=True sent=True via=whatsrust>baileys
```

To update, run `git pull`, then `bash install.sh`. The installer is idempotent and keeps the owner number already set.

## Configure

Settings live in `HERMES_HOME/config.yaml` under `plugins.entries.wa-voice-transcriber.settings`. Change one with `hermes config set`, then restart the gateway:

```bash
hermes config set plugins.entries.wa-voice-transcriber.settings.include_contacts false
```

| Setting | Default | Effect |
|---|---|---|
| `source` | `whatsrust` | Where voice notes come from. `baileys` is the old path, where the bridge both receives and sends. |
| `engine` | `whisper` (the installer sets `parakeet`) | The speech engine. `parakeet` falls back to whisper when it fails. |
| `language` | `pt,en` | Forced languages, with the first one preferred. An empty value means auto-detect. |
| `include_own` | `true` | Transcribe the voice notes you send. |
| `include_contacts` | `true` | Transcribe the voice notes your contacts send. |
| `max_age_seconds` | `600` | Skip voice notes older than this. `0` disables the limit. |
| `header` | `🎙️ *Transcrição:*` | The first line of each reply. |
| `vocabulary` | app and brand names | Comma-separated words the transcript spells exactly as written. |
| `whisper_model` | empty (inherits `stt.local.model`) | The faster-whisper model for the fallback, for example `small`. |
| `parakeet_model` | `HERMES_HOME/models/parakeet/parakeet-ultra-Q8_0.gguf` | The path to the Parakeet GGUF file. |
| `max_bytes` | `20971520` | Skip audio files larger than this. |

Environment overrides:
- `WAVT_WHATSRUST_URL` (default `http://127.0.0.1:7270`) and `WAVT_BAILEYS_URL` (default `http://127.0.0.1:3000`) change where the plugin looks for each service.
- `WHATSRUST_VOICE_DIR` (default `voice_notes/` under the daemon's directory) changes where the daemon saves clips. It deletes clips older than an hour.
- `WAVT_MODEL=Q4_K_M` before `install.sh` installs a smaller Parakeet model.

## Check that everything works

```bash
bash "$HERMES_HOME/plugins/wa-voice-transcriber/check.sh"
```

| Group | What it proves |
|---|---|
| 0 | The DM gate registers within Hermes' plugin load budget. If it doesn't, Hermes drops it and DMs reach the agent. |
| 1 | The bridge crash fix works against real Baileys and survives an update. |
| 2 | The WhatsApp bridge's own test suite passes. |
| 3 | Desktop chat attachments don't log false fallback warnings. |
| 4 | Gate policy runs through Hermes' real dispatch. Every DM is dropped, and failures fail closed. |
| 5 | The WhatsRust source, against a fake daemon: one reply per DM voice note, and no reply for groups, texts, stale clips, repeats or missing files. |

Live health:

```bash
curl -s http://127.0.0.1:7270/api/status                       # WhatsRust: "connected":true
grep -a "whatsrust event stream connected" "$HERMES_HOME/logs/agent.log" | tail -1
grep -a "via=whatsrust>baileys" "$HERMES_HOME/logs/agent.log" | tail -3
```

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| No transcript, and `agent.log` has no `whatsrust event stream connected` | The gateway didn't start the consumer | `hermes gateway restart`. Check `source=whatsrust` in the `registered` line |
| `whatsrust source already running in another process` | A second Hermes process loaded the plugin, which is expected. A loopback port lock lets only one consumer run | Nothing to do, as long as the gateway logged `event stream connected` |
| `whatsrust event stream dropped … retry` | The WhatsRust daemon is down | `curl 127.0.0.1:7270/api/status`. On Windows, `schtasks /Run /TN "WhatsRust Daemon"` |
| WhatsRust `"connected":false` | Not linked, or unlinked by the phone | `whatsrust qr --png qr.png` and scan it |
| `transcription failed … 503` | The Baileys bridge isn't connected, so it can't send | `hermes whatsapp`, re-link **Hermes Agent**, then `hermes gateway restart` |
| Transcripts show *"Waiting for this message"* | They were sent through WhatsRust (`via=whatsrust` without `>baileys`), which is old code | Update and `hermes gateway restart` |
| `clip older than max_age_seconds` | The voice note is older than 10 min, which is expected after an outage | Set `max_age_seconds` to `0` to transcribe old ones |
| `parakeet failed, using whisper` | Parakeet model or ffmpeg missing | Run `bash install.sh` again and check `HERMES_HOME/tools/ffmpeg-*` |
| Bridge log loops `Connection closed (reason: 405)` | WhatsApp retired the bridge's client version | `hermes update` (Hermes ships the fix: the bridge now asks web.whatsapp.com for the current version) |
| `cargo build` fails with "Access is denied" | A running `whatsrust.exe` locks the file | `setup.sh` renames the running exe first. If it still fails, end the task and kill `whatsrust.exe` |

## What else the plugin fixes

**The WhatsApp bridge crash.** A media download cut short by the server killed the bridge with `TypeError: terminated` (`UND_ERR_RES_CONTENT_LENGTH_MISMATCH`). The cause is in Baileys: `downloadEncryptedContent` returns `fetched.pipe(output)`, and `.pipe()` does not forward source errors. `bridge/local_patches.mjs` adds the missing line. It runs at every gateway start and installs a `postinstall` hook, so a bridge reinstall keeps the fix.

**False attachment warnings in Hermes Desktop.** Hermes logged `send_image_file fallback` for every file attached in a desktop chat. `desktop_media.py` marks those attachments as delivered, and does nothing once a Hermes release fixes it upstream.

## Maintenance

WhatsApp changes its protocol, client versions and media handling without notice, and every unofficial client breaks when it does. Keeping this plugin working is ongoing work. These are the breakages it has already hit and how each was handled:

| Breakage | What happened | How it was handled |
|---|---|---|
| Bridge goes "deaf" | The Baileys bridge stayed connected, but WhatsApp stopped delivering live messages to it. This happened twice | Receiving moved to a second linked device, WhatsRust (Rust), which kept receiving everything |
| Sends from WhatsRust don't decrypt | The phone showed WhatsRust's replies as *"Waiting for this message"* | Sending stays on the Baileys bridge. Each job runs on the device that does it reliably |
| Bridge crash on truncated media | A media download cut short by the server killed the bridge with `TypeError: terminated` | Fixed in Baileys' `downloadEncryptedContent`, re-applied at every gateway start, with a CI test that fails on stock Baileys |
| Missing app-state keys | whatsapp-rust aborted app-state sync on a missing key before it could ask the phone for it, so the sync failed the same way on every reconnect | Patched in `whatsrust/patches/whatsapp-rust.patch` to request missing keys from the phone before decoding, throttled per key |
| Stalled message delivery | Unacknowledged status-broadcast stanzas blocked WhatsApp's in-order offline queue, so later messages stopped arriving | The same patch acknowledges them |
| Client version retired | WhatsApp rejected the bridge with `Connection closed (reason: 405)` | Hermes now asks web.whatsapp.com for the current version. Documented in Troubleshooting |
| Backlog floods after outages | A reconnect delivered a pile of old voice notes at once | Voice notes older than 10 minutes are skipped (`max_age_seconds`) |

WhatsRust and whatsapp-rust are pinned to exact commits in `whatsrust/setup.sh`, and the local patches are applied on top. When upstream moves, the pins and patches are updated together and the full check suite runs before a release.

## License

Copyright 2026 Panzer-Sigma

This project is written and maintained by [@Panzer-Sigma](https://github.com/Panzer-Sigma). It was developed in a private repository from November 2026 and published here as its first public release under the Apache License 2.0. It is not a fork. [WhatsRust](https://github.com/199-biotechnologies/whatsrust) and [whatsapp-rust](https://github.com/199-biotechnologies/whatsapp-rust) are third-party projects that `setup.sh` clones at pinned commits and patches; their code is not in this repository.

Licensed under the Apache License, Version 2.0. See [LICENSE](LICENSE).

Changes are listed in [CHANGELOG.md](CHANGELOG.md). To contribute, see [CONTRIBUTING.md](CONTRIBUTING.md). To report a security problem, see [SECURITY.md](SECURITY.md).
