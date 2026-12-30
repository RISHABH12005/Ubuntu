"""Run inside the built Ubuntu image as the vscode user."""
import asyncio
import ast
import xml.etree.ElementTree as ET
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


def native_application_test(desktop):
    """Exercise real native file manager, Settings and editor in a disposable session."""
    home = Path.home()
    env = os.environ.copy()
    env.update(DISPLAY=":1",
               XAUTHORITY=str(home / ".local/state/ubuntu-desktop/Xauthority"),
               XDG_RUNTIME_DIR=str(home / ".local/state/ubuntu-desktop/runtime"),
               XDG_CURRENT_DESKTOP={"kde": "KDE", "gnome": "ubuntu:GNOME", "xfce": "XFCE"}[desktop],
               XDG_SESSION_TYPE="x11")
    for key in ("DBUS_SESSION_BUS_ADDRESS", "SESSION_MANAGER", "WAYLAND_DISPLAY"):
        env.pop(key, None)
    applications = {
        "kde": (("files", ["dolphin"], "dolphin"),
                ("settings", ["systemsettings"], "systemsettings|systemsettings5"),
                ("editor", ["kate"], "kate")),
        "gnome": (("files", ["nautilus", "--new-window"], "nautilus|org.gnome.Nautilus"),
                  ("settings", ["gnome-control-center"], "gnome-control-center|org.gnome.Settings"),
                  ("editor", ["gnome-text-editor"], "gnome-text-editor|org.gnome.TextEditor")),
        "xfce": (("files", ["thunar"], "thunar"),
                 ("settings", ["xfce4-settings-manager"], "xfce4-settings-manager|Xfce4-settings-manager"),
                 ("editor", ["mousepad"], "mousepad|Mousepad")),
    }
    def xdo(*args):
        return subprocess.run(["xdotool", *args], env=env, capture_output=True, text=True, timeout=8)
    def windows(cls):
        # Only use actual WM-managed top-level clients, not a splash, child
        # widget, or transient matching the application class.
        found = set(xdo("search", "--onlyvisible", "--class", cls).stdout.split())
        managed = subprocess.run(
            ["xprop", "-root", "_NET_CLIENT_LIST"], env=env,
            capture_output=True, text=True, timeout=5, check=True,
        )
        clients = {str(int(value, 16)) for value in re.findall(r"0x[0-9a-fA-F]+", managed.stdout)}
        return found & clients

    def active_candidate(cls, before):
        active = xdo("getactivewindow").stdout.strip()
        # Some apps map a second top-level client after their initial window.
        # Accept only a newly opened, WM-managed client of the expected app.
        return active if active in (windows(cls) - before) else None

    def focus(window, role, cls, before):
        active = active_candidate(cls, before)
        if active:
            return active
        # GNOME can delay or refuse an EWMH activation request. Try normal
        # activation, then a real click on the raised, disposable app window.
        xdo("windowactivate", window).check_returncode()
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            active = active_candidate(cls, before)
            if active:
                return active
            time.sleep(.15)
        xdo("windowraise", window).check_returncode()
        xdo("mousemove", "--window", window, "80", "80", "click", "1").check_returncode()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            active = active_candidate(cls, before)
            if active:
                return active
            time.sleep(.15)
        active = xdo("getactivewindow").stdout.strip()
        title = xdo("getwindowname", active).stdout.strip() if active else ""
        raise AssertionError(
            f"{desktop}: {role} could not focus {window}; "
            f"active={active!r}, title={title!r}, candidates={sorted(windows(cls) - before)}"
        )
    with tempfile.TemporaryDirectory(prefix="desktop-ui-") as temp:
        root = Path(temp)
        nested = root / "nested-folder"
        nested.mkdir()
        fixture = root / "sample.txt"
        fixture.write_text("before")
        for role, command, cls in applications[desktop]:
            before = windows(cls)
            args = command + ([temp] if role=="files" else [str(fixture)] if role=="editor" else [])
            start = time.monotonic()
            process = subprocess.Popen(["dbus-run-session", "--", *args], env=env,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            window = None
            try:
                deadline = start + 35
                while time.monotonic() < deadline:
                    fresh = windows(cls) - before
                    if fresh:
                        time.sleep(.75)
                        fresh = windows(cls) - before
                        if fresh:
                            window = active_candidate(cls, before) or sorted(fresh)[0]
                            break
                    time.sleep(.25)
                assert window, f"{desktop}: {role} native window did not open"
                window = focus(window, role, cls, before)
                print(f"{desktop}: {role} focused client {window}", flush=True)
                xdo("windowsize", window, "800", "560").check_returncode()
                xdo("windowmove", window, "40", "70").check_returncode()
                time.sleep(.6)
                shape = dict(line.split("=", 1) for line in xdo("getwindowgeometry", "--shell", window).stdout.splitlines() if "=" in line)
                assert int(shape.get("WIDTH",0))>=240 and int(shape.get("HEIGHT",0))>=180, (desktop, role, shape)
                if role == "files":
                    xdo("key", "ctrl+l").check_returncode()
                    time.sleep(.25)
                    xdo("key", "ctrl+a").check_returncode()
                    xdo("type", "--clearmodifiers", str(nested)).check_returncode()
                    xdo("key", "Return").check_returncode()
                    # Nautilus window titles can lag or represent the active tab differently.
                    # Prove the location through a real file-manager action in the disposable tree.
                    deadline = time.monotonic()+5
                    while "nested-folder" not in xdo("getwindowname", window).stdout and time.monotonic()<deadline:
                        time.sleep(.25)
                    # Moving from the editable location bar to the file pane is
                    # essential in Dolphin; shortcuts typed while the address
                    # editor holds focus can be consumed there.
                    window = focus(window, role, cls, before)
                    xdo("key", "--clearmodifiers", "Escape").check_returncode()
                    xdo("mousemove", "--window", window, "450", "300", "click", "1").check_returncode()
                    time.sleep(.5)
                    xdo("key", "--clearmodifiers", "ctrl+shift+n").check_returncode()
                    # Wait for the native dialog (GNOME may use an in-window
                    # popover, so it need not have a distinct X11 window).
                    deadline = time.monotonic()+4
                    active = window
                    while time.monotonic() < deadline:
                        active = xdo("getactivewindow").stdout.strip() or window
                        if active != window:
                            break
                        time.sleep(.25)
                    dialog_title = xdo("getwindowname", active).stdout.strip()
                    if desktop == "kde" and active == window:
                        # Dolphin's file-pane shortcut may not be registered in
                        # this minimal desktop session. Use its native File >
                        # Create New > Folder menu, with a real on-disk assertion.
                        xdo("key", "--clearmodifiers", "ctrl+m").check_returncode()
                        time.sleep(.3)
                        xdo("key", "--clearmodifiers", "alt+f").check_returncode()
                        time.sleep(.25)
                        xdo("key", "Home", "Right", "Home", "Return").check_returncode()
                        deadline = time.monotonic()+5
                        while time.monotonic() < deadline:
                            active = xdo("getactivewindow").stdout.strip() or window
                            if active != window:
                                break
                            time.sleep(.2)
                        dialog_title = xdo("getwindowname", active).stdout.strip()
                        print(f"{desktop}: native create menu dialog={dialog_title!r}", flush=True)
                    xdo("key", "--clearmodifiers", "ctrl+a").check_returncode()
                    xdo("type", "--clearmodifiers", "qa-location-proof").check_returncode()
                    xdo("key", "--clearmodifiers", "Return").check_returncode()
                    marker = nested / "qa-location-proof"
                    deadline = time.monotonic()+10
                    while not marker.is_dir() and time.monotonic()<deadline:
                        time.sleep(.25)
                    assert marker.is_dir(), (
                        f"{desktop}: native folder navigation/creation failed; "
                        f"window title={xdo('getwindowname', window).stdout.strip()!r}; "
                        f"dialog title={dialog_title!r}; "
                        f"fixture entries={sorted(str(p.relative_to(root)) for p in root.rglob('*'))}"
                    )
                elif role == "editor":
                    time.sleep(.7)
                    xdo("key", "ctrl+a").check_returncode()
                    xdo("type", "--clearmodifiers", "native-editor-verified").check_returncode()
                    xdo("key", "ctrl+s").check_returncode()
                    deadline = time.monotonic()+8
                    while "native-editor-verified" not in fixture.read_text() and time.monotonic()<deadline:
                        time.sleep(.2)
                    assert "native-editor-verified" in fixture.read_text(), f"{desktop}: editor save failed"
                else:
                    assert role == "settings"
                    xdo("key", "Tab").check_returncode()
                print(f"{desktop}: native {role} opened, resized and interacted in {round((time.monotonic()-start)*1000)} ms", flush=True)
            finally:
                if window:
                    xdo("windowclose", window)
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()


def native_launcher_defaults_test():
    """Validate the default pinned apps from the installed, rebuilt image."""
    app_dir = Path("/usr/share/applications")
    schema = Path("/usr/share/plasma/plasmoids/org.kde.plasma.taskmanager/contents/config/main.xml")
    kde_entry = next(entry for entry in ET.parse(schema).iter()
                     if entry.tag.rsplit("}", 1)[-1] == "entry" and entry.get("name") == "launchers")
    kde_value = next(child.text for child in kde_entry
                     if child.tag.rsplit("}", 1)[-1] == "default")
    kde_ids = [value.removeprefix("applications:") for value in kde_value.split(",")]
    assert kde_ids == ["systemsettings.desktop", "org.kde.konsole.desktop",
                       "org.kde.dolphin.desktop", "firefox.desktop"], kde_ids
    gnome_ids = ast.literal_eval(subprocess.check_output(
        ["gsettings", "get", "org.gnome.shell", "favorite-apps"],
        env={**os.environ, "XDG_CURRENT_DESKTOP": "ubuntu:GNOME", "GSETTINGS_BACKEND": "memory"},
        text=True,
    ).strip())
    assert gnome_ids == ["firefox.desktop", "org.gnome.Nautilus.desktop",
                         "org.gnome.Terminal.desktop", "org.gnome.TextEditor.desktop",
                         "org.gnome.Settings.desktop"], gnome_ids
    for app_id in {*kde_ids, *gnome_ids}:
        assert (app_dir / app_id).is_file(), f"Missing default application: {app_id}"
    print("Native desktop launcher IDs: 4 KDE and 5 Ubuntu GNOME pins verified", flush=True)


async def main():
    native_launcher_defaults_test()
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
        failures = []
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
            for check in (native_terminal_test, native_application_test):
                try:
                    await asyncio.to_thread(check, desktop)
                except (AssertionError, subprocess.SubprocessError) as error:
                    failures.append(f"{desktop}: {check.__name__}: {error}")
                    print(failures[-1], flush=True)
        assert not failures, "\n".join(failures)


asyncio.run(main())
