"""MCP tools for measuring and tuning Veyra."""
import functools
import os
import sys
import threading
import time
from pathlib import Path

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from .client import ControlOff, UnsupportedVeyra, VeyraClient, VeyraError
from .clips import ClipError, extract_frames, record_clip
from .sampler import RecordingActive, measure
from .session import (SETTLE_SECONDS, NoSession, RevertFailed, Session, SessionOpen, SettingsChangedByHand)

EXPECTED = (ControlOff, UnsupportedVeyra, VeyraError, ClipError, RecordingActive, NoSession, RevertFailed,
            SessionOpen, SettingsChangedByHand, ValueError)


def build_server(data_dir, work_dir, settle=SETTLE_SECONDS):
    server = MCPServer("veyra")
    client = VeyraClient(data_dir)
    session = Session(client, work_dir, settle)
    one_at_a_time = threading.Lock()

    def tool(name=None):
        def register(function):
            return server.tool(name=name)(guarded(function))
        return register

    def guarded(function):
        @functools.wraps(function)
        def run(*args, **kwargs):
            with one_at_a_time:
                try:
                    return function(*args, **kwargs)
                except EXPECTED as error:
                    raise ToolError(str(error)) from None
        return run

    @tool()
    def veyra_status() -> dict:
        """Veyra's state and settings, the choices this PC offers, and any session left unfinished."""
        return {"state": client.get("state"), "settings": client.get("settings"),
                "unfinished_session": session.unfinished()}

    @tool()
    def list_options(group: str = "") -> dict:
        """The other settings change_setting can change, with their values, limits and choices.

        Groups: sharpness, sr, nr, fg, color, hdr, audio, display, capture. Empty lists every group.
        `status` is what Veyra's interface says about them, such as the resolution Smart SR detected.
        """
        reply = client.get("options")
        groups = {item["group"] for item in reply["items"]}
        if group and group not in groups:
            raise ValueError(f"Unknown group '{group}'. Use one of: {', '.join(sorted(groups))}.")
        return {"options": [i for i in reply["items"] if group in ("", i["group"])], "status": reply["status"]}

    @tool()
    def reconnect_capture() -> dict:
        """Connect the capture card again so that options marked `reconnect` take effect.

        Picture and sound stop for a few seconds: tell the user first.
        """
        client.post("capture/reconnect")
        return {"result": "The capture card is connecting again."}

    @tool()
    def begin_session() -> dict:
        """Back up all current settings as a preset. Needed before change_setting."""
        return {"backup_preset": session.begin()}

    @tool("measure")
    def measure_performance(seconds: int = 10) -> dict:
        """Measure frame rate, 1% low, late frames and GPU load while the game is being played.

        Not possible during a recording. If `valid` is false the numbers say nothing about the settings.
        """
        if not 1 <= seconds <= 60:
            raise ValueError("Measure for 1 to 60 seconds.")
        warnings = []
        if client.get("settings")["vfgAutoRegulate"]:
            warnings.append("Veyra's automatic VFG adjustment is on, so it may change the quality by itself.")
        return {**measure(client, seconds), "warnings": warnings}

    @tool("record_clip")
    def record(seconds: int = 8) -> dict:
        """Record the enhanced picture for 5 to 10 seconds and return the path of the clip."""
        recording, warnings = client.get("settings")["recording"], []
        if recording["fpsLimit"]:
            warnings.append(f"Recordings are limited to {recording['fpsLimit']} fps, so generated frames may be missing.")
        if recording["overlays"]:
            warnings.append("Veyra's overlays (subtitles, HUD) are included if they are shown.")
        return {"path": record_clip(client, seconds), "warnings": warnings}

    @tool("extract_frames")
    def frames(clip: str, moments: int = 3, area_x: int | None = None, area_y: int | None = None) -> dict:
        """Save pictures of a clip: per moment an overview, and three consecutive crops side by side.

        The crops are where the picture moves most, unless area_x and area_y give the top left corner.
        Stutter cannot be seen in these pictures. Colours of an HDR clip are only approximate.
        """
        if not 1 <= moments <= 6:
            raise ValueError("Ask for 1 to 6 moments.")
        area = (area_x, area_y) if area_x is not None and area_y is not None else None
        out = Path(work_dir) / "frames" / f"{Path(clip).stem}-{time.time_ns() // 1_000_000}"
        result = extract_frames(clip, out, moments, area)
        if result["hdr"]:
            result["warning"] = "HDR clip converted for viewing: colour and brightness are not comparable."
        return result

    @tool()
    def change_setting(name: str, value: bool | int | float | str, layer: int | None = None) -> dict:
        """Change one setting, wait until it is applied, and return the settings now in effect.

        Names: fg.enabled, fg.multiplier, fg.backend, fg.quality, content_rate, sr.enabled, sr.quality,
        nr.enabled, and with `layer`: nr.intensity, nr.tone, nr.structure (0 to 1), nr.skin (-1, or 0 to 2).
        Use only values that veyra_status lists as available. Every name from list_options works too.
        """
        return session.change(name, value, layer)

    @tool()
    def end_session(keep: bool, discard_manual_changes: bool = False) -> dict:
        """Finish the session. keep=true only if the user agreed; keep=false restores the original settings.

        discard_manual_changes=true only if the user agreed to lose changes they made in Veyra themselves.
        """
        return {"result": session.end(keep, discard_manual_changes)}

    return server


def main():
    data_dir = os.environ.get("VEYRA_DATA_DIR")
    if not data_dir:
        sys.exit("Set VEYRA_DATA_DIR to Veyra's data folder (the one that holds control.json).")
    work_dir = Path(os.environ["LOCALAPPDATA"]) / "veyra-mcp"
    build_server(data_dir, work_dir).run("stdio")
