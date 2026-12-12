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


class Store:
    """Settings and presets behind the fake routes."""

    def __init__(self, veyra):
        self.veyra, self.live, self.presets = veyra, copy.deepcopy(SETTINGS), {}
        veyra.gets["/control/settings"] = lambda: copy.deepcopy(self.live)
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
