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
from desktop_app_catalog import additional_native_apps_test

BASE = "http://127.0.0.1:6080"
AUTH = {"Authorization": "Basic " + base64.b64encode(b"test:smoke-test-only").decode()}

SHELLS = {
    "kde": ("plasmashell", "kwin_x11"),
    "gnome": ("gnome-shell",),
    "xfce": ("xfce4-panel", "xfdesktop", "xfwm4"),
}


def native_session_environment(desktop):
    """Use only non-secret display and XDG settings from the actual shell."""
    shell = SHELLS[desktop][0]
    pids = subprocess.check_output(
        ["pgrep", "-u", str(os.getuid()), "-x", shell], text=True
    ).split()
    allowed = {
        "DISPLAY", "XAUTHORITY", "XDG_RUNTIME_DIR", "XDG_CONFIG_HOME",
        "XDG_CONFIG_DIRS", "XDG_DATA_HOME", "XDG_DATA_DIRS", "XDG_CACHE_HOME",
        "XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE", "DESKTOP_SESSION",
        "GNOME_SHELL_SESSION_MODE", "KDE_SESSION_VERSION", "XDG_MENU_PREFIX",
        "LANG", "LC_ALL", "LC_CTYPE",
    }
    for pid in pids:
        try:
            values = {}
            for entry in Path(f"/proc/{pid}/environ").read_bytes().split(b"\0"):
                key, separator, value = entry.partition(b"=")
                if separator and key.decode(errors="replace") in allowed:
                    values[key.decode()] = value.decode(errors="replace")
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            continue
        if values.get("DISPLAY") != ":1":
            continue
        # Tests launched from a real Codespaces terminal must not copy the
        # GitHub token, SSH agent, or other unrelated service credentials.
        env = {key: os.environ[key] for key in (
            "HOME", "PATH", "LANG", "LC_ALL", "LC_CTYPE", "USER", "LOGNAME", "SHELL", "TERM", "TZ"
        ) if key in os.environ}
        env.update(values)
        env["LANG"] = env.get("LANG") or "C.UTF-8"
        assert env.get("XAUTHORITY") and env.get("XDG_RUNTIME_DIR"), "Native shell has no X11/runtime context"
        return env
    raise AssertionError(f"{desktop}: active native display process not found")


def assert_exclusive_native_desktop(desktop):
    rows = subprocess.check_output(
        ["ps", "-u", str(os.getuid()), "-o", "stat=,comm="], text=True
    ).splitlines()
    running = {row.split(maxsplit=1)[1] for row in rows if len(row.split(maxsplit=1)) == 2
               and not row.lstrip().startswith("Z")}
    for name, processes in SHELLS.items():
        if name == desktop:
            assert set(processes) <= running, f"{desktop}: missing native shell {set(processes)-running}"
        else:
            assert not set(processes) & running, f"{desktop}: stale {name} components {set(processes)&running}"
    return native_session_environment(desktop)


def assert_native_app_menu(desktop, env):
    """Check the actual GLib desktop menu view, not just the mask files."""
    expected_profile = "ubuntu-desktop-profiles/" + desktop
    assert env.get("XDG_CONFIG_HOME", "").endswith(expected_profile), (desktop, "config profile not isolated")
    assert env.get("XDG_CACHE_HOME", "").endswith(expected_profile), (desktop, "cache profile not isolated")
    scoped = f"/opt/desktop/scoped-data/{desktop}"
    assert env.get("XDG_DATA_DIRS", "").split(":")[0] == scoped, (desktop, "menu scope not active")
    assert env.get("XDG_CURRENT_DESKTOP") == {"kde":"KDE","gnome":"ubuntu:GNOME","xfce":"XFCE"}[desktop]
    mask_dir = Path(scoped) / "applications"
    masks = {"-".join(path.relative_to(mask_dir).parts) for path in mask_dir.rglob("*.desktop")}
    assert masks, f"{desktop}: missing foreign application menu masks"
    visible = set(subprocess.check_output(
        ["/usr/bin/python3", "-c", "from gi.repository import Gio; print('\\n'.join(sorted(a.get_id() for a in Gio.AppInfo.get_all() if a.get_id() and a.should_show())))"],
        env=env, text=True, timeout=15,
    ).splitlines())
    assert visible, f"{desktop}: no native applications visible"
    assert not masks & visible, f"{desktop}: foreign applications still visible: {sorted(masks & visible)}"
    assert "firefox.desktop" in visible, f"{desktop}: shared Firefox launcher disappeared"
    assert "org.gnome.Evince.desktop" in visible, f"{desktop}: shared PDF viewer missing"
    required = {"gnome": {"org.gnome.SystemMonitor.desktop", "org.gnome.clocks.desktop"},
                "kde": {"org.kde.plasma-systemmonitor.desktop"}, "xfce": {"galculator.desktop"}}[desktop]
    assert required <= visible, f"{desktop}: basic native utilities missing: {sorted(required - visible)}"
    # Xfburn belongs to xfce4-goodies; the visual GNOME app-grid audit
    # exposed this unprefixed package, independently of generated mask IDs.
    if desktop == "xfce":
        assert "xfburn.desktop" in visible, "Xfce native disc burner disappeared"
    else:
        assert "xfburn.desktop" not in visible, f"{desktop}: Xfce disc burner leaked into menu"
    # Real KDE Kickoff enumerated package entries even when Gio reported the
    # scoped shadow hidden. Require freedesktop metadata on the actual package.
    for app_id in ("xfce4-appfinder.desktop", "xfburn.desktop"):
        native_entry = Path("/usr/share/applications") / app_id
        entry_fields = dict(line.split("=", 1) for line in native_entry.read_text(encoding="utf-8").splitlines()
                            if "=" in line and not line.startswith("#"))
        if "OnlyShowIn" in entry_fields:
            assert not {"KDE", "GNOME", "ubuntu"} & set(entry_fields["OnlyShowIn"].split(";")), app_id
        else:
            assert {"KDE", "GNOME", "ubuntu"} <= set(entry_fields.get("NotShowIn", "").split(";")), app_id
        if desktop != "xfce":
            assert app_id not in visible, (desktop, app_id)
    if desktop == "gnome":
        utility_folder = Path("/usr/share/desktop-directories/X-GNOME-Utilities.directory")
        assert utility_folder.is_file() and "Name=" in utility_folder.read_text(encoding="utf-8"), "GNOME Utilities folder metadata missing"
    print(f"{desktop}: {len(visible)} visible menu application IDs; {len(masks)} foreign IDs excluded", flush=True)


def native_terminal_test(desktop, shared_file=None, expected_shared=None):
    """Open the native terminal and verify real input and optional shared persisted data."""
    env = native_session_environment(desktop)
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
    # Keep sanitized subprocess diagnostics when a real terminal fails.
    diagnostic = tempfile.TemporaryFile(mode="w+b")
    process = subprocess.Popen(["dbus-run-session", "--", *command], env=env,
                               stdout=diagnostic, stderr=diagnostic,
                               start_new_session=True)
    try:
        deadline = start + 25
        window = None
        while time.monotonic() < deadline:
            fresh = windows() - before
            if fresh:
                window = next(iter(fresh))
                break
            if process.poll() is not None:
                break
            time.sleep(.25)
        if not window:
            diagnostic.seek(0)
            detail = diagnostic.read(3000).decode(errors="replace")
            raise AssertionError(f"{desktop}: native terminal window did not open; exit={process.poll()}; {detail}")
        launch_ms = round((time.monotonic() - start) * 1000)
        subprocess.run(["xdotool", "windowactivate", "--sync", window], env=env, check=True, timeout=8)
        with tempfile.TemporaryDirectory() as temp:
            marker = Path(temp) / "input-ok"
            time.sleep(1)
            start_input = time.monotonic()
            command = "printf OK > " + shlex.quote(str(marker))
            if shared_file is not None:
                assert shared_file.read_text() == expected_shared, f"{desktop}: prior saved data missing"
                command = ("echo " + shlex.quote(desktop) + " >> "
                           + shlex.quote(str(shared_file)) + " && " + command)
            subprocess.run(["xdotool", "type", "--clearmodifiers",
                            command], env=env, check=True, timeout=8)
            subprocess.run(["xdotool", "key", "Return"], env=env, check=True, timeout=8)
            deadline = time.monotonic() + 8
            while not marker.exists() and time.monotonic() < deadline:
                time.sleep(.1)
            assert marker.exists() and marker.read_text() == "OK", f"{desktop}: terminal input did not execute"
            if shared_file is not None:
                assert shared_file.read_text() == expected_shared + desktop + "\n", f"{desktop}: shared file update failed"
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
        diagnostic.close()


def native_application_test(desktop):
    """Exercise real native file manager, Settings and editor in a disposable session."""
    env = native_session_environment(desktop)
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
                    if desktop == "gnome":
                        # Nautilus has a location popup as a separate top-level
                        # client in this X11 session. Exercise its native folder
                        # navigation through the file view instead. The fixture
                        # contains a single directory, sorted before sample.txt.
                        deadline = time.monotonic() + 8
                        while time.monotonic() < deadline:
                            roots = [
                                candidate for candidate in windows(cls) - before
                                if root.name in xdo("getwindowname", candidate).stdout
                            ]
                            if roots:
                                window = roots[0]
                                xdo("windowactivate", window).check_returncode()
                                if active_candidate(cls, before) == window:
                                    break
                            time.sleep(.2)
                        else:
                            raise AssertionError("GNOME file manager did not open the fixture root")
                        xdo("mousemove", "--window", window, "450", "300", "click", "1").check_returncode()
                        xdo("key", "--clearmodifiers", "ctrl+2").check_returncode()
                        time.sleep(.5)
                        xdo("key", "--clearmodifiers", "Home").check_returncode()
                        xdo("key", "--clearmodifiers", "Return").check_returncode()
                    else:
                        xdo("key", "ctrl+l").check_returncode()
                        time.sleep(.25)
                        xdo("key", "ctrl+a").check_returncode()
                        xdo("type", "--clearmodifiers", str(nested)).check_returncode()
                        xdo("key", "Return").check_returncode()
                    # Wait for a real client at the requested location, not merely
                    # an active client of the same app. Nautilus can expose two
                    # clients during navigation; Escape on the old one can return
                    # to the parent and create the folder in the wrong location.
                    deadline = time.monotonic() + 10
                    while time.monotonic() < deadline:
                        fresh = windows(cls) - before
                        location_clients = [
                            candidate for candidate in sorted(fresh)
                            if "nested-folder" in xdo("getwindowname", candidate).stdout
                        ]
                        if location_clients:
                            active = active_candidate(cls, before)
                            window = active if active in location_clients else location_clients[0]
                            if active != window:
                                xdo("windowactivate", window).check_returncode()
                            if active_candidate(cls, before) == window:
                                if desktop == "kde":
                                    xdo("key", "--clearmodifiers", "Escape").check_returncode()
                                click = xdo("mousemove", "--window", window, "450", "300", "click", "1")
                                if click.returncode == 0 and "nested-folder" in xdo("getwindowname", window).stdout:
                                    break
                        time.sleep(.2)
                    else:
                        raise AssertionError(
                            f"{desktop}: native file manager never reached requested location; "
                            f"clients={[(c, xdo('getwindowname', c).stdout.strip()) for c in sorted(windows(cls) - before)]}"
                        )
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
        # An Euler walk covers all six directed GUI transitions exactly once.
        sequence = ("xfce", "kde", "gnome", "xfce", "gnome", "kde", "xfce")
        visited = set()
        previous = None
        switch_timings = []
        with tempfile.TemporaryDirectory(prefix="desktop-switch-data-") as temporary:
            shared_file = Path(temporary) / "saved-across-guis.txt"
            shared_file.write_text("shared-system-fixture\n")
            expected = shared_file.read_text()
            for desktop in sequence:
                started = time.monotonic()
                async with client.post(BASE + "/api/launch/" + desktop, headers={"X-Desktop-CSRF": token}) as response:
                    assert response.status == 200, (desktop, await response.text())
                async with client.ws_connect(BASE + "/ws", params={"desktop": desktop, "token": token}, protocols=("binary",)) as ws:
                    hello = await ws.receive(timeout=10)
                    assert hello.type == WSMsgType.BINARY and hello.data.startswith(b"RFB "), (desktop, hello)
                switch_ms = round((time.monotonic()-started)*1000)
                switch_timings.append((previous or "initial", desktop, switch_ms))
                async with client.get(BASE + "/api/status") as response:
                    assert (await response.json())["desktop"] == desktop, f"{desktop}: desktop exited after connection"
                if previous is not None:
                    # A stale old viewer must not be relayed into the new GUI.
                    async with client.get(BASE + "/ws", params={"desktop": previous, "token": token}) as stale:
                        assert stale.status == 409, (previous, desktop, stale.status)
                env = assert_exclusive_native_desktop(desktop)
                def assert_visible_frame():
                    check = subprocess.run(["/usr/bin/python3", "-c", "from PIL import ImageGrab; e=ImageGrab.grab().convert('RGB').getextrema(); assert any(hi-lo>2 for lo,hi in e), e"], env=env, check=True, capture_output=True, timeout=5)
                    return check.returncode
                await asyncio.to_thread(assert_visible_frame)
                shell_name = {"gnome": "gnome-shell", "kde": "plasmashell", "xfce": "xfce4-panel"}[desktop]
                before = subprocess.check_output(["pgrep", "-x", shell_name]).split()
                # Same-desktop reconnect must neither restart the graphical
                # session nor report a healthy connection to a blank display.
                async with client.post(BASE + "/api/launch/" + desktop, headers={"X-Desktop-CSRF": token}) as response:
                    assert response.status == 200 and not (await response.json()).get("warning"), desktop
                await asyncio.to_thread(assert_visible_frame)
                assert subprocess.check_output(["pgrep", "-x", shell_name]).split() == before, f"{desktop}: reconnect restarted native shell"
                print(f"{previous or 'initial'} -> {desktop}: native shell and VNC ready in {switch_ms} ms; no foreign desktop processes", flush=True)
                try:
                    await asyncio.to_thread(native_terminal_test, desktop, shared_file, expected)
                    expected += desktop + "\n"
                    assert shared_file.read_text() == expected
                    if desktop not in visited:
                        await asyncio.to_thread(assert_native_app_menu, desktop, env)
                        await asyncio.to_thread(native_application_test, desktop)
                        await asyncio.to_thread(additional_native_apps_test, desktop, env)
                except (AssertionError, subprocess.SubprocessError) as error:
                    failures.append(f"{desktop}: native regression: {error}")
                    print(failures[-1], flush=True)
                visited.add(desktop)
                previous = desktop
            assert shared_file.read_text() == "shared-system-fixture\n" + "".join(name+"\n" for name in sequence)
            # All fixture application windows have closed before this explicit
            # restart. Verify the same desktop really renders again and the
            # shared saved data survives the restart.
            async with client.post(BASE + "/api/launch/xfce?restart=1", headers={"X-Desktop-CSRF": token}) as response:
                assert response.status == 200 and not (await response.json()).get("warning")
            env = assert_exclusive_native_desktop("xfce")
            await asyncio.to_thread(assert_visible_frame)
            assert shared_file.read_text() == expected
            print("Confirmed graphical restart rendered a visible frame and preserved saved data", flush=True)
        print("All six switch directions preserved the same saved file; no previous shell or wrong-desktop relay", flush=True)
        print("Real switch timing (ms):", switch_timings, flush=True)
        assert not failures, "\n".join(failures)


asyncio.run(main())
