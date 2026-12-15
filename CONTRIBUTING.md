# Contributing

Issues and pull requests are welcome.

## Reporting a bug

Open an issue with the bug template. Include your OS, Hermes version, the `source` and `engine` settings, and the relevant lines from `HERMES_HOME/logs/agent.log`.

Never paste your `.env`, WhatsApp session files, `whatsapp.db`, or real phone numbers. Replace numbers with `5511999999999`.

## Sending a pull request

1. Fork the repository and create a branch from `main`.
2. Make the change. Keep it focused on one thing.
3. Run every check: `bash check.sh`. CI runs the bridge-fix and Python tests on every push.
4. Add a line to `CHANGELOG.md` under an `Unreleased` heading.
5. Open the pull request and describe what changed and how you tested it.

By contributing, you agree that your contributions are licensed under the Apache License 2.0.
