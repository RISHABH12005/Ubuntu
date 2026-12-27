"""Portal routing, authentication, and actual binary WebSocket relay."""
import asyncio
import base64
import importlib.util
from pathlib import Path
import tempfile
import unittest

from aiohttp import WSMsgType
from aiohttp.test_utils import TestClient, TestServer

path = Path(__file__).resolve().parents[1] / ".devcontainer/desktop-portal.py"
spec = importlib.util.spec_from_file_location("portal", path)
portal = importlib.util.module_from_spec(spec)
spec.loader.exec_module(portal)


class FakeSession:
    desktop = None

    def active(self):
        return self.desktop is not None

    async def start(self, desktop):
        self.desktop = desktop

    async def stop(self):
        self.desktop = None


class PortalTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.session = FakeSession()
        self.auth = {"Authorization": "Basic " + base64.b64encode(b"user:secret").decode()}
        self.client = TestClient(TestServer(portal.make_app(self.session, self.auth["Authorization"], self.temp.name)))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    async def test_auth_and_selector(self):
        self.assertEqual((await self.client.get("/")).status, 401)
        self.assertEqual((await self.client.get("/?desktop=gnome")).status, 401)
        self.assertEqual((await self.client.get("/healthz")).status, 200)
        response = await self.client.get("/", headers=self.auth)
        self.assertEqual(response.status, 200)
        page = await response.text()
        for name in ("KDE Plasma", "GNOME", "Xfce", "24.04 LTS"):
            self.assertIn(name, page)
        self.assertNotIn("__CSRF__", page)

    async def test_all_desktop_choices_and_csrf(self):
        self.assertEqual((await self.client.post("/api/launch/kde", headers=self.auth)).status, 403)
        headers = dict(self.auth, **{"X-Desktop-CSRF": portal.CSRF})
        self.assertEqual((await self.client.post("/api/launch/other", headers=headers)).status, 404)
        for desktop in portal.DESKTOPS:
            response = await self.client.post(f"/api/launch/{desktop}", headers=headers)
            self.assertEqual(await response.json(), {"desktop": desktop})
            response = await self.client.get("/api/status", headers=self.auth)
            self.assertEqual(await response.json(), {"desktop": desktop})

    async def test_websocket_binary_relay(self):
        async def fake_vnc(reader, writer):
            try:
                writer.write(b"RFB 003.008\n")
                await writer.drain()
                data = await reader.readexactly(4)
                writer.write(data)
                await writer.drain()
            finally:
                writer.close()
                await writer.wait_closed()

        server = await asyncio.start_server(fake_vnc, "127.0.0.1", 0)
        previous = portal.VNC_PORT
        portal.VNC_PORT = server.sockets[0].getsockname()[1]
        self.session.desktop = "xfce"
        try:
            async with self.client.ws_connect(f"/ws?desktop=xfce&token={portal.CSRF}", headers=self.auth, protocols=("binary",)) as ws:
                hello = await ws.receive(timeout=3)
                self.assertEqual(hello.type, WSMsgType.BINARY)
                self.assertEqual(hello.data, b"RFB 003.008\n")
                await ws.send_bytes(b"test")
                self.assertEqual((await ws.receive(timeout=3)).data, b"test")
        finally:
            portal.VNC_PORT = previous
            server.close()
            await server.wait_closed()


if __name__ == "__main__":
    unittest.main()
