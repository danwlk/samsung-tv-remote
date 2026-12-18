import json

import pytest
from websockets.exceptions import ConnectionClosedError

from app import tv as tv_module
from app.tv import TV


class FakeRemote:
    """Stands in for SamsungTVWSAsyncRemote. Behaviour is set per instance through `script`."""

    def __init__(self, script, **kwargs):
        self.kwargs = kwargs
        self.alive = False
        self.sent = []
        self.closed = False
        self.connect_error, self.send_error, self.close_error = script.pop(0)

    async def start_listening(self):
        if self.connect_error:
            raise self.connect_error
        self.alive = True

    def is_alive(self):
        return self.alive

    async def send_command(self, command):
        if self.send_error:
            self.alive = False
            raise self.send_error
        self.sent.append(json.loads(command.get_payload())["params"]["DataOfCmd"])

    async def close(self):
        self.closed = True
        self.alive = False
        if self.close_error:
            raise self.close_error


@pytest.fixture
def remotes(monkeypatch):
    """Each entry is (connect_error, send_error, close_error) for the next remote created."""
    created = []
    script = []

    def make(**kwargs):
        remote = FakeRemote(script, **kwargs)
        created.append(remote)
        return remote

    monkeypatch.setattr(tv_module, "SamsungTVWSAsyncRemote", make)
    return created, script


async def test_first_key_opens_the_connection_without_press_delay(remotes):
    created, script = remotes
    script.append((None, None, None))
    tv = TV("tv.test", "token.txt")

    await tv.send_key("KEY_VOLUP")

    assert [r.sent for r in created] == [["KEY_VOLUP"]]
    assert created[0].kwargs["key_press_delay"] == 0
    assert created[0].kwargs["token_file"] == "token.txt"
    assert tv.status == "connected"


async def test_connect_reuses_a_live_connection(remotes):
    created, script = remotes
    script.append((None, None, None))
    tv = TV("tv.test", "token.txt")

    await tv.connect()
    await tv.connect()
    await tv.send_key("KEY_UP")

    assert len(created) == 1
    assert created[0].sent == ["KEY_UP"]


async def test_tv_unreachable_means_off_and_nothing_sent(remotes):
    created, script = remotes
    script.append((OSError("No route to host"), None, None))
    tv = TV("tv.test", "token.txt")

    await tv.send_key("KEY_VOLUP")

    assert tv.status == "off"
    assert created[0].sent == []


async def test_dropped_socket_is_reopened_and_the_key_still_sent(remotes):
    created, script = remotes
    script.append((None, ConnectionClosedError(None, None), None))
    script.append((None, None, None))
    tv = TV("tv.test", "token.txt")

    await tv.send_key("KEY_VOLUP")

    assert created[0].closed
    assert created[1].sent == ["KEY_VOLUP"]
    assert tv.status == "connected"


async def test_gives_up_after_two_failed_sends(remotes):
    created, script = remotes
    script.append((None, ConnectionClosedError(None, None), None))
    script.append((None, ConnectionClosedError(None, None), None))
    tv = TV("tv.test", "token.txt")

    await tv.send_key("KEY_VOLUP")

    assert len(created) == 2
    assert tv.status == "off"


async def test_close_ignores_errors_from_a_dead_socket(remotes):
    created, script = remotes
    script.append((None, None, OSError("gone")))
    tv = TV("tv.test", "token.txt")
    await tv.connect()

    await tv.close()

    assert created[0].closed
    assert tv.status == "off"
