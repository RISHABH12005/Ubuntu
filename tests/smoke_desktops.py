"""Run inside the built Ubuntu image as the vscode user."""
import asyncio
import base64
import re
import os
import signal
import subprocess
import tempfile
import time
import shlex
from pathlib import Path
from aiohttp import ClientSession, ClientTimeout, WSMsgType

BASE = "http://127.0.0.1:6080"
AUTH = {"Authorization": "Basic " + base64.b64encode(b"test:smoke-test-only").decode()}

def native_terminal_test(desktop):
    """Open the native terminal in CI's disposable desktop and verify real input."""
    env = os.environ.copy()
    home = Path.home()
    env.update(DISPLAY=":1",
               XAUTHORITY=str(home / ".local/state/ubuntu-desktop/Xauthority"),
               XDG_RUNTIME_DIR=str(home / ".local/state/ubuntu-desktop/runtime"))
    for key in ("DBUS_SESSION_BUS_ADDRESS", "SESSION_MANAGER", "WAYLAND_DISPLAY"):
        env.pop(key, None)
    commands = {
        "kde": (["konsole", "--separate"], "konsole"),
        "gnome": (["gnome-terminal", "--wait"], "gnome-terminal"),
        "xfce": (["xfce4-terminal", "--disable-server"], "xfce4-terminal"),
    }
    command, window_class = commands[desktop]
    def windows():
        result = subprocess.run(["xdotool", "search", "--onlyvisible", "--class", window_class],
                                capture_output=True, text=True, env=env, timeout=5)
        return set(result.stdout.split())
    before = windows()
    start = time.monotonic()
    process = subprocess.Popen(["dbus-run-session", "--", *command], env=env,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               start_new_session=True)
    try:
        deadline = start + 25
        window = None
        while time.monotonic() < deadline:
            fresh = windows() - before
            if fresh:
                window = next(iter(fresh))
                break
            time.sleep(.25)
        assert window, f"{desktop}: native terminal window did not open"
        launch_ms = round((time.monotonic() - start) * 1000)
        subprocess.run(["xdotool", "windowactivate", "--sync", window], env=env, check=True, timeout=8)
        with tempfile.TemporaryDirectory() as temp:
            marker = Path(temp) / "input-ok"
            time.sleep(1)
            start_input = time.monotonic()
            subprocess.run(["xdotool", "type", "--clearmodifiers",
                            "printf OK > " + shlex.quote(str(marker))], env=env, check=True, timeout=8)
            subprocess.run(["xdotool", "key", "Return"], env=env, check=True, timeout=8)
            deadline = time.monotonic() + 8
            while not marker.exists() and time.monotonic() < deadline:
                time.sleep(.1)
            assert marker.exists() and marker.read_text() == "OK", f"{desktop}: terminal input did not execute"
            input_ms = round((time.monotonic() - start_input) * 1000)
        print(f"{desktop}: native terminal opened in {launch_ms} ms, input completed in {input_ms} ms", flush=True)
    finally:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()


async def main():
    release = dict(line.split('=', 1) for line in Path('/etc/os-release').read_text().splitlines() if '=' in line and not line.startswith('#'))
    release = {key: value.strip('"') for key, value in release.items()}
    assert (release['ID'], release['VERSION_ID'], release['VERSION_CODENAME']) == ('ubuntu', '24.04', 'noble'), release
    async with ClientSession(headers=AUTH, timeout=ClientTimeout(total=120)) as client:
        async with client.get(BASE + "/") as response:
            response.raise_for_status()
            text = await response.text()
            token = re.search(r"const csrf='([^']+)'", text)[1]
            assert "24.04 LTS" in text
        async with client.get(BASE + "/novnc/core/rfb.js") as response:
            response.raise_for_status()
        for desktop in ("xfce", "kde", "gnome"):
            async with client.post(BASE + "/api/launch/" + desktop, headers={"X-Desktop-CSRF": token}) as response:
                assert response.status == 200, (desktop, await response.text())
            async with client.ws_connect(BASE + "/ws", params={"desktop": desktop, "token": token}, protocols=("binary",)) as ws:
                hello = await ws.receive(timeout=10)
                assert hello.type == WSMsgType.BINARY and hello.data.startswith(b"RFB "), (desktop, hello)
            await asyncio.sleep(8)
            async with client.get(BASE + "/api/status") as response:
                assert (await response.json())["desktop"] == desktop, f"{desktop}: desktop exited after connection"
            print(desktop, "window manager and VNC handshake OK", flush=True)
            await asyncio.to_thread(native_terminal_test, desktop)


asyncio.run(main())
