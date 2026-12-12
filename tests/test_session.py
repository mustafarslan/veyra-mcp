import copy

import pytest

from veyra_mcp.client import VeyraClient, VeyraError
from veyra_mcp.session import NoSession, RevertFailed, Session, SessionOpen, SettingsChangedByHand

SETTINGS = {
    "fg": {"enabled": True, "multiplier": 2, "multiplierChoices": [2, 3, 4], "backend": "vfg", "quality": 2,
           "backends": [{"name": "vfg", "available": True, "downloadable": False, "reason": ""}]},
    "contentRate": 6,
    "sr": {"enabled": False, "quality": 4, "levels": [{"value": 4, "available": True, "reason": ""}]},
    "nr": {"enabled": True, "layers": [{"index": 1, "enabled": True, "intensity": 0.5, "tone": 1.0,
                                        "structure": 1.0, "skin": -1.0}]},
    "vfgAutoRegulate": False, "fgSmooth": False, "nodeMode": False, "recording": {"fpsLimit": 0, "overlays": True},
}


OPTIONS = [
    {"name": "antiAliasEnabled", "group": "sharpness", "type": "bool", "value": True, "reconnect": False},
    {"name": "volume", "group": "audio", "type": "number", "value": 1, "min": 0, "max": 3, "reconnect": False},
    {"name": "captureColorRange", "group": "capture", "type": "int", "value": 1, "min": 0, "max": 2, "reconnect": True},
]


class Store:
    """Settings, options and presets behind the fake routes. Presets do not hold the options."""

    def __init__(self, veyra):
        self.veyra, self.live, self.presets = veyra, copy.deepcopy(SETTINGS), {}
        veyra.gets["/control/settings"] = lambda: copy.deepcopy(self.live)
        self.options = copy.deepcopy(OPTIONS)
        veyra.gets["/control/options"] = lambda: {"items": copy.deepcopy(self.options), "status": {}}
        veyra.gets["/control/metrics"] = {"applying": False}
        ok = (202, {"ok": True, "result": "accepted"})

        def route(action):
            def reply(body):
                action(body)
                return ok
            return reply
        veyra.posts.update({
            "/control/fg/multiplier": route(lambda b: self.live["fg"].update(multiplier=b["value"])),
            "/control/nr/layer": route(lambda b: self.live["nr"]["layers"][0].update({b["key"]: b["value"]})),
            "/control/option": route(lambda b: next(o for o in self.options if o["name"] == b["name"]).update(value=b["value"])),
            "/control/capture/reconnect": ok,
            "/control/preset/save": route(lambda b: self.presets.update({b["name"]: copy.deepcopy(self.live)})),
            "/control/preset": route(lambda b: setattr(self, "live", copy.deepcopy(self.presets[b["name"]]))),
            "/control/preset/delete": route(lambda b: self.presets.pop(b["name"])),
        })


@pytest.fixture
def store(veyra):
    return Store(veyra)


@pytest.fixture
def session(veyra, store, tmp_path):
    return Session(VeyraClient(veyra.data_dir), tmp_path / "work", settle=0)


def test_begin_saves_a_backup_preset(session, store):
    name = session.begin()
    assert name.startswith("api-backup ") and list(store.presets) == [name]


def test_change_needs_an_open_session(session, veyra):
    with pytest.raises(NoSession):
        session.change("fg.multiplier", 3)
    assert veyra.requests == []


def test_change_returns_the_effective_settings(session):
    session.begin()
    assert session.change("fg.multiplier", 3)["fg"]["multiplier"] == 3


def test_nr_change_names_the_layer(session, veyra):
    session.begin()
    session.change("nr.intensity", 0.8, layer=1)
    assert ("POST", "/control/nr/layer", {"index": 1, "key": "intensity", "value": 0.8}) in veyra.requests


def test_unknown_setting_is_refused(session):
    session.begin()
    with pytest.raises(ValueError, match="fg.multiplier"):
        session.change("fg.speed", 1)


def test_revert_restores_everything_and_removes_the_backup(session, store):
    session.begin()
    session.change("fg.multiplier", 3)
    session.change("nr.intensity", 0.8, layer=1)
    session.end(keep=False)
    assert store.live == SETTINGS and store.presets == {} and session.unfinished() is None


def test_keep_leaves_the_changes_and_removes_the_backup(session, store):
    session.begin()
    session.change("fg.multiplier", 3)
    session.end(keep=True)
    assert store.live["fg"]["multiplier"] == 3 and store.presets == {}


def test_revert_works_after_the_server_was_killed(session, store, veyra, tmp_path):
    session.begin()
    session.change("fg.multiplier", 3)
    restarted = Session(VeyraClient(veyra.data_dir), tmp_path / "work", settle=0)
    assert restarted.unfinished()["changes"] == [{"name": "fg.multiplier", "value": 3, "layer": None}]
    restarted.end(keep=False)
    assert store.live == SETTINGS


def test_second_session_cannot_replace_an_unfinished_one(session, store):
    name = session.begin()
    with pytest.raises(SessionOpen):
        session.begin()
    assert list(store.presets) == [name]


def test_manual_change_is_reported_before_reverting(session, store):
    session.begin()
    session.change("fg.multiplier", 3)
    store.live["nr"]["layers"][0]["tone"] = 0.2
    with pytest.raises(SettingsChangedByHand, match="nr.layer1.tone"):
        session.end(keep=False)
    assert store.live["nr"]["layers"][0]["tone"] == 0.2 and store.presets
    session.end(keep=False, discard_manual_changes=True)
    assert store.live == SETTINGS


def test_refused_revert_keeps_and_names_the_backup(session, store, veyra):
    name = session.begin()
    session.change("fg.multiplier", 3)
    veyra.posts["/control/preset"] = (409, {"ok": False, "error": "refused", "message": "wrong mode"})
    with pytest.raises(RevertFailed, match=name):
        session.end(keep=False)
    assert name in store.presets and session.unfinished()


def test_incomplete_revert_is_not_reported_as_success(session, store, veyra):
    name = session.begin()
    session.change("fg.multiplier", 3)
    veyra.posts["/control/preset"] = (202, {"ok": True, "result": "accepted"})
    with pytest.raises(RevertFailed, match="fg.multiplier"):
        session.end(keep=False)
    assert name in store.presets and session.unfinished()


def test_no_session_is_recorded_when_the_backup_fails(session, veyra):
    veyra.posts["/control/preset/save"] = (409, {"ok": False, "error": "refused"})
    with pytest.raises(Exception):
        session.begin()
    assert session.unfinished() is None


def test_own_change_that_settles_late_is_not_called_manual(session, store, veyra, monkeypatch):
    monkeypatch.setattr("veyra_mcp.session.APPLY_TIMEOUT", 0)
    session.begin()
    veyra.gets["/control/metrics"] = {"applying": True}
    with pytest.raises(VeyraError, match="still applying"):
        session.change("fg.multiplier", 3)
    veyra.gets["/control/metrics"] = {"applying": False}
    session.end(keep=False)
    assert store.live == SETTINGS


def test_ending_reports_a_backup_left_behind_when_control_is_off(session, store, veyra):
    name = session.begin()
    session.change("fg.multiplier", 3)
    veyra.posts["/control/preset/delete"] = (403, {"ok": False, "error": "control token required"})
    assert name in session.end(keep=True)
    assert session.unfinished() is None and name in store.presets


def test_smooth_fg_that_a_revert_cannot_restore_is_reported(session, store, veyra):
    """Veyra turns smooth FG off when the content rate changes, and presets do not store it."""
    store.live["fgSmooth"] = True
    session.begin()
    store.presets[session.unfinished()["backup"]]["fgSmooth"] = False
    session.change("fg.multiplier", 3)
    store.live["fgSmooth"] = False
    assert "smooth" in session.end(keep=False).lower()
    assert session.unfinished() is None


def test_an_option_is_changed_by_its_name(session, store):
    session.begin()
    assert session.change("antiAliasEnabled", False)["option"] == {"antiAliasEnabled": False}
    assert store.options[0]["value"] is False


def test_revert_puts_the_options_back_and_reconnects_the_capture_card(session, store, veyra):
    session.begin()
    session.change("volume", 0.5)
    session.change("captureColorRange", 2)
    session.end(keep=False)
    assert store.options == OPTIONS and session.unfinished() is None
    assert [r[1] for r in veyra.requests].count("/control/capture/reconnect") == 1


def test_revert_without_a_capture_change_does_not_interrupt_the_picture(session, store, veyra):
    session.begin()
    session.change("volume", 0.5)
    session.end(keep=False)
    assert store.options == OPTIONS and "/control/capture/reconnect" not in [r[1] for r in veyra.requests]


def test_an_option_that_does_not_return_is_reported(session, store, veyra):
    name = session.begin()
    session.change("volume", 0.5)
    veyra.posts["/control/option"] = (409, {"ok": False, "error": "refused"})
    with pytest.raises(RevertFailed, match="volume"):
        session.end(keep=False)
    assert name in store.presets


def test_an_option_changed_by_hand_is_reported(session, store):
    session.begin()
    store.options[1]["value"] = 0.2
    with pytest.raises(SettingsChangedByHand, match="volume"):
        session.end(keep=False)


def test_a_veyra_without_options_still_works(session, store, veyra):
    del veyra.gets["/control/options"]
    session.begin()
    session.change("fg.multiplier", 3)
    session.end(keep=False)
    assert store.live == SETTINGS


def test_a_session_from_before_options_can_still_end(session, store):
    session.begin()
    content = session.unfinished()
    for key in ("start", "expected"):
        for option in OPTIONS:
            content[key].pop(option["name"])
    content.pop("options")
    session._save(content)
    session.end(keep=False)
    assert store.live == SETTINGS


def test_revert_handles_an_option_that_moves_another(session, store, veyra):
    """As in Veyra: switching one option back can change one that was already put back."""
    session.begin()
    session.change("antiAliasEnabled", False)
    session.change("captureColorRange", 2)

    def move(body):
        next(o for o in store.options if o["name"] == body["name"]).update(value=body["value"])
        if body["name"] == "captureColorRange" and not move.done:
            move.done = True
            store.options[0]["value"] = False
        return 202, {"ok": True, "result": "accepted"}
    move.done = False
    veyra.posts["/control/option"] = move
    session.end(keep=False)
    assert store.options == OPTIONS


@pytest.mark.parametrize("following", [True, False])
def test_revert_restores_the_sr_target_and_whether_it_follows_the_display(session, store, veyra, following):
    """As in Veyra: choosing a size stops following, and following chooses the size of the display."""
    store.options = [{"name": "srTargetIndex", "type": "int", "value": 4 if following else 2, "reconnect": False},
                     {"name": "srTargetFollowDisplay", "type": "bool", "value": following, "reconnect": False}]
    start = copy.deepcopy(store.options)

    def choose(body):
        index, follow = store.options
        if body["name"] == "srTargetIndex":
            index["value"], follow["value"] = body["value"], False
        else:
            follow["value"] = body["value"]
            if body["value"]:
                index["value"] = 4
        return 202, {"ok": True, "result": "accepted"}
    veyra.posts["/control/option"] = choose
    session.begin()
    if following:
        session.change("srTargetIndex", 1)
    else:
        session.change("srTargetFollowDisplay", True)
    assert store.options != start
    session.end(keep=False)
    assert store.options == start
