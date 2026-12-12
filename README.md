# veyra-mcp

An MCP server and Claude skill that measure and tune the picture settings of
[Veyra](https://github.com/Likely7/Veyra-NRVideo), through Veyra's local control API.

**Status: in development. It does not work with an official Veyra release yet.** It needs a Veyra
build with new control routes: [PR #651](https://github.com/Likely7/Veyra-NRVideo/pull/651) and
further routes developed on
[this branch](https://github.com/mustafarslan/Veyra-NRVideo/tree/feat/control-tuning).

This is an independent project, not affiliated with Veyra. It contains no Veyra code.

## Setup

You need Windows, [uv](https://docs.astral.sh/uv/), Claude Code and a Veyra build with the routes above.

1. Clone this repository and run `uv sync` in its folder.
2. In Veyra, turn on **Settings > Recording & Camera > Allow local tools to control Veyra**. Veyra then
   writes `control.json` to its data folder.
3. Set `VEYRA_DATA_DIR` to the folder that holds `control.json`. In PowerShell:

   ```powershell
   [Environment]::SetEnvironmentVariable("VEYRA_DATA_DIR", "C:\path\to\Veyra\data", "User")
   ```

   Open a new terminal afterwards, so that the variable is seen.
4. Install the skill. Claude Code does not load it from `skills/` by itself, so copy it to your
   personal skills folder:

   ```powershell
   New-Item -ItemType Directory -Force "$HOME\.claude\skills" | Out-Null
   Copy-Item -Recurse -Force skills\veyra-tune "$HOME\.claude\skills\"
   ```

5. Start `claude` in the repository folder and approve the `veyra` server from `.mcp.json`. `/mcp`
   shows whether it is connected.

`control.json` holds an access token: do not share or commit it.

## Use

Play a scene you can repeat, then ask Claude to tune Veyra, or type `/veyra-tune`. Claude:

1. Backs up the current settings as a preset.
2. Measures frame rate, 1% low, late frames and GPU load.
3. Records a 5-10 second clip and looks at frames from it.
4. Changes one setting, then measures and compares again.
5. Keeps the changes only if you approve; otherwise it restores the backup.

If a session is interrupted, ask Claude to finish it: the backup is still there.

Session files and extracted frames are stored in `%LOCALAPPDATA%\veyra-mcp`. Clips are saved where
Veyra saves its recordings.

Design: [docs/superpowers/specs](docs/superpowers/specs). Plan: [docs/superpowers/plans](docs/superpowers/plans).
