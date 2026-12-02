# Repository Guidelines for Coding Agents

## Git and Commit Messages
- Commit messages must only describe the actual technical changes. Never mention AI assistants, reviewers, agents, or review rounds (for example, do not write "Fix Codex review" or "Address review findings").
- Use concise one-line commit subjects with a DCO sign-off (`git commit -s`).
- Keep commits local unless explicitly asked to push or trigger a release workflow.

## Documentation Style
- Do not use Unicode em-dashes or en-dashes in Markdown docs (`README.md`, `docs/`, `kernel7/deb-kernel/README.md`, `AGENTS.md`) or release-note generators (`kernel7/debian/format-release-notes.py`). Use plain ASCII punctuation (`-`, `:`, `,`, parentheses).

## Privacy and Proprietary Data
- Never commit, stage, or print unit-specific identifiers (MAC addresses, IMEIs, serial numbers, SIM data, Wi-Fi SSIDs/passphrases, private LAN IPs, SSH private keys, or host home paths).
- Never commit proprietary vendor firmware, NVRAM files, or Android dumps. Never touch `dump/`.

## Hardware and Flashing Safety
- Never modify `solis-flash` or factory MediaTek partitions.
- On live hardware, never probe the charger or battery directly with `i2cget`/`i2cset`; always read through the kernel driver sysfs interfaces.
- Keep `solis-status` as the single safety authority for `state_red` fault alerts.

## Testing and Concurrency
- Run `make check` (`./tools/ci/run.sh fast`) before committing.
- Never edit a script while a background test or build is actively executing it.
- Use isolated temporary work directories (`TMPDIR` or `tools/ci/run.sh --work`) rather than writing into shared output paths concurrently.
