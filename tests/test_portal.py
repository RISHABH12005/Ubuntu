"""Portal routing, authentication, and actual binary WebSocket relay."""
import asyncio
import base64
import importlib.util
import os
from unittest.mock import AsyncMock, Mock, patch
from pathlib import Path
import tempfile
import unittest

from aiohttp import WSMsgType
from aiohttp.test_utils import TestClient, TestServer

path = Path(__file__).resolve().parents[1] / ".devcontainer/desktop-portal.py"
spec = importlib.util.spec_from_file_location("portal", path)
portal = importlib.util.module_from_spec(spec)
spec.loader.exec_module(portal)


class CredentialTests(unittest.TestCase):
    def test_new_homes_unique_and_restart_stable(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            values = []
            for home in (a, b):
                with patch.dict(os.environ, {"HOME": home}, clear=True), patch.object(portal, "STATE", Path(home) / "state"):
                    first = portal.credentials()
                    self.assertEqual(first, portal.credentials())
                    path = Path(home) / ".vnc/websockify-auth"
                    self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                    name, password = path.read_text().strip().split(":", 1)
                    for code in (name, password):
                        self.assertRegex(code, r"^[A-Za-z0-9]{6}$")
                        self.assertTrue(any(c.isupper() for c in code))
                        self.assertTrue(any(c.islower() for c in code))
                        self.assertTrue(any(c.isdigit() for c in code))
                    values.append((name, password))
            self.assertNotEqual(values[0][0], values[1][0])
            self.assertNotEqual(values[0][1], values[1][1])

    def test_explicit_user_credentials_preserved(self):
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, {"HOME": home, "NOVNC_USERNAME": "demo", "NOVNC_PASSWORD": "demo-only"}, clear=True), patch.object(portal, "STATE", Path(home) / "state"):
            self.assertEqual(portal.credentials(), "Basic " + base64.b64encode(b"demo:demo-only").decode())


class SecurityTests(unittest.TestCase):
    def test_gui_environment_excludes_service_and_api_secrets(self):
        env = {"HOME": "/home/vscode", "DISPLAY": ":1", "NOVNC_PASSWORD": "example",
               "GITHUB_TOKEN": "example", "OPENAI_API_KEY": "example", "APP_SECRET": "example",
               "SSH_AUTH_SOCK": "/tmp/agent", "LANG": "C.UTF-8"}
        self.assertEqual(portal.gui_environment(env), {"HOME": "/home/vscode", "DISPLAY": ":1", "LANG": "C.UTF-8"})

    def test_credentials_symlink_rejected_without_reading_target(self):
        with tempfile.TemporaryDirectory() as home:
            path = Path(home) / ".vnc/websockify-auth"
            path.parent.mkdir()
            target = Path(home) / "sentinel"
            target.write_text("do-not-read-or-write")
            path.symlink_to(target)
            with patch.dict(os.environ, {"HOME": home}, clear=True), patch.object(portal, "STATE", Path(home) / "state"):
                with self.assertRaises(OSError):
                    portal.credentials()
            self.assertEqual(target.read_text(), "do-not-read-or-write")


class RenderReadinessTests(unittest.IsolatedAsyncioTestCase):
    async def test_blank_reconnect_does_not_restart_or_stop_existing_session(self):
        session = portal.Session()
        session.desktop = "gnome"
        session.processes = [Mock(poll=Mock(return_value=None))]
        with patch.object(portal, "visible_frame", AsyncMock(return_value=False)), \
             patch.object(session, "_start_once", AsyncMock()) as start:
            with self.assertRaises(portal.BlankDesktopError):
                await session.start("gnome")
            start.assert_not_awaited()
            self.assertEqual(session.desktop, "gnome")

    async def test_healthy_reconnect_and_confirmed_restart(self):
        session = portal.Session()
        session.desktop = "gnome"
        session.processes = [Mock(poll=Mock(return_value=None))]
        with patch.object(portal, "visible_frame", AsyncMock(return_value=True)), \
             patch.object(session, "_start_once", AsyncMock()) as start:
            await session.start("gnome")
            start.assert_not_awaited()
            await session.start("gnome", restart=True)
            start.assert_awaited_once_with("gnome")
            with self.assertRaises(RuntimeError):
                await session.start("kde", restart=True)

    async def test_new_blank_start_retries_once_then_reports_failure(self):
        session = portal.Session()
        with patch.object(session, "_start_once", AsyncMock(side_effect=portal.FrameStartupError())) as start:
            with self.assertRaises(portal.FrameStartupError):
                await session.start("gnome")
            self.assertEqual(start.await_count, 2)


class FakeSession:
    desktop = None

    def active(self):
        return self.desktop is not None

    async def start(self, desktop, *, restart=False):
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
        self.assertNotIn("__NONCE__", page)
        self.assertIn("script-src 'self' 'nonce-", response.headers["Content-Security-Policy"])
        self.assertIn("frame-ancestors 'none'", response.headers["Content-Security-Policy"])
        self.assertEqual(response.headers["Referrer-Policy"], "no-referrer")
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertTrue(response.cookies["desktop_auth"]["httponly"])
        self.assertEqual(response.cookies["desktop_auth"]["samesite"], "Strict")
        self.assertIn('id="hide-bar"', page)
        self.assertIn('id="reveal"', page)

    async def test_no_unauthenticated_portal_metadata_or_relay(self):
        self.assertEqual((await self.client.get("/api/status")).status, 401)
        self.assertEqual((await self.client.post("/api/launch/gnome",
            headers={"X-Desktop-CSRF": portal.CSRF})).status, 401)
        self.assertEqual((await self.client.get(f"/ws?desktop=gnome&token={portal.CSRF}")).status, 401)
        health = await self.client.get("/healthz")
        self.assertEqual(await health.text(), "ok")
        response = await self.client.get("/", headers=self.auth)
        page = await response.text()
        self.assertNotIn(self.auth["Authorization"], page)
        self.assertNotIn("user:secret", page)

    async def test_all_desktop_choices_and_csrf(self):
        self.assertEqual((await self.client.post("/api/launch/kde", headers=self.auth)).status, 403)
        headers = dict(self.auth, **{"X-Desktop-CSRF": portal.CSRF})
        self.assertEqual((await self.client.post("/api/launch/other", headers=headers)).status, 404)
        for desktop in portal.DESKTOPS:
            response = await self.client.post(f"/api/launch/{desktop}", headers=headers)
            self.assertEqual(await response.json(), {"desktop": desktop})
            response = await self.client.get("/api/status", headers=self.auth)
            self.assertEqual(await response.json(), {"desktop": desktop})

    async def test_blank_warning_preserves_session_and_restart_requires_csrf(self):
        self.session.desktop = "gnome"
        headers = dict(self.auth, **{"X-Desktop-CSRF": portal.CSRF})
        with patch.object(self.session, "start", AsyncMock(side_effect=portal.BlankDesktopError())) as start:
            response = await self.client.post("/api/launch/gnome", headers=headers)
            self.assertEqual(response.status, 200)
            self.assertIn("warning", await response.json())
            start.assert_awaited_once_with("gnome")
        self.assertEqual(self.session.desktop, "gnome")
        self.assertEqual((await self.client.post("/api/launch/gnome?restart=1", headers=self.auth)).status, 403)
        with patch.object(self.session, "start", AsyncMock()) as start:
            response = await self.client.post("/api/launch/gnome?restart=1", headers=headers)
            self.assertEqual(response.status, 200)
            start.assert_awaited_once_with("gnome", restart=True)

    async def test_cross_origin_launch_and_websocket_rejected(self):
        headers = dict(self.auth, **{"X-Desktop-CSRF": portal.CSRF, "Origin": "https://unrelated.invalid"})
        self.assertEqual((await self.client.post("/api/launch/kde", headers=headers)).status, 403)
        self.assertIsNone(self.session.desktop)
        self.session.desktop = "xfce"
        response = await self.client.get(f"/ws?desktop=xfce&token={portal.CSRF}", headers=headers)
        self.assertEqual(response.status, 403)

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
