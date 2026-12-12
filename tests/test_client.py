import time

import pytest

from veyra_mcp.client import ControlOff, UnsupportedVeyra, VeyraClient, VeyraError


def test_get_returns_the_reply(veyra):
    veyra.gets["/control/state"] = {"recording": True}
    assert VeyraClient(veyra.data_dir).get("state")["recording"] is True


def test_post_sends_the_json_body(veyra):
    veyra.posts["/control/fg"] = (202, {"ok": True, "result": "accepted"})
    assert VeyraClient(veyra.data_dir).post("fg", {"enabled": True})["result"] == "accepted"
    assert veyra.requests == [("POST", "/control/fg", {"enabled": True})]


def test_missing_control_file_means_control_is_off(tmp_path):
    with pytest.raises(ControlOff):
        VeyraClient(tmp_path).get("state")


def test_restart_with_a_new_token_is_followed_once(veyra):
    client = VeyraClient(veyra.data_dir)
    client.get("state")
    veyra.restart("token-2")
    assert client.get("state")["recording"] is False


def test_revoked_token_without_a_new_file_means_control_is_off(veyra):
    client = VeyraClient(veyra.data_dir)
    client.get("state")
    veyra.token = "token-2"
    with pytest.raises(ControlOff):
        client.get("state")


def test_stopped_veyra_means_control_is_off(veyra):
    client = VeyraClient(veyra.data_dir)
    veyra.close()
    with pytest.raises(ControlOff):
        client.get("state")


def test_route_missing_from_this_veyra_is_not_reported_as_control_off(veyra):
    with pytest.raises(UnsupportedVeyra, match="metrics"):
        VeyraClient(veyra.data_dir).get("metrics")


def test_refusal_carries_the_message_from_veyra(veyra):
    veyra.posts["/control/fg"] = (409, {"ok": False, "error": "refused", "message": "no FG node"})
    with pytest.raises(VeyraError, match="no FG node") as caught:
        VeyraClient(veyra.data_dir).post("fg", {"enabled": True})
    assert (caught.value.status, caught.value.error) == (409, "refused")


def test_rate_limited_request_is_retried(veyra):
    veyra.queued = [(429, {"ok": False, "error": "state rate limit"})]
    assert VeyraClient(veyra.data_dir).get("state")["recording"] is False


def test_requests_keep_to_the_documented_rate_limits(veyra):
    veyra.posts["/control/fg"] = (202, {"ok": True})
    client = VeyraClient(veyra.data_dir)
    client.get("state")
    start = time.monotonic()
    client.get("state")
    assert time.monotonic() - start >= 0.25
    client.post("fg", {"enabled": True})
    start = time.monotonic()
    client.post("fg", {"enabled": True})
    assert time.monotonic() - start >= 0.30


@pytest.mark.parametrize("endpoint", ["http://example.com/control/", "http://127.0.0.1@example.com/control/"])
def test_token_is_never_sent_off_this_computer(veyra, endpoint):
    veyra.write_control_file(endpoint=endpoint)
    with pytest.raises(ControlOff, match="127.0.0.1"):
        VeyraClient(veyra.data_dir).get("state")


def test_errors_do_not_contain_the_token(veyra):
    veyra.posts["/control/fg"] = (409, {"ok": False, "error": "refused"})
    with pytest.raises(VeyraError) as caught:
        VeyraClient(veyra.data_dir).post("fg", {"enabled": True})
    assert "token-1" not in str(caught.value) + repr(caught.value)
