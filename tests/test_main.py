import pytest
from fastapi.testclient import TestClient

from app import main


class FakeTV:
    def __init__(self):
        self.status = "connected"
        self.keys = []
        self.status_after_send = "connected"

    async def connect(self):
        pass

    async def send_key(self, key):
        self.keys.append(key)
        self.status = self.status_after_send

    async def close(self):
        pass


@pytest.fixture
def tv(monkeypatch):
    fake = FakeTV()
    monkeypatch.setenv("TV_HOST", "tv.test")
    monkeypatch.setattr(main, "TV", lambda host, token_file: fake)
    return fake


@pytest.fixture
def client(tv):
    with TestClient(main.app) as client:
        yield client


def test_page_is_served(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "KEY_VOLUP" in response.text


def test_page_gets_status_on_connect(client):
    with client.websocket_connect("/ws") as ws:
        assert ws.receive_json() == {"type": "status", "tv": "connected"}


def test_every_page_hears_a_new_page_connect(client):
    with client.websocket_connect("/ws") as first:
        first.receive_json()
        with client.websocket_connect("/ws") as second:
            assert second.receive_json()["type"] == "status"
            assert first.receive_json()["type"] == "status"


def test_allowed_key_reaches_tv(client, tv):
    with client.websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_json({"type": "key", "key": "KEY_VOLUP"})
        ws.send_json({"type": "key", "key": "KEY_ENTER"})
        # The handler is sequential, so the reply to a bad key means both keys above were handled.
        ws.send_json({"type": "key", "key": "nope"})
        ws.receive_json()
    assert tv.keys == ["KEY_VOLUP", "KEY_ENTER"]


@pytest.mark.parametrize(
    "message",
    [
        {"type": "key", "key": "KEY_POWER"},
        {"type": "key", "key": "KEY_FACTORY"},
        {"type": "key"},
        {"type": "launch", "key": "KEY_VOLUP"},
    ],
)
def test_unknown_key_is_rejected_and_never_sent(client, tv, message):
    with client.websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_json(message)
        assert ws.receive_json() == {"type": "error", "message": "unknown key"}
    assert tv.keys == []


def test_status_change_goes_to_every_page(client, tv):
    tv.status_after_send = "off"
    with client.websocket_connect("/ws") as first:
        first.receive_json()
        with client.websocket_connect("/ws") as second:
            second.receive_json()
            first.receive_json()
            second.send_json({"type": "key", "key": "KEY_VOLUP"})
            assert first.receive_json() == {"type": "status", "tv": "off"}
            assert second.receive_json() == {"type": "status", "tv": "off"}
