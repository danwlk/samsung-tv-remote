import asyncio
import contextlib

from samsungtvws.async_remote import SamsungTVWSAsyncRemote
from samsungtvws.exceptions import ConnectionFailure
from samsungtvws.remote import SendRemoteKey
from websockets.exceptions import WebSocketException

CONNECT_TIMEOUT = 3  # seconds
TV_ERRORS = (OSError, WebSocketException, ConnectionFailure)


class TV:
    def __init__(self, host: str, token_file: str):
        self.host = host
        self.token_file = token_file
        self.remote: SamsungTVWSAsyncRemote | None = None
        # One connection attempt at a time, so a burst of presses can't open several sockets.
        self.lock = asyncio.Lock()

    @property
    def status(self) -> str:
        return "connected" if self.remote is not None and self.remote.is_alive() else "off"

    async def connect(self) -> None:
        async with self.lock:
            await self.open()

    async def send_key(self, key: str) -> None:
        async with self.lock:
            # The second try covers a socket the TV dropped since the last press.
            for _ in range(2):
                if not await self.open():
                    return
                try:
                    await self.remote.send_command(SendRemoteKey.click(key))
                    return
                except TV_ERRORS:
                    await self.close()

    async def open(self) -> bool:
        if self.status == "connected":
            return True
        await self.close()
        remote = SamsungTVWSAsyncRemote(
            host=self.host,
            port=8002,
            token_file=self.token_file,
            timeout=CONNECT_TIMEOUT,
            # The library's default sleeps 1 s after every command, so quick presses would queue.
            key_press_delay=0,
        )
        try:
            await remote.start_listening()
        except TV_ERRORS:
            return False
        self.remote = remote
        return True

    async def close(self) -> None:
        remote, self.remote = self.remote, None
        if remote is not None:
            with contextlib.suppress(*TV_ERRORS):
                await remote.close()
