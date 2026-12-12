"""A tuning session: every change can be taken back, even after a crash."""
import json
import math
import os
import time
from datetime import datetime
from pathlib import Path

from .client import ControlOff, UnsupportedVeyra, VeyraError

SETTLE_SECONDS = 3.5      # Veyra's own Auto Configure waits this long after a change
APPLY_TIMEOUT = 30
NR_KEYS = ("intensity", "tone", "structure", "skin")
ROUTES = {
    "fg.enabled": ("fg", "enabled"),
    "fg.multiplier": ("fg/multiplier", "value"),
    "fg.backend": ("fg/backend", "name"),
    "fg.quality": ("fg/quality", "value"),
    "content_rate": ("content-rate", "value"),
    "sr.enabled": ("sr", "enabled"),
    "sr.quality": ("sr/quality", "value"),
    "nr.enabled": ("nr", "enabled"),
}
SETTING_NAMES = (*ROUTES, *(f"nr.{key}" for key in NR_KEYS))


class NoSession(Exception):
    """There is no open session."""


class SessionOpen(Exception):
    """A session is already open."""


class SettingsChangedByHand(Exception):
    """The user changed settings in Veyra during the session."""


class RevertFailed(Exception):
    """The original settings are not back; the backup was kept."""


def values(settings):
    """The settings that a change or a revert can affect, without lists of choices."""
    fg, sr, nr = settings["fg"], settings["sr"], settings["nr"]
    flat = {"fg.enabled": fg["enabled"], "fg.multiplier": fg["multiplier"], "fg.backend": fg["backend"],
            "fg.quality": fg["quality"], "content_rate": settings["contentRate"],
            "sr.enabled": sr["enabled"], "sr.quality": sr["quality"]}
    for layer in nr["layers"]:
        for key in ("enabled", *NR_KEYS):
            flat[f"nr.layer{layer['index']}.{key}"] = layer[key]
    return flat


def differences(expected, actual):
    def same(a, b):
        if isinstance(a, float) or isinstance(b, float):
            return a is not None and b is not None and math.isclose(a, b, abs_tol=1e-4)
        return a == b
    return {name: (expected.get(name), actual.get(name)) for name in sorted(expected.keys() | actual.keys())
            if not same(expected.get(name), actual.get(name))}


def _describe(changed):
    return "; ".join(f"{name}: {before} -> {after}" for name, (before, after) in changed.items())


class Session:
    def __init__(self, client, work_dir, settle=SETTLE_SECONDS):
        self._client, self._settle = client, settle
        self._file = Path(work_dir) / "session.json"

    def options(self):
        """Veyra's options by name, or {} for a Veyra that does not have them."""
        try:
            return {option["name"]: option for option in self._client.get("options")["items"]}
        except UnsupportedVeyra:
            return {}

    def _snapshot(self, settings, with_options=True):
        options = self.options() if with_options else {}
        return {**values(settings), **{name: option["value"] for name, option in options.items()}}

    def unfinished(self):
        try:
            return json.loads(self._file.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None

    def _open(self):
        content = self.unfinished()
        if content is None:
            raise NoSession("Start a session first, so that the current settings are backed up.")
        return content

    def _save(self, content):
        self._file.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._file.with_suffix(".tmp")
        temporary.write_text(json.dumps(content, indent=1), encoding="utf-8")
        os.replace(temporary, self._file)

    def begin(self):
        content = self.unfinished()
        if content:
            raise SessionOpen(f"A session is still open (backup preset '{content['backup']}'). End it first.")
        settings = self._client.get("settings")
        name = f"api-backup {datetime.now():%Y-%m-%d %H%M%S}"
        self._client.post("preset/save", {"name": name})
        start = self._snapshot(settings)
        self._save({"backup": name, "node_mode": settings["nodeMode"], "smooth": settings["fgSmooth"],
                    "options": True, "start": start, "expected": start, "changes": []})
        return name

    def change(self, name, value, layer=None):
        content = self._open()
        option = name not in SETTING_NAMES
        if option and name not in self.options():
            raise ValueError(f"Unknown setting '{name}'. Use one of: {', '.join(SETTING_NAMES)}, "
                             "or a name from list_options.")
        if option:
            route, body = "option", {"name": name, "value": value}
        elif name in ROUTES:
            route, field = ROUTES[name]
            body = {field: value}
        else:
            if layer is None:
                raise ValueError("This setting needs `layer`: the index of an NR layer from the settings.")
            route, body = "nr/layer", {"index": layer, "key": name.removeprefix("nr."), "value": value}
        # Written first: if this process dies now, the change is still known to a later revert.
        content["changes"].append({"name": name, "value": value, "layer": layer})
        self._save(content)
        try:
            self._client.post(route, body)
        except VeyraError as error:
            if error.status:
                content["changes"].pop()
                self._save(content)
            raise
        try:
            settings = self._settled()
        except VeyraError:
            # Veyra took the change but is slow to apply it: it is ours, not a manual one.
            content["expected"] = self._snapshot(self._client.get("settings"), content.get("options"))
            self._save(content)
            raise
        content["expected"] = self._snapshot(settings, content.get("options"))
        self._save(content)
        return {**settings, "option": {name: content["expected"].get(name)}} if option else settings

    def end(self, keep, discard_manual_changes=False):
        content = self._open()
        note = ""
        if not keep:
            settings = self._revert(content, discard_manual_changes)
            if content["smooth"] and not settings["fgSmooth"]:
                # Veyra turns it off when the content rate changes, and presets do not store it.
                note = " Smooth frame generation was on before and is now off; turn it on again in Veyra."
        self._file.unlink()
        try:
            self._client.post("preset/delete", {"name": content["backup"]})
        except (VeyraError, ControlOff, UnsupportedVeyra):
            return (f"{'The changes were kept' if keep else 'The original settings are back'}, but the backup "
                    f"preset '{content['backup']}' could not be removed; you can delete it in Veyra.{note}")
        return "The changes were kept." if keep else f"The original settings are back.{note}"

    def _revert(self, content, discard_manual_changes):
        with_options = content.get("options")
        manual = differences(content["expected"], self._snapshot(self._client.get("settings"), with_options))
        if manual and not discard_manual_changes:
            raise SettingsChangedByHand(f"Settings were changed outside this session: {_describe(manual)}. "
                                        "Reverting would undo these too.")
        kept = f"The backup preset '{content['backup']}' was kept; you can apply it in Veyra."
        try:
            self._client.post("preset", {"name": content["backup"]})
        except VeyraError as error:
            raise RevertFailed(f"Veyra refused to restore the settings: {error}. {kept}") from None
        settings = self._settled()
        if with_options and self._restore_options(content["start"]):
            settings = self._settled()
        left = differences(content["start"], self._snapshot(settings, with_options))
        if left:
            raise RevertFailed(f"Some settings did not return: {_describe(left)}. {kept}")
        return settings

    def _restore_options(self, start):
        """Presets do not hold audio, display and capture settings, so these go back one by one."""
        moved, reconnect = False, False
        for _ in range(2):  # putting one back can move another
            options = self.options()
            changed = differences({name: start.get(name) for name in options},
                                  {name: option["value"] for name, option in options.items()})
            for name in (n for n in options if n in changed):  # Veyra's order: resolution before frame rate before format
                try:
                    self._client.post("option", {"name": name, "value": start.get(name)})
                except VeyraError:
                    pass  # reported by the comparison that follows
                moved, reconnect = True, reconnect or options[name]["reconnect"]
            if not changed:
                break
        if reconnect:
            try:
                self._client.post("capture/reconnect")
            except VeyraError:
                pass  # no capture card is connected now; the values are stored
        return moved

    def _settled(self):
        time.sleep(self._settle)
        deadline = time.monotonic() + APPLY_TIMEOUT
        while self._client.get("metrics")["applying"]:
            if time.monotonic() > deadline:
                raise VeyraError(0, "applying", "Veyra is still applying the settings.")
        return self._client.get("settings")
