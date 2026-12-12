import asyncio
import json

import pytest

from test_clips import Recorder
from test_session import SETTINGS, Store
from test_sampler import STEADY, RATES
from veyra_mcp.server import build_server


@pytest.fixture
def call(veyra, tmp_path):
    server = build_server(veyra.data_dir, tmp_path / "work", settle=0)

    def run(tool, **arguments):
        result = asyncio.run(server.call_tool(tool, arguments))
        return json.loads(result.content[0].text)
    run.server = server
    return run


def test_tools_offered(call):
    names = {tool.name for tool in asyncio.run(call.server.list_tools())}
    assert names == {"veyra_status", "begin_session", "measure", "record_clip", "extract_frames",
                     "change_setting", "end_session", "list_options", "reconnect_capture"}


def test_status_reports_settings_and_an_unfinished_session(call, veyra):
    Store(veyra)
    assert call("veyra_status")["unfinished_session"] is None
    backup = call("begin_session")["backup_preset"]
    status = call("veyra_status")
    assert status["unfinished_session"]["backup"] == backup
    assert status["settings"]["fg"]["backend"] == "vfg"


def test_status_explains_that_control_is_off(call, veyra):
    veyra.close()
    with pytest.raises(Exception, match="local control is off"):
        call("veyra_status")


def test_change_and_revert(call, veyra):
    store = Store(veyra)
    call("begin_session")
    assert call("change_setting", name="fg.multiplier", value=3)["fg"]["multiplier"] == 3
    call("end_session", keep=False)
    assert store.live == SETTINGS


def test_boolean_values_stay_boolean(call, veyra):
    Store(veyra)
    veyra.posts["/control/fg"] = (202, {"ok": True})
    call("begin_session")
    call("change_setting", name="fg.enabled", value=False)
    assert ("POST", "/control/fg", {"enabled": False}) in [(m, p, b) for m, p, b in veyra.requests]
    assert [b for _, p, b in veyra.requests if p == "/control/fg"][0]["enabled"] is False


def test_measurement_warns_when_veyra_may_adjust_itself(call, veyra):
    store = Store(veyra)
    store.live["vfgAutoRegulate"] = True
    veyra.gets["/control/metrics"] = {**STEADY, **RATES}
    result = call("measure", seconds=1)
    assert any("automatic" in warning for warning in result["warnings"])


def test_clip_warns_about_the_frame_limit_and_overlays(call, veyra):
    store = Store(veyra)
    store.live["recording"] = {"fpsLimit": 30, "overlays": True}
    Recorder(veyra)
    import veyra_mcp.server as server
    original, server.record_clip = server.record_clip, lambda client, seconds: "C:/clips/new.mp4"
    try:
        result = call("record_clip", seconds=5)
    finally:
        server.record_clip = original
    assert result["path"] == "C:/clips/new.mp4"
    assert any("30" in w for w in result["warnings"]) and any("overlay" in w for w in result["warnings"])
