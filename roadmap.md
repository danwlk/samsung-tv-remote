# Samsung TV Remote

A phone remote for a Samsung smart TV (Tizen). A small Python server on the Mac (or a Raspberry Pi later) keeps a connection to the TV, and serves a web page that the phone opens and adds to its home screen.

```
Phone browser ──HTTP + WebSocket (LAN, plain)──▶ FastAPI server (Mac/Pi :8000) ──wss :8002 (token)──▶ Samsung TV
                                                                               ──UDP Wake-on-LAN────▶ TV (power on)
```

**Why a server in the middle:** the TV's remote-control socket (`wss://<tv>:8002`) uses a self-signed certificate, which a phone browser refuses to connect to. The server connects instead, so the page only talks plain HTTP to the Mac. A native app (Expo or Swift) comes later and can reuse the same server API (see [Later](#later)).

## Done means

- From the phone, on the same Wi-Fi, opening the home-screen icon shows the remote.
- D-pad, OK, Back, Home, volume, mute, play/pause and power all act on the TV with no noticeable delay.
- Power works from off (Wake-on-LAN) and from on (`KEY_POWER`).
- The page shows whether the TV is connected, and the server reconnects on its own after the TV is turned off and on again.
- The TV asks to **Allow** only on the very first connection.

## Stack

| Piece | Choice | Why |
|---|---|---|
| Package manager | `uv`, Python 3.13 in `.python-version` | wiki: [[uv]], [[linter-and-package-manager]] |
| Lint / format | `ruff`, line length 100, `select = ["E", "F", "I"]` | wiki: [[ruff]] |
| Server | FastAPI + `uvicorn[standard]` | wiki: [[fastapi]]. The phone ↔ server WebSocket is built in. |
| TV protocol | `samsungtvws[async]` 3.0.7 ([xchwarze/samsung-tv-ws-api](https://github.com/xchwarze/samsung-tv-ws-api), maintained, Tizen 2016+) | Handles the 8002 TLS socket, the token and app launch |
| Power on | `wakeonlan` | Magic packet to the TV's MAC |
| Config | `pydantic-settings`, read from `.env` | `TV_HOST`, `TV_MAC`, `TOKEN_FILE` |
| Page | One static `index.html` (plain HTML/CSS/JS, no build step) + `manifest.json` + icon | Nothing to compile |
| Tests | `pytest` + `pytest-asyncio`, 90% coverage gate in `addopts` | wiki: [[test-coverage-gate]] |

## Layout

```
samsung-tv-remote/
  app/
    config.py      Settings (pydantic-settings): TV_HOST, TV_MAC, TOKEN_FILE, PORT
    tv.py          The TV connection: connect, reconnect, send_key, power_on, status
    main.py        FastAPI app: GET / serves static/, WS /ws takes button presses
  static/
    index.html     the remote
    manifest.json  name, icon, display: standalone (for Add to Home Screen)
    icon.png
  tests/
  .env.example     TV_HOST=192.168.1.50  TV_MAC=aa:bb:cc:dd:ee:ff
  .gitignore       .env, token.txt, .venv
  pyproject.toml
  roadmap.md
```

## Phone ↔ server protocol

One WebSocket at `/ws`, JSON messages. The future Expo or Swift app speaks the same protocol, so the server doesn't change.

```jsonc
// phone → server
{"type": "key", "key": "KEY_VOLUP"}
{"type": "power_on"}

// server → phone (sent on connect and whenever it changes)
{"type": "status", "tv": "connected" | "connecting" | "off"}
```

- The server accepts only keys from an allowlist (the buttons below). Anything else gets `{"type": "error", "message": "unknown key"}` and is not sent to the TV.
- Holding a button (volume, d-pad) repeats on the phone: the page sends `key` about every 150 ms while it's held. No press and release protocol for now.

### Buttons (v1)

| Button | Key |
|---|---|
| ▲ ▼ ◀ ▶ | `KEY_UP` `KEY_DOWN` `KEY_LEFT` `KEY_RIGHT` |
| OK | `KEY_ENTER` |
| Back | `KEY_RETURN` |
| Home | `KEY_HOME` |
| Vol + / Vol − | `KEY_VOLUP` `KEY_VOLDOWN` |
| Vol +10 / Vol −10 | the page sends `KEY_VOLUP` or `KEY_VOLDOWN` ten times back to back |
| Mute | `KEY_MUTE` |
| Play / Pause | `KEY_PLAY` `KEY_PAUSE` |
| Power | `power_on` (Wake-on-LAN) when the status is `off`, else `KEY_POWER` |

## The TV connection (`app/tv.py`)

- **One long-lived connection**, opened at server start, with `SamsungTVWSAsyncRemote(host, port=8002, token_file=..., key_press_delay=0)`.
- **`key_press_delay=0` is required.** The library sleeps `key_press_delay` seconds after every command it sends, and the default is **1 second**, so quick presses would queue up a second apart.
- **Token:** on the first connection the TV shows an **Allow** prompt. The library saves the token to `TOKEN_FILE` and reuses it after that. On the TV, set *Device Connection Manager → Access Notification → First Time Only*, or it can ask every time.
- **Reconnect:** if a send fails, mark the status `off`, then retry in the background (every 3 s, say) until the TV answers. Each change goes to every open page.
- **Power on:** `wakeonlan.send_magic_packet(TV_MAC)`, then the reconnect loop picks the TV up once it's awake. On the TV this needs *Power On with Mobile* turned on (usually *Settings → General → Network → Expert Settings*; it moves around by model year).
- **Same subnet:** the TV refuses WebSocket connections from another subnet or VLAN. The Mac and TV must be on the same network (not a guest network).

## Phases

### Phase 0: Smoke test (no server)

Prove the Mac can drive the TV before building anything.

1. `uv init`, then `uv add "samsungtvws[async]"`, and set up `ruff` before any app code.
2. On the TV, find its IP (and MAC, for later) under *Settings → General → Network → Network Status*. Give it a fixed address in the router (a DHCP reservation).
3. Run:

   ```python
   import asyncio
   from samsungtvws.async_remote import SamsungTVWSAsyncRemote
   from samsungtvws.remote import SendRemoteKey


   async def main():
       tv = SamsungTVWSAsyncRemote(
           host="192.168.1.50", port=8002, token_file="token.txt", key_press_delay=0
       )
       await tv.start_listening()
       await tv.send_command(SendRemoteKey.click("KEY_VOLUP"))
       await tv.close()


   asyncio.run(main())
   ```

**Verify:** the TV shows the Allow prompt. After you accept, the volume goes up one step and `token.txt` exists. A second run raises the volume with **no** prompt.

### Phase 1: Server and core buttons

`app/config.py`, `app/tv.py`, `app/main.py` and `static/index.html` with the buttons above (power excluded). Run with `uv run uvicorn app.main:app --host 0.0.0.0 --port 8000`.

**Verify:**
- Tests: allowed keys reach a fake TV, unknown keys are rejected and never reach it, and every page that connects gets a `status` message. The TV is always mocked in tests.
- On the phone, `http://<mac>.local:8000` (or the Mac's IP) loads the remote, and every button acts on the TV with no noticeable delay.
- Ten quick presses of Vol + change the volume by ten steps within about a second.

### Phase 2: Power and status

Wake-on-LAN, the reconnect loop, and a status dot on the page (green connected, amber connecting, grey off).

**Verify:** turn the TV off with the phone, then back on with the phone. The dot goes grey then amber then green, and the buttons work again without restarting the server.

### Phase 3: Home-screen app

`manifest.json` (`display: standalone`, name, icon), `apple-mobile-web-app-capable`, no pinch or double-tap zoom, big touch targets, and the page reconnects its WebSocket when the phone wakes or the app comes back to the foreground.

**Verify:** *Add to Home Screen* gives an icon that opens full screen with no browser bar. After the phone has been locked for a while, the first press still works.

### Phase 4: Always on

The remote only works while the server runs.

- **Mac:** a `launchd` agent (`~/Library/LaunchAgents/…plist`) that starts the server at login and restarts it if it crashes. Set *Prevent automatic sleeping when the display is off* (on a laptop, only while it's on power), or the remote dies when the Mac sleeps.
- **Or a Raspberry Pi:** the same code under a `systemd` service. Better if the Mac isn't always on.

**Verify:** after a reboot of the Mac (or Pi), the home-screen icon works without starting anything by hand.

## Gotchas

- **macOS Local Network permission:** on recent macOS, the app the server runs from (Terminal, iTerm, cmux…) has to be allowed under *System Settings → Privacy & Security → Local Network*. Without it, connections to the TV fail with "No route to host" even though the TV answers from the phone.
- **macOS firewall:** the first run may ask whether Python can accept incoming connections. Allow it, or the phone can't reach port 8000.
- **iPhone has no vibration API** in Safari, so there's no haptic feedback in the web version. It's a reason for the native app later.

## Security

- LAN only. The page has no login, so anyone on the Wi-Fi can use it, just as with SmartThings. Never forward port 8000 on the router.
- `token.txt` and `.env` are gitignored.

## Later

- **Expo or Swift app** speaking the same `/ws` protocol, so it needs no server changes. The server stays the bridge to the TV, unless the app talks to the TV directly (which needs native code for the TV's certificate).
- **App shortcuts** (Netflix, YouTube…) using IDs from `tv.app_list()`, launched with `ChannelEmitCommand.launch_app(...)`.
- **Text input** for search boxes.
- **Touchpad / long-press** with `SendRemoteKey.press` and `release` if click-repeat feels wrong.

## Open questions

- ~~TV model and year~~: Samsung The Serif 55", QN55LS01BAFXZC (2022, Tizen), on Wi-Fi. Found with `GET http://<tv>:8001/api/v2/`, which needs no pairing.
- ~~TV IP and MAC address~~: in `.env` (gitignored; the repo is public). The `/api/v2/` reply gives the MAC as `wifiMac`.
- ~~Host~~: this Mac for now.
- Phone: iPhone or Android (decides the later Expo or Swift path)
