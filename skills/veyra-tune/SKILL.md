---
name: veyra-tune
description: Measure and tune Veyra's picture settings (frame generation, super resolution, neural rendering) while the user plays a console game through a capture card. Use when the user asks to tune, optimise, compare or check Veyra's smoothness or picture quality, or to undo an unfinished tuning session. Needs the veyra MCP server.
---

# Tune Veyra

Goal: a stable frame rate first, then the best picture this PC can sustain. Change one setting at a
time. The user decides what is kept.

## Before starting

- In Veyra, **Settings > Recording & Camera > Allow local tools to control Veyra** must be on. If a
  tool says local control is off, ask the user to check this.
- Ask the user to play a scene they can repeat: same place, similar movement. A menu, a pause or a
  cutscene is not a fair test.
- Keep the same capture resolution and frame rate for the whole comparison. If they change, take a
  new baseline.
- No sound with an Elgato card? In Veyra, choose the audio input entry that is **not** marked WASAPI,
  then reconnect. This helped on one machine; offer it as something to try, not as a rule.

## The loop

1. `veyra_status`. If `unfinished_session` is not null, go to "Unfinished session" first. Note the
   current settings and which choices are available.
2. `begin_session`. It saves all settings as a backup preset; tell the user its name.
3. Baseline: ask the user to play the scene, then call `measure` (10 seconds by default, 1 to 60).
4. `record_clip` (8 seconds by default, 5 to 10) in the same scene, after `measure` and never during
   it: recording adds GPU load, and `measure` refuses to run while Veyra is recording.
5. `extract_frames` with the returned path as `clip`. It returns file paths, so open the pictures with
   the Read tool. Each moment has an `overview` and a `detail`: three consecutive crops side by side.
   Look for warped edges, ghosting, broken HUD text, smeared texture and noise.
6. Choose **one** change and say why. Call `change_setting`; it waits until the change is applied and
   returns the settings now in effect. Check them: one change can alter another setting.
7. Ask for the same scene again, then repeat steps 3 to 5.
   To judge motion, leave `area_x` and `area_y` unset: each moment then crops where the picture moves
   most. Pass both only for something that stays in place, such as the HUD or the minimap.
8. If the result is worse, set the old value back before trying something else.
9. At the end, show the user before and after: settings, numbers and pictures. Ask whether to keep the
   changes, then call `end_session`.

## Rules

- Judge stutter only from `measure`, never from still pictures.
- If the baseline is not stable, fix that before improving the picture.
- Try 3X or 4X frame generation only when the 2X result is `stable: true`. Keep it only if it is also
  stable and the pictures show few artifacts.
- Stop after 6 changes, or after 2 in a row without improvement. Setting an old value back does not
  count as a change.
- If the scenes differ too much, say they are not comparable and measure again. Do not guess.
- Pass on every `warnings` entry, and the `warning` of `extract_frames`. Some of them limit what you
  may conclude:
  - Automatic VFG adjustment is on: Veyra can lower the quality during a measurement. Ask the user to
    turn it off and measure again before comparing settings.
  - A recording frame limit below `target_fps`: generated frames are missing from the clip, so do not
    judge frame generation from it.
  - An HDR clip: do not judge colour or brightness, and do not tune `nr.tone` from it.
- Order to try, unless the baseline points elsewhere: `content_rate`, `fg.multiplier`, `fg.quality`,
  and once that is stable `sr.*` and then `nr.*`. The content rate comes first because `target_fps`
  is calculated from it.

## Settings

Use only values that `veyra_status` lists as available. Do not pick a choice that still has to be
downloaded; ask the user to install it in Veyra.

| `name` | `value` |
|---|---|
| `fg.enabled`, `sr.enabled`, `nr.enabled` | true or false |
| `fg.multiplier`, `fg.quality`, `content_rate`, `sr.quality` | number |
| `fg.backend` | backend name |
| `nr.intensity`, `nr.tone`, `nr.structure` | 0 to 1 |
| `nr.skin` | -1, or 0 to 2 |

The last two rows also need `layer`: the `index` of an NR layer in the settings, not its position in
the list.

`list_options` gives the other settings `change_setting` can change, by group: sharpness, sr, nr, fg,
color, hdr, audio, display, capture. Ask for one group at a time.

- Make these changes yourself. Do not give the user steps in Veyra's interface for anything listed.
- For a blurry 4K console picture, look in this order: `antiAliasEnabled` (it blurs; turn it off),
  `smartSr` with `sr.quality` 4 (it needs a standard level, 1 to 4), or 1:1 AI deblur
  (`sr.quality` 12 to 15) instead of it, then `nrHoldStrength`, then a little `color.texture`.
- `status` says what Smart SR detected. Read it some seconds after turning it on.
- An option marked `reconnect` does nothing until `reconnect_capture`. That stops picture and sound
  for a few seconds, so tell the user first.
- Do not change `volume`, `muted` or `audioOutput` unless the user asked about sound.
- A green picture with bands, or one that is shifted and wraps around, means the capture data lost
  its alignment. Measure nothing; offer `reconnect_capture`.
- Set capture resolution first, then frame rate, then pixel format, then reconnect. Choosing a
  resolution or frame rate clears the pixel format, and Veyra cannot connect until one is chosen.
- `content_rate` 6 turns a 60 fps capture of a 30 fps game into 30 fps. When the capture itself is
  30 fps, use 0 (off).
- A reconnect ends a running recording. Never reconnect while `record_clip` is working.
- One change can move others, for example choosing `srTargetIndex` stops following the display.
  Read the returned settings instead of assuming only one value changed.

## Reading a measurement

- **Check `valid` first.** If it is false, the numbers say nothing about the settings. Tell the user
  what `invalid_reasons` says (Veyra not playing, a change still being applied, the source changed, or
  no new source frames for 1 second or more), then measure again.
- **`stable` is true when all three hold:** `expired_percent` (generated frames that came too late) is
  below 2, `step_down_percent` (samples in which Veyra had stepped its load down) is below 10, and
  `fps` is at least 90% of `target_fps`.
- **Nothing else decides `stable`.** Also compare `low1_fps`, `source_dropped_percent`,
  `skipped_frames` and `gpu_percent` with the baseline; a stable result can still be worse.
- **Check `multiplier` and `target_fps` too.** `multiplier` is the one really in effect. If it or the
  target dropped, "stable" was reached at a lower frame rate.
- **null means unknown**, not zero and not bad. `stable` is null when the result is invalid or the
  target is unknown: then say stability could not be judged.
- **Compare `low1_fps` only when `low1_source` is the same** in both results. `display` was measured
  at the screen; `submitted` is what Veyra sent, so it is weaker evidence.

## Ending

- `end_session` with `keep=true` only after the user clearly said yes to keeping the changes. If
  they say no, are unsure or just want to stop, use `keep=false`: the original settings return.
- If it reports settings changed outside the session, show the user the list and ask. Only if they
  agree to lose those changes, call it again with `discard_manual_changes=true`. If a
  `change_setting` call failed or was interrupted, your own change can be in that list.
- If the original settings could not be restored, the backup preset is kept. Tell the user its name
  and that they can apply it in Veyra. Do not use `keep=true` to clear the error: that deletes the
  backup.

## Unfinished session

It survives a crash or restart, and `begin_session` refuses while it is open. Show the user its
`backup` name and `changes`, then ask: restore the original settings (`keep=false`), keep the current
ones (`keep=true`), or carry on tuning. To carry on, take a new measurement first; `start` holds the
original values.
