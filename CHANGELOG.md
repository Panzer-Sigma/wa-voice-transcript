# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [Semantic Versioning](https://semver.org/).

## [1.1.0] - 2026-12-15

First public release, under the Apache License 2.0.

### Added
- Transcription of every WhatsApp DM voice note, yours and your contacts', posted as a quoted reply under the voice note in the same chat. The Hermes agent never runs for WhatsApp DMs.
- Parakeet speech-to-text engine (transcribe.cpp GGUF model in a Node worker), with faster-whisper as automatic fallback. No audio leaves the machine. The model is stored in `HERMES_HOME/models/parakeet/`.
- `whatsrust` voice-note source: receives voice notes from the WhatsRust daemon's event stream (`GET /api/events`) and sends transcripts through the Hermes Baileys bridge.
- Legacy `baileys` source, where the bridge both receives and sends.
- `pre_gateway_dispatch` gate that drops every WhatsApp DM before the Hermes agent runs, so the AI never replies to contacts. Hermes WhatsApp access is also locked to the owner's number.
- Backlog guard: voice notes older than 10 minutes are skipped after a reconnect.
- Settings for source, engine, forced languages, custom vocabulary and including contacts' voice notes.
- Crash fix for the Hermes WhatsApp bridge on truncated media downloads, re-applied at every gateway start, with a regression test that fails on stock Baileys.
- Fix for false attachment warnings in Hermes Desktop chats.
- `whatsrust/setup.sh`: WhatsRust and its library at pinned commits with local patches (saving voice notes, safe reads, contact names, app-state key requests, acknowledging status stanzas).
- Prebuilt WhatsRust binaries for Windows and Linux x86_64 on every release, built by CI from the pinned sources, with `SHA256SUMS` and the upstream licenses. `setup.sh` downloads and verifies them, so Rust is only needed for `--build`.
- Windows autostart supervisor for the WhatsRust daemon.
- One-line installer (`get.sh`), an idempotent `install.sh`, and a full check suite (`check.sh`, `tests/`).
- `llms.txt`: the setup guide written as a checklist for LLM coding agents.
- GitHub Actions CI for the bridge fix and the Python tests.
- README: demo, comparison with Hermes core's built-in transcription (checked against Hermes v0.23.3), and the maintenance history.

[1.1.0]: https://github.com/Panzer-Sigma/wa-voice-transcript/releases/tag/v1.1.0
