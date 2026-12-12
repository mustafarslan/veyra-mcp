"""Records short clips with Veyra and turns them into pictures an assistant can look at."""
import time
from pathlib import Path

import av
import numpy as np
from PIL import Image

PQ, HLG = 16, 18          # ITU-T H.273 transfer characteristics
TILE = 512                # side of a detail crop, in clip pixels
OVERVIEW_WIDTH = 1568


class ClipError(Exception):
    """The clip was not recorded or cannot be used."""


def record_clip(client, seconds=8, sleep=time.sleep, finish_timeout=20):
    if not 5 <= seconds <= 10:
        raise ValueError("A clip is 5 to 10 seconds long.")
    before = client.get("state")
    if before["recording"] or before.get("recordingFinishing"):
        raise ClipError("Veyra is already recording. That recording was left alone; stop it first.")
    client.post("record/start")
    try:
        sleep(seconds)
    finally:
        client.post("record/stop")

    deadline = time.monotonic() + finish_timeout
    while True:
        state = client.get("state")
        if state["recordingFailed"]:
            raise ClipError("Veyra reports that the recording failed.")
        path = state["recordingPath"]
        if path and path != before["recordingPath"] and not state["recording"]:
            return path
        if time.monotonic() > deadline:
            raise ClipError("Veyra produced no new file for this recording.")


def extract_frames(clip, out_dir, moments=3, area=None):
    """For each moment: an overview, and three consecutive crops at clip resolution side by side.

    `area` is the top left corner of the crop. By default it is where the picture moves most.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    result = []
    try:
        with av.open(str(clip)) as container:
            stream = container.streams.video[0]
            hdr = stream.codec_context.color_trc in (PQ, HLG)
            length = float(container.duration / av.time_base)
            for n in range(moments):
                frames = _three_frames(container, stream, length * (n + 1) / (moments + 1))
                pictures = [_rgb(frame, stream.codec_context.color_trc) for frame in frames]
                corner = _clamp(area, pictures[0].shape) if area else _most_motion(pictures)
                detail, overview = out_dir / f"moment-{n + 1}-detail.png", out_dir / f"moment-{n + 1}-overview.png"
                x, y = corner
                Image.fromarray(np.hstack([p[y:y + TILE, x:x + TILE] for p in pictures])).save(detail)
                whole = Image.fromarray(pictures[0])
                whole.thumbnail((OVERVIEW_WIDTH, OVERVIEW_WIDTH))
                whole.save(overview)
                result.append({"times": [round(f.time, 4) for f in frames], "area": corner,
                               "overview": str(overview), "detail": str(detail)})
    except (av.FFmpegError, IndexError, TypeError) as error:
        raise ClipError(f"The clip could not be read: {error}") from None
    return {"hdr": hdr, "moments": result}


def _three_frames(container, stream, seconds):
    container.seek(int(seconds / stream.time_base), stream=stream)
    frames = []
    for frame in container.decode(stream):
        if frame.time >= seconds:
            frames.append(frame)
            if len(frames) == 3:
                return frames
    raise ClipError("The clip is too short.")


def _rgb(frame, transfer):
    if transfer not in (PQ, HLG):
        return frame.to_ndarray(format="rgb24")
    signal = frame.to_ndarray(format="rgb48le").astype(np.float32) / 65535
    if transfer == HLG:
        return (signal * 255).astype(np.uint8)      # HLG is viewable as it is
    # PQ to light (SMPTE ST 2084), relative to 203 nit reference white; then a soft shoulder.
    power = signal ** (1 / 78.84375)
    light = (np.maximum(power - 0.8359375, 0) / (18.8515625 - 18.6875 * power)) ** (1 / 0.1593017578125) * 10000 / 203
    to_709 = np.array([[1.6605, -0.5876, -0.0728], [-0.1246, 1.1329, -0.0083], [-0.0182, -0.1006, 1.1187]], np.float32)
    light = np.maximum(light @ to_709.T, 0)
    light = light * (1 + light / 24) / (1 + light)
    return (np.clip(light, 0, 1) ** (1 / 2.2) * 255).astype(np.uint8)


def _most_motion(pictures):
    height, width = pictures[0].shape[:2]
    step = TILE // 4
    moved = np.abs(pictures[2][::4, ::4].astype(np.int16) - pictures[0][::4, ::4]).sum(axis=2)
    corners = [(x, y) for y in range(0, max(height - TILE, 0) + 1, step) for x in range(0, max(width - TILE, 0) + 1, step)]
    return max(corners, key=lambda c: moved[c[1] // 4:(c[1] + TILE) // 4, c[0] // 4:(c[0] + TILE) // 4].sum())


def _clamp(corner, shape):
    return (min(max(corner[0], 0), max(shape[1] - TILE, 0)), min(max(corner[1], 0), max(shape[0] - TILE, 0)))
