import contextlib
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles

from app.config import Settings
from app.tv import TV

KEYS = {
    "KEY_UP",
    "KEY_DOWN",
    "KEY_LEFT",
    "KEY_RIGHT",
    "KEY_ENTER",
    "KEY_RETURN",
    "KEY_HOME",
    "KEY_VOLUP",
    "KEY_VOLDOWN",
    "KEY_MUTE",
    "KEY_PLAY",
    "KEY_PAUSE",
}
STATIC = Path(__file__).parent.parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = Settings()
    app.state.tv = TV(settings.tv_host, settings.token_file)
    app.state.pages = set()
    yield
    await app.state.tv.close()


app = FastAPI(lifespan=lifespan)


async def broadcast_status(app: FastAPI) -> None:
    message = {"type": "status", "tv": app.state.tv.status}
    for page in list(app.state.pages):
        # A page can close between being listed and being sent to.
        with contextlib.suppress(WebSocketDisconnect, RuntimeError):
            await page.send_json(message)


@app.websocket("/ws")
async def remote(websocket: WebSocket):
    tv = websocket.app.state.tv
    pages = websocket.app.state.pages
    await websocket.accept()
    pages.add(websocket)
    try:
        await tv.connect()
        await broadcast_status(websocket.app)
        while True:
            message = await websocket.receive_json()
            if message.get("type") != "key" or message.get("key") not in KEYS:
                await websocket.send_json({"type": "error", "message": "unknown key"})
                continue
            before = tv.status
            await tv.send_key(message["key"])
            if tv.status != before:
                await broadcast_status(websocket.app)
    except WebSocketDisconnect:
        pass
    finally:
        pages.discard(websocket)


app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")
