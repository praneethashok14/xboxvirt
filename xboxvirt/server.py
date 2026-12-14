"""HTTPS + WebSocket server that turns phone messages into controller input."""

import asyncio
import json
import logging
from importlib import resources

from aiohttp import WSMsgType, web

from xboxvirt import __version__
from xboxvirt.protocol import PadState

log = logging.getLogger(__name__)

WEB_FILES = {
    "index.html": "text/html",
    "app.js": "text/javascript",
    "style.css": "text/css",
    "manifest.webmanifest": "application/manifest+json",
    "icon.svg": "image/svg+xml",
}

SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; connect-src 'self'; img-src 'self' data:; "
        "style-src 'self'; script-src 'self'; frame-ancestors 'none'"),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-cache",
}

AUTH_TIMEOUT = 10.0
MAX_MESSAGE = 4096


def _read_web(name):
    return resources.files("xboxvirt").joinpath("web", name).read_bytes()


class Host:
    """Owns the pad pool and the pairing guard; serves the phone page."""

    def __init__(self, pool, guard, loop_reader=True):
        self.pool = pool
        self.guard = guard
        self.loop_reader = loop_reader  # watch pad fds for rumble (off in tests)
        self.sockets = {}  # player -> websocket

    # ---- HTTP -------------------------------------------------------------

    def app(self):
        app = web.Application(client_max_size=MAX_MESSAGE)
        app.router.add_get("/", self.page)
        app.router.add_get("/ws", self.websocket)
        app.router.add_get("/{name}", self.static)
        app.on_shutdown.append(self._shutdown)
        return app

    async def page(self, request):
        return self._file("index.html")

    async def static(self, request):
        name = request.match_info["name"]
        if name not in WEB_FILES:
            raise web.HTTPNotFound()
        return self._file(name)

    def _file(self, name):
        body = _read_web(name)
        if name == "index.html":
            body = body.replace(b"{{VERSION}}", __version__.encode())
        return web.Response(body=body, content_type=WEB_FILES[name], headers=SECURITY_HEADERS)

    async def _shutdown(self, app):
        for ws in list(self.sockets.values()):
            await ws.close(code=1001, message=b"host stopped")
        self.pool.close_all()

    # ---- WebSocket ----------------------------------------------------------

    async def websocket(self, request):
        ip = request.remote or "?"
        ws = web.WebSocketResponse(heartbeat=5.0, max_msg_size=MAX_MESSAGE)
        await ws.prepare(request)

        player = pad = None
        try:
            hello = await asyncio.wait_for(ws.receive(), AUTH_TIMEOUT)
            msg = _parse(hello)
            if not msg or msg.get("t") != "hello":
                await _deny(ws, "Bad hello")
                return ws
            if self.guard.locked(ip):
                await _deny(ws, "Too many wrong codes. Wait a minute and try again.")
                return ws
            if not self.guard.check(ip, msg.get("token")):
                await _deny(ws, "Wrong pairing code")
                log.warning("rejected pairing from %s", ip)
                return ws

            client = str(msg.get("client", ""))[:64]
            try:
                player, pad = self.pool.claim(client, ws)
            except Exception as exc:
                await _deny(ws, str(exc))
                log.error("%s", exc)
                return ws
            if pad is None:
                await _deny(ws, "All %d player slots are in use" % self.pool.max_players)
                return ws

            old = self.sockets.get(player)
            if old is not None and old is not ws:
                await old.close(code=4000, message=b"replaced by a new connection")
            self.sockets[player] = ws
            pad.on_rumble = lambda s, w, ms, ws=ws: self._send_rumble(ws, s, w, ms)
            self._watch(pad)
            welcome = {"t": "welcome", "player": player, "version": __version__}
            if msg.get("token") != self.guard.token:
                # Paired with the short PIN: hand over the long-lived token so
                # the phone reconnects on its own next time.
                welcome["token"] = self.guard.token
            await ws.send_json(welcome)
            log.info("player %d connected from %s", player, ip)

            async for message in ws:
                msg = _parse(message)
                if msg is None:
                    if message.type in (WSMsgType.ERROR, WSMsgType.CLOSE):
                        break
                    continue
                kind = msg.get("t")
                if kind == "s":
                    pad.apply(PadState.from_message(msg))
                elif kind == "release":
                    pad.release_all()
                elif kind == "ping":
                    await ws.send_json({"t": "pong", "id": msg.get("id")})
        except asyncio.TimeoutError:
            await _deny(ws, "No hello received")
        finally:
            if player is not None and self.pool.owner_of(player) is ws:
                self._unwatch(pad)
                self.pool.release(player, ws)
                self.sockets.pop(player, None)
                log.info("player %d disconnected", player)
                asyncio.get_running_loop().call_later(self.pool.grace + 0.5, self.pool.reap)
        return ws

    # ---- rumble -------------------------------------------------------------

    def _watch(self, pad):
        if not self.loop_reader:
            return
        try:
            asyncio.get_running_loop().add_reader(pad.fileno(), pad.handle_ff_events)
        except (ValueError, OSError, NotImplementedError, AttributeError):
            pass

    def _unwatch(self, pad):
        if not self.loop_reader:
            return
        try:
            asyncio.get_running_loop().remove_reader(pad.fileno())
        except (ValueError, OSError, NotImplementedError, AttributeError):
            pass

    def _send_rumble(self, ws, strong, weak, ms):
        if ws.closed:
            return
        payload = {"t": "rumble", "strong": round(strong, 3), "weak": round(weak, 3), "ms": int(ms)}
        asyncio.ensure_future(_safe_send(ws, payload))


def _parse(message):
    if message.type != WSMsgType.TEXT or len(message.data) > MAX_MESSAGE:
        return None
    try:
        msg = json.loads(message.data)
    except ValueError:
        return None
    return msg if isinstance(msg, dict) else None


async def _deny(ws, reason):
    await _safe_send(ws, {"t": "denied", "reason": reason})
    await ws.close(code=4001, message=reason.encode()[:120])


async def _safe_send(ws, payload):
    try:
        await ws.send_json(payload)
    except (ConnectionError, RuntimeError):
        pass
