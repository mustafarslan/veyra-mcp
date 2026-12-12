import av
import numpy as np
import pytest
from PIL import Image

from veyra_mcp.client import VeyraClient, VeyraError
from veyra_mcp.clips import ClipError, extract_frames, record_clip


class Recorder:
    """Plays Veyra's recorder: the path appears only after the file is closed."""

    def __init__(self, veyra, path="C:/clips/new.mp4", failed=False, polls_to_finish=2):
        self.path, self.failed, self.polls = path, failed, polls_to_finish
        self.state = {"recording": False, "recordingFailed": False, "recordingFinishing": False,
                      "recordingPath": "C:/clips/old.mp4"}
        veyra.gets["/control/state"] = self.reply
        veyra.posts["/control/record/start"] = (202, {"ok": True, "result": "accepted"})
        veyra.posts["/control/record/stop"] = (202, {"ok": True, "result": "accepted"})
        self.veyra = veyra

    def reply(self):
        sent = [path for method, path, _ in self.veyra.requests if method == "POST"]
        if "/control/record/stop" in sent:
            self.polls -= 1
            done = self.polls <= 0
            self.state = {"recording": False, "recordingFailed": self.failed and done, "recordingFinishing": not done,
                          "recordingPath": self.path if done else None}
        return self.state


def posts(veyra):
    return [path for method, path, _ in veyra.requests if method == "POST"]


def test_clip_path_is_returned_once_the_file_is_closed(veyra):
    Recorder(veyra)
    assert record_clip(VeyraClient(veyra.data_dir), seconds=5, sleep=lambda s: None) == "C:/clips/new.mp4"
    assert posts(veyra) == ["/control/record/start", "/control/record/stop"]


def test_failed_recording_is_an_error_and_not_the_previous_clip(veyra):
    Recorder(veyra, path="C:/clips/old.mp4", failed=True)
    with pytest.raises(ClipError, match="failed"):
        record_clip(VeyraClient(veyra.data_dir), seconds=5, sleep=lambda s: None)


def test_previous_clip_is_never_returned_as_the_new_one(veyra):
    Recorder(veyra, path="C:/clips/old.mp4")
    with pytest.raises(ClipError, match="no new file"):
        record_clip(VeyraClient(veyra.data_dir), seconds=5, sleep=lambda s: None, finish_timeout=1)


def test_recording_started_by_the_user_is_left_alone(veyra):
    Recorder(veyra).state["recording"] = True
    with pytest.raises(ClipError, match="already recording"):
        record_clip(VeyraClient(veyra.data_dir), seconds=5, sleep=lambda s: None)
    assert posts(veyra) == []


def test_recording_is_stopped_when_waiting_is_interrupted(veyra):
    Recorder(veyra)

    def interrupted(seconds):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        record_clip(VeyraClient(veyra.data_dir), seconds=5, sleep=interrupted)
    assert posts(veyra)[-1] == "/control/record/stop"


@pytest.mark.parametrize("seconds", [4, 11])
def test_length_is_limited_to_5_to_10_seconds(veyra, seconds):
    with pytest.raises(ValueError):
        record_clip(VeyraClient(veyra.data_dir), seconds=seconds)
    assert veyra.requests == []


def write_clip(path, frames=90, size=(1280, 720), trc=None):
    """Grey picture with a white square that moves 8 px per frame near the bottom right."""
    with av.open(str(path), "w") as out:
        stream = out.add_stream("libx264", rate=30)
        context = stream.codec_context
        context.width, context.height, context.pix_fmt = *size, "yuv420p"
        if trc:
            context.color_trc = trc
        for n in range(frames):
            picture = np.full((size[1], size[0], 3), 60, np.uint8)
            x = 900 + (n * 8) % 200
            picture[560:620, x:x + 60] = 255
            for packet in stream.encode(av.VideoFrame.from_ndarray(picture, format="rgb24")):
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)


def test_frames_are_consecutive_and_show_the_moving_area(tmp_path):
    write_clip(tmp_path / "clip.mp4")
    result = extract_frames(tmp_path / "clip.mp4", tmp_path / "out", moments=2)
    assert len(result["moments"]) == 2
    for moment in result["moments"]:
        first, second, third = moment["times"]
        assert second - first == pytest.approx(1 / 30, abs=0.002) and third - second == pytest.approx(1 / 30, abs=0.002)
        strip = np.asarray(Image.open(moment["detail"]).convert("L"))
        tile = strip.shape[1] // 3
        assert all((strip[:, i * tile:(i + 1) * tile] > 200).sum() > 1000 for i in range(3))
        assert Image.open(moment["overview"]).size == (1280, 720)
    assert result["hdr"] is False


def test_the_same_area_can_be_requested_for_a_comparison(tmp_path):
    write_clip(tmp_path / "clip.mp4")
    result = extract_frames(tmp_path / "clip.mp4", tmp_path / "out", moments=1, area=(0, 0))
    assert result["moments"][0]["area"] == (0, 0)
    assert (np.asarray(Image.open(result["moments"][0]["detail"]).convert("L")) < 100).all()


def test_hdr_clip_is_marked(tmp_path):
    write_clip(tmp_path / "clip.mp4", trc=16)
    assert extract_frames(tmp_path / "clip.mp4", tmp_path / "out", moments=1)["hdr"] is True


def test_unreadable_clip_is_a_clear_error(tmp_path):
    (tmp_path / "clip.mp4").write_bytes(b"not a video")
    with pytest.raises(ClipError, match="could not be read"):
        extract_frames(tmp_path / "clip.mp4", tmp_path / "out")
