"""Run inside the built Ubuntu image as the vscode user."""
import asyncio
import base64
import re
from pathlib import Path
from aiohttp import ClientSession, ClientTimeout, WSMsgType

BASE = "http://127.0.0.1:6080"
AUTH = {"Authorization": "Basic " + base64.b64encode(b"test:smoke-test-only").decode()}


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


asyncio.run(main())
