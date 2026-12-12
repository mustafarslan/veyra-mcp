import time

import pytest

from veyra_mcp.client import VeyraClient
from veyra_mcp.sampler import RecordingActive, measure

# A 30 fps game at 2X on the 60 Hz signal of a capture card.
STEADY = {"running": True, "applying": False, "sourceKind": "capture", "sourceFps": 60, "contentFps": 30, "effectiveMultiplier": 2,
          "low1": 59.0, "scanoutLow1Fps": 58.0, "gpu": 60.0, "stepDown": False, "xessPresented": 0}
RATES = {"realPresented": 30, "generatedPresented": 30, "expired": 0, "skipped": 0, "reduced": 0,
         "sourceAccepted": 60, "mailboxOverwritten": 0}


def play(veyra, rates=None, change=None, **fields):
    """Serve metrics whose counters grow with time; `change(n, reply)` edits the nth reply."""
    start = time.monotonic()
    calls = []

    def reply():
        seconds = time.monotonic() - start
        calls.append(1)
        content = {**STEADY, **fields, **{k: 1000 + int(v * seconds) for k, v in {**RATES, **(rates or {})}.items()}}
        if change:
            change(len(calls), content)
        return content

    veyra.gets["/control/metrics"] = reply
    return VeyraClient(veyra.data_dir)


def run(client):
    return measure(client, seconds=2, interval=0.3)


def test_steady_playback(veyra):
    result = run(play(veyra))
    assert result["valid"] and result["stable"]
    assert result["fps"] == pytest.approx(60, abs=4)
    assert result["target_fps"] == 60
    assert (result["low1_fps"], result["low1_source"]) == (58.0, "display")
    assert result["gpu_percent"] == 60.0


def test_expired_generated_frames_are_not_stable(veyra):
    result = run(play(veyra, rates={"generatedPresented": 24, "expired": 6}))
    assert result["valid"] and not result["stable"]
    assert result["expired_percent"] == pytest.approx(20, abs=4)


def test_counter_reset_does_not_give_a_negative_or_huge_rate(veyra):
    def reset(n, reply):
        if n >= 4:
            for key in RATES:
                reply[key] -= 1000
    result = run(play(veyra, change=reset))
    assert 0 < result["fps"] < 130


def test_low1_falls_back_to_the_submit_rate_and_says_so(veyra):
    result = run(play(veyra, scanoutLow1Fps=None))
    assert (result["low1_fps"], result["low1_source"]) == (59.0, "submitted")


def test_the_source_rate_is_the_target_when_no_content_rate_is_detected(veyra):
    """As with a 30 fps capture and duplicate frame removal off."""
    result = run(play(veyra, contentFps=0, sourceFps=30.00003))
    assert result["target_fps"] == 60 and result["stable"] is True


def test_unknown_values_stay_unknown(veyra):
    result = run(play(veyra, scanoutLow1Fps=None, low1=None, gpu=None, contentFps=0, sourceFps=None))
    assert result["low1_fps"] is result["gpu_percent"] is result["target_fps"] is result["stable"] is None


@pytest.mark.parametrize("fields, reason", [
    ({"running": False}, "not playing"),
    ({"applying": True}, "still being applied"),
])
def test_unusable_state_is_invalid_not_bad(veyra, fields, reason):
    result = run(play(veyra, **fields))
    assert result["valid"] is False and result["stable"] is None
    assert reason in " ".join(result["invalid_reasons"])


def test_lost_signal_is_invalid_not_bad(veyra):
    result = run(play(veyra, rates={"sourceAccepted": 0, "realPresented": 0, "generatedPresented": 0}))
    assert result["valid"] is False
    assert "no new source frames" in " ".join(result["invalid_reasons"])


def test_source_change_is_invalid(veyra):
    def switch(n, reply):
        if n >= 4:
            reply["sourceKind"] = "file"
    result = run(play(veyra, change=switch))
    assert "source changed" in " ".join(result["invalid_reasons"])


def test_refuses_to_measure_while_recording(veyra):
    client = play(veyra)
    veyra.gets["/control/state"] = {"recording": True}
    with pytest.raises(RecordingActive):
        run(client)
