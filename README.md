# veyra-mcp

An MCP server and Claude skill that measure and tune the picture settings of
[Veyra](https://github.com/Likely7/Veyra-NRVideo), through Veyra's local control API.

**Status: in development, not usable yet.** It depends on control routes that are not in a
Veyra release: [PR #651](https://github.com/Likely7/Veyra-NRVideo/pull/651) and further
routes developed on [this branch](https://github.com/mustafarslan/Veyra-NRVideo/tree/feat/control-tuning).

This is an independent project, not affiliated with Veyra. It contains no Veyra code.

## Planned workflow

1. Back up the current settings as a preset.
2. Measure frame rate, 1% low, dropped frames and GPU load.
3. Record a 5-10 second clip and extract frames to look at.
4. Change one setting, then measure and compare again.
5. Keep the changes only if the user approves; otherwise restore the backup.

Design: [docs/superpowers/specs](docs/superpowers/specs). Plan: [docs/superpowers/plans](docs/superpowers/plans).
