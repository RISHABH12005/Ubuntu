"""Local authenticated desktop selector and binary WebSocket/RFB relay."""
import asyncio
import base64
import os
from pathlib import Path
import re
import secrets
import signal
import string
import stat
import subprocess
import sys
import time
from urllib.parse import urlsplit
from aiohttp import web, WSMsgType

ROOT = Path(__file__).resolve().parent
STATE = Path.home() / ".local/state/ubuntu-desktop"
DESKTOPS = {"kde": "KDE Plasma", "gnome": "GNOME", "xfce": "Xfce"}
CSRF = secrets.token_urlsafe(32)
COOKIE = secrets.token_urlsafe(32)
VNC_PORT = 5901


def short_code():
    alphabet = string.ascii_letters + string.digits
    while True:
        code = ''.join(secrets.choice(alphabet) for _ in range(6))
        if any(c.isupper() for c in code) and any(c.islower() for c in code) and any(c.isdigit() for c in code):
            return code


def credentials():
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    if STATE.is_symlink():
        raise ValueError("Desktop state directory must not be a symbolic link")
    path = Path.home() / ".vnc/websockify-auth"
    path.parent.mkdir(mode=0o700, exist_ok=True)
    if path.parent.is_symlink():
        raise ValueError("VNC config directory must not be a symbolic link")
    user, password = os.getenv("NOVNC_USERNAME"), os.getenv("NOVNC_PASSWORD")
    if user is not None or password is not None:
        if not user or not password or ":" in user or any(c in user + password for c in "\r\n"):
            raise ValueError("Set both valid NOVNC_USERNAME and NOVNC_PASSWORD secrets")
        value = f"{user}:{password}"
    elif path.exists() or path.is_symlink():
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd) as file:
            info = os.fstat(file.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_nlink != 1 or info.st_mode & 0o077):
                raise ValueError("Desktop credentials must be a private regular file")
            value = file.read(4096).strip()
        if ":" not in value or any(c in value for c in "\r\n"):
            raise ValueError("Invalid desktop credential file")
    else:
        value = short_code() + ":" + short_code()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
            raise ValueError("Desktop credentials must be a private regular file")
        os.fchmod(file.fileno(), 0o600)
        os.ftruncate(file.fileno(), 0)
        file.write(value + "\n")
    return "Basic " + base64.b64encode(value.encode()).decode()


def gui_environment(source):
    """Pass normal session settings, not inherited service/API credentials."""
    denied = {"DBUS_SESSION_BUS_ADDRESS", "SESSION_MANAGER", "WAYLAND_DISPLAY",
              "NOVNC_USERNAME", "NOVNC_PASSWORD", "GH_TOKEN", "GITHUB_TOKEN",
              "GITHUB_PAT", "AUTHORIZATION", "SSH_AUTH_SOCK"}
    suffixes = ("_TOKEN", "_SECRET", "_PASSWORD", "_API_KEY", "_PRIVATE_KEY")
    return {key: value for key, value in source.items()
            if key.upper() not in denied and not key.upper().endswith(suffixes)}


def allowed_hosts(request):
    hosts = {request.host.lower()}
    codespace = os.getenv("CODESPACE_NAME")
    domain = os.getenv("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN", "app.github.dev")
    if codespace:
        hosts.add(f"{codespace}-6080.{domain}".lower())
    return {host for host in hosts if re.fullmatch(r"[a-z0-9.-]+(?::[0-9]+)?", host)}


def same_origin(request):
    origin = request.headers.get("Origin")
    if not origin:
        # Non-browser clients still require the normal authentication and CSRF token.
        return True
    try:
        url = urlsplit(origin)
        return (url.scheme in {"http", "https"} and not url.username and not url.password
                and not url.path and not url.query and not url.fragment
                and url.netloc.lower() in allowed_hosts(request))
    except ValueError:
        return False


class BlankDesktopError(RuntimeError):
    """A running desktop has no visible frame; never discard its apps implicitly."""


class FrameStartupError(RuntimeError):
    """A new, unconnected desktop failed to render."""


# Inspect only a color-range boolean locally; never write or transmit pixels.
FRAME_PROBE = """import os
from PIL import ImageGrab
try:
    extrema = ImageGrab.grab(xdisplay=os.environ['DISPLAY']).convert('RGB').getextrema()
    print(int(any(hi - lo > 2 for lo, hi in extrema)))
except (OSError, RuntimeError):
    print('unknown')
"""


async def visible_frame(env):
    child = await asyncio.create_subprocess_exec(
        sys.executable, "-c", FRAME_PROBE, env=env,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        output, _ = await asyncio.wait_for(child.communicate(), timeout=4)
    except asyncio.TimeoutError:
        if child.returncode is None:
            child.kill()
        await child.wait()
        return None
    if child.returncode or output.strip() not in (b"0", b"1"):
        return None
    return output.strip() == b"1"


class Session:
    def __init__(self):
        self.lock = asyncio.Lock()
        self.desktop = None
        self.processes = []

    def active(self):
        return bool(self.processes) and all(p.poll() is None for p in self.processes)

    async def stop(self):
        for proc in reversed(self.processes):
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        async def wait_owned_process(proc):
            try:
                await asyncio.to_thread(proc.wait, timeout=5)
            except subprocess.TimeoutExpired:
                # Only the process group started by this portal is eligible.
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                await asyncio.to_thread(proc.wait)

        # Desktop and X11 are terminating in parallel already. Wait for both,
        # rather than adding a separate grace period for each process.
        await asyncio.gather(*(wait_owned_process(proc) for proc in self.processes))
        self.processes.clear()
        self.desktop = None

    def display_environment(self):
        env = gui_environment(os.environ)
        env.update(DISPLAY=":1", XAUTHORITY=str(STATE / "Xauthority"),
                   XDG_RUNTIME_DIR=str(STATE / "runtime"))
        return env

    async def start(self, desktop, *, restart=False):
        async with self.lock:
            if restart and (self.desktop != desktop or not self.active()):
                raise RuntimeError("The requested desktop is no longer running")
            if self.desktop == desktop and self.active() and not restart:
                # A blank app or a screen lock can also look black. Preserve
                # the running session, and offer the user explicit recovery.
                if await visible_frame(self.display_environment()) is not True:
                    raise BlankDesktopError("Existing desktop appears blank")
                return
            # A new desktop has no connected user's work: one bounded retry
            # on a failed render is safe. Existing sessions are never retried
            # destructively on a normal reconnect.
            for attempt in range(2):
                try:
                    await self._start_once(desktop)
                    return
                except FrameStartupError:
                    if attempt:
                        raise
                    print(f"Desktop {desktop} did not render; retrying new launch once", flush=True)

    async def _start_once(self, desktop):
        switch_started = time.monotonic()
        await self.stop()
        stopped_at = time.monotonic()
        env = self.display_environment()
        runtime = STATE / "runtime"
        runtime.mkdir(mode=0o700, exist_ok=True)
        if runtime.is_symlink():
            raise RuntimeError("Desktop runtime path must not be a symbolic link")
        auth = STATE / "Xauthority"
        fd = os.open(auth, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
                raise RuntimeError("Xauthority must be a private regular file")
            os.fchmod(fd, 0o600)
        finally:
            os.close(fd)
        env.update(DISPLAY=":1", XAUTHORITY=str(auth), XDG_RUNTIME_DIR=str(runtime))
        # Never remove X locks or kill processes owned by other applications.
        try:
            subprocess.run(["xauth", "-f", str(auth), "add", ":1", ".", secrets.token_hex(16)], check=True, env=env)
            with (STATE / "vnc.log").open("w") as log:
                self.processes.append(subprocess.Popen([
                    "Xtigervnc", ":1", "-localhost", "yes", "-SecurityTypes", "None",
                    "-geometry", "1440x900", "-depth", "24", "-AlwaysShared", "-nolisten", "tcp",
                    "-rfbport", str(VNC_PORT), "-auth", str(auth)
                ], env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True))
            for _ in range(80):
                if not self.active():
                    raise RuntimeError("VNC server exited; see vnc.log")
                check = await asyncio.create_subprocess_exec("xdpyinfo", env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if await check.wait() == 0:
                    break
                await asyncio.sleep(.25)
            else:
                raise RuntimeError("X11 startup timed out; see vnc.log")
            with (STATE / "session.log").open("w") as log:
                self.processes.append(subprocess.Popen(["/usr/local/bin/desktop-session", desktop], env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True))
            # Readiness is based on a real EWMH manager plus the native
            # shell/panel processes, not an arbitrary five-second delay.
            # Require a stable ready interval to avoid a premature viewer.
            native_shells = {
                "kde": ("plasmashell",),
                "gnome": ("gnome-shell",),
                "xfce": ("xfce4-panel", "xfdesktop"),
            }[desktop]
            ready_since = None
            ready_wm = None
            frame_wait_since = None

            async def shell_exists(name):
                check = await asyncio.create_subprocess_exec(
                    "pgrep", "-u", str(os.getuid()), "-x", name,
                    stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
                )
                return await check.wait() == 0

            for _ in range(120):
                if not self.active():
                    raise RuntimeError("Desktop exited; see session.log")
                check = await asyncio.create_subprocess_exec("xprop", "-root", "_NET_SUPPORTING_WM_CHECK", env=env, stdout=asyncio.subprocess.PIPE, stderr=subprocess.DEVNULL)
                output, _ = await check.communicate()
                match = re.search(rb"window id # (0x[0-9a-f]+)", output)
                wm = int(match.group(1), 16) if match else 0
                if wm and all(await asyncio.gather(*(shell_exists(name) for name in native_shells))):
                    now = time.monotonic()
                    if frame_wait_since is None:
                        frame_wait_since = now
                    if await visible_frame(env) is True:
                        if ready_since is None or ready_wm != wm:
                            ready_since, ready_wm = now, wm
                        elif now - ready_since >= 1.0:
                            break
                    else:
                        ready_since, ready_wm = None, None
                        if now - frame_wait_since >= 12.0:
                            raise FrameStartupError("Native shell did not render a visible frame")
                else:
                    ready_since, ready_wm, frame_wait_since = None, None, None
                await asyncio.sleep(.5)
            else:
                raise RuntimeError("Native desktop shell startup timed out; see session.log")
            self.desktop = desktop
            finished = time.monotonic()
            print(
                f"Desktop {desktop} ready: previous GUI stopped in {round((stopped_at-switch_started)*1000)} ms, "
                f"native startup {round((finished-stopped_at)*1000)} ms, "
                f"total {round((finished-switch_started)*1000)} ms",
                flush=True,
            )
        except BaseException:
            await self.stop()
            raise

def make_app(session, expected_auth, novnc_dir=ROOT / "novnc"):
    @web.middleware
    async def auth(request, handler):
        if request.path == "/healthz":
            return await handler(request)
        header = request.headers.get("Authorization", "")
        cookie = request.cookies.get("desktop_auth", "")
        if not (secrets.compare_digest(header.encode(), expected_auth.encode()) or secrets.compare_digest(cookie.encode(), COOKIE.encode())):
            return web.Response(status=401, headers={"WWW-Authenticate": 'Basic realm="Ubuntu Desktop"', "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer"}, text="Desktop authentication required.")
        try:
            response = await handler(request)
        except web.HTTPException as error:
            error.headers["Cache-Control"] = "no-store"
            error.headers["X-Content-Type-Options"] = "nosniff"
            error.headers["X-Frame-Options"] = "DENY"
            error.headers["Referrer-Policy"] = "no-referrer"
            raise
        if not response.prepared:
            response.headers["Cache-Control"] = "no-store"
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["Referrer-Policy"] = "no-referrer"
            response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
            if request.path == "/":
                response.set_cookie("desktop_auth", COOKIE, httponly=True, secure=bool(os.getenv("CODESPACE_NAME")), samesite="Strict")
        return response

    async def index(request):
        nonce = secrets.token_urlsafe(24)
        hosts = allowed_hosts(request)
        websocket_sources = " ".join(f"{scheme}://{host}" for host in sorted(hosts)
                                     for scheme in ("ws", "wss"))
        policy = (f"default-src 'self'; script-src 'self' 'nonce-{nonce}'; "
                  "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
                  f"connect-src 'self' {websocket_sources}; "
                  "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
        page = (ROOT / "portal.html").read_text().replace("__CSRF__", CSRF).replace("__NONCE__", nonce)
        return web.Response(text=page, content_type="text/html", headers={"Content-Security-Policy": policy})

    async def health(request):
        return web.Response(text="ok")

    async def status(request):
        return web.json_response({"desktop": session.desktop if session.active() else None})

    async def launch(request):
        if not same_origin(request) or not secrets.compare_digest(request.headers.get("X-Desktop-CSRF", ""), CSRF):
            raise web.HTTPForbidden()
        desktop = request.match_info["desktop"]
        if desktop not in DESKTOPS:
            raise web.HTTPNotFound()
        try:
            if request.query.get("restart") == "1":
                await session.start(desktop, restart=True)
            else:
                await session.start(desktop)
        except BlankDesktopError:
            return web.json_response({"desktop": desktop, "warning": "Desktop appears blank. Try waking it, or restart after saving open work."})
        except Exception as error:
            print("Desktop launch failed:", type(error).__name__, flush=True)
            return web.json_response({"error": "Desktop launch failed. See the Codespaces terminal logs."}, status=503)
        return web.json_response({"desktop": desktop})

    async def websocket(request):
        if not same_origin(request) or not secrets.compare_digest(request.query.get("token", ""), CSRF):
            raise web.HTTPForbidden()
        if not session.active() or request.query.get("desktop") != session.desktop:
            raise web.HTTPConflict()
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", VNC_PORT)
        except OSError:
            raise web.HTTPServiceUnavailable()
        ws = web.WebSocketResponse(protocols=("binary",), max_msg_size=16 * 1024 * 1024, heartbeat=30)
        try:
            await ws.prepare(request)
            async def downstream():
                while data := await reader.read(65536):
                    await ws.send_bytes(data)
            async def upstream():
                async for msg in ws:
                    if msg.type != WSMsgType.BINARY:
                        break
                    writer.write(msg.data)
                    await writer.drain()
            tasks = [asyncio.create_task(downstream()), asyncio.create_task(upstream())]
            try:
                await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
        finally:
            writer.close()
            await writer.wait_closed()
            await ws.close()
        return ws

    async def cleanup(app):
        await session.stop()

    app = web.Application(middlewares=[auth], client_max_size=4096)
    app.router.add_get("/", index)
    app.router.add_get("/healthz", health)
    app.router.add_get("/api/status", status)
    app.router.add_post("/api/launch/{desktop}", launch)
    app.router.add_get("/ws", websocket)
    app.router.add_static("/novnc/", novnc_dir)
    app.on_cleanup.append(cleanup)
    return app


if __name__ == "__main__":
    os.umask(0o077)
    web.run_app(make_app(Session(), credentials()), host="127.0.0.1", port=6080, access_log=None)
