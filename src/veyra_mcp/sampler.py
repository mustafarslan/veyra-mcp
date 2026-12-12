"""Measures how well Veyra keeps up, with the same arithmetic as its Auto Configure dialog."""
import time

COUNTERS = ("realPresented", "generatedPresented", "expired", "skipped", "reduced",
            "sourceAccepted", "mailboxOverwritten", "xessPresented")


class RecordingActive(Exception):
    """Recording uses the GPU, so a measurement now would be wrong."""


def measure(client, seconds=10, interval=0.5):
    if client.get("state").get("recording"):
        raise RecordingActive("Stop the recording first: recording adds GPU load and would distort the result.")

    samples = []
    totals = dict.fromkeys(COUNTERS, 0)
    stalled = longest_stall = 0.0
    start = previous_time = None
    while True:
        sample = client.get("metrics")
        now = time.monotonic()
        if samples:
            before = samples[-1]
            # A settings change or a seek sets the counters back to zero.
            delta = {k: sample[k] - before[k] if sample[k] >= before[k] else sample[k] for k in COUNTERS}
            for key in COUNTERS:
                totals[key] += delta[key]
            stalled = 0.0 if delta["sourceAccepted"] else stalled + now - previous_time
            longest_stall = max(longest_stall, stalled)
        else:
            start = now
        samples.append(sample)
        previous_time = now
        if now - start >= seconds:
            break
        time.sleep(interval)
    return _summary(samples, totals, now - start, longest_stall)


def _percent(part, whole):
    return round(100 * part / whole, 2) if whole else 0.0


def _summary(samples, totals, elapsed, longest_stall):
    last = samples[-1]
    reasons = []
    if not all(s["running"] for s in samples):
        reasons.append("Veyra was not playing for the whole measurement")
    if any(s["applying"] for s in samples):
        reasons.append("a settings change was still being applied")
    if len({s["sourceKind"] for s in samples}) > 1:
        reasons.append("the source changed")
    if longest_stall >= 1:
        reasons.append(f"no new source frames for {longest_stall:.1f} s (signal lost or source stopped)")

    # XeSS presents its own frames, so Veyra's submit-side 1% low does not describe them.
    xess = totals["xessPresented"] > 0
    fps = max(totals["realPresented"] + totals["generatedPresented"], totals["xessPresented"]) / elapsed
    if last["scanoutLow1Fps"] is not None:
        low1, low1_source = last["scanoutLow1Fps"], "display"
    elif last["low1"] is not None and not xess:
        low1, low1_source = last["low1"], "submitted"
    else:
        low1 = low1_source = None
    # With duplicate frame removal off Veyra detects no content rate and works at the source rate.
    rate = last["contentFps"] or last["sourceFps"]
    target = round(rate * last["effectiveMultiplier"], 2) if rate else None
    expired = _percent(totals["expired"], totals["generatedPresented"] + totals["expired"])
    step_down = _percent(sum(bool(s["stepDown"]) for s in samples), len(samples))
    gpu = [s["gpu"] for s in samples if s["gpu"] is not None]

    stable = None
    if not reasons and target:
        stable = expired < 2 and step_down < 10 and fps >= 0.9 * target
    return {
        "valid": not reasons,
        "invalid_reasons": reasons,
        "stable": stable,
        "seconds": round(elapsed, 1),
        "fps": round(fps, 1),
        "target_fps": target,
        "low1_fps": low1,
        "low1_source": low1_source,
        "gpu_percent": round(sum(gpu) / len(gpu), 1) if gpu else None,
        "expired_percent": expired,
        "source_dropped_percent": _percent(totals["mailboxOverwritten"],
                                           totals["sourceAccepted"] + totals["mailboxOverwritten"]),
        "skipped_frames": totals["skipped"] + totals["reduced"],
        "step_down_percent": step_down,
        "multiplier": last["effectiveMultiplier"],
    }
