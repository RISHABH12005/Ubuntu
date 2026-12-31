"""Additional real window-launch regression for the disposable Ubuntu image.

Run from smoke_desktops.py against its launched X11 test desktop.
Files and the Firefox profile are temporary; no user documents, services,
browser data or real optical devices are modified. Terminal, file manager,
editor and Settings are covered by the main native smoke tests.
"""
from dataclasses import dataclass
import os
from pathlib import Path
import re
import shutil
import signal
import struct
import subprocess
import tempfile
import time
import zlib
import zipfile


@dataclass(frozen=True)
class AppCase:
    name: str
    args: tuple[str, ...]
    window_class: str
    title_fragment: str | None = None


def write_fixture_files(root):
    image = root / "qa-image.png"
    # A valid 32x32 RGB PNG, generated without a Pillow dependency.
    width, height = 32, 32
    pixels = b"".join(
        b"\x00" + b"".join(bytes((x * 8, y * 8, 120)) for x in range(width))
        for y in range(height)
    )

    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))

    image.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b"")
    )
    assert image.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")

    archive = root / "qa-archive.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_STORED) as file:
        file.writestr("fixture.txt", "Disposable Ubuntu desktop smoke fixture.\n")
    with zipfile.ZipFile(archive) as file:
        assert file.testzip() is None

    page = root / "qa-firefox.html"
    page.write_text(
        "<!doctype html><title>Ubuntu native browser smoke fixture</title>"
        "<h1>Offline browser fixture</h1>", encoding="utf-8"
    )
    profile = root / "firefox-test-profile"
    profile.mkdir()
    # Explicitly use a throwaway profile with no first-run/default-browser dialogs.
    # No security features are disabled.
    (profile / "user.js").write_text(
        'user_pref("browser.shell.checkDefaultBrowser", false);\n'
        'user_pref("browser.aboutwelcome.enabled", false);\n'
        'user_pref("startup.homepage_welcome_url", "about:blank");\n'
        'user_pref("startup.homepage_welcome_url.additional", "");\n',
        encoding="utf-8",
    )
    pdf = root / "qa-document.pdf"
    # Generate a tiny valid PDF locally; no document content or network.
    stream = b"BT /F1 14 Tf 20 40 Td (Ubuntu PDF fixture) Tj ET"
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>", b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 100] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>", b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream"]
    content = b"%PDF-1.4\n"
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(content))
        content += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(content)
    content += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    content += b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % xref
    pdf.write_bytes(content)
    return image, archive, page, profile, pdf


def application_cases(desktop, root):
    image, archive, page, profile, pdf = write_fixture_files(root)
    common = AppCase(
        "Firefox", ("firefox", "--no-remote", "--profile", str(profile),
                    "--new-window", page.as_uri()),
        r"(firefox|navigator)", "Ubuntu native browser smoke fixture",
    )
    pdf_case = AppCase("PDF Viewer", ("evince", str(pdf)), r"(evince|org.gnome.Evince)", "qa-document")
    choices = {
        "gnome": (
            AppCase("Calculator", ("gnome-calculator",), r"(gnome-calculator|org.gnome.Calculator)"),
            AppCase("System Monitor", ("gnome-system-monitor",), r"(gnome-system-monitor|org.gnome.SystemMonitor)"),
            AppCase("Clocks", ("gnome-clocks",), r"(gnome-clocks|org.gnome.clocks)"),
            AppCase("Image Viewer", ("eog", str(image)), r"(eog|org.gnome.eog)", "qa-image"),
            AppCase("Archive Manager", ("file-roller", str(archive)),
                    r"(file-roller|org.gnome.FileRoller)", "qa-archive"),
        ),
        "kde": (
            AppCase("KCalc", ("kcalc",), r"(kcalc|org.kde.kcalc)"),
            AppCase("System Monitor", ("plasma-systemmonitor",), r"(plasma-systemmonitor|org.kde.plasma-systemmonitor)"),
            AppCase("Gwenview", ("gwenview", str(image)), r"(gwenview|org.kde.gwenview)", "qa-image"),
            AppCase("Ark", ("ark", str(archive)), r"(ark|org.kde.ark)", "qa-archive"),
        ),
        "xfce": (
            AppCase("Calculator", ("galculator",), r"galculator"),
            AppCase("Ristretto", ("ristretto", str(image)), r"ristretto", "qa-image"),
            AppCase("Xarchiver", ("xarchiver", str(archive)), r"xarchiver", "qa-archive"),
            AppCase("Task Manager", ("xfce4-taskmanager",), r"(xfce4-taskmanager|taskmanager)"),
            AppCase("Application Finder", ("xfce4-appfinder",), r"(xfce4-appfinder|appfinder)"),
            AppCase("Dictionary", ("xfce4-dict",), r"(xfce4-dict|xfce4-dict.*)"),
            AppCase("Screenshooter", ("xfce4-screenshooter",), r"(xfce4-screenshooter|screenshooter)"),
            AppCase("Xfburn (window only)", ("xfburn",), r"xfburn"),
        ),
    }
    return (*choices[desktop], pdf_case, common)


def session_environment(desktop, supplied=None):
    """Adopt the smoke harness's desktop-specific config if supplied."""
    # Never merge the host environment back into a sanitized supplied one.
    # Explicitly allow only display/session identity and ordinary desktop paths
    # and locale variables. Codespaces tokens, API keys, SSH/GPG agents, custom
    # preloaders and unrelated inherited env values are never passed to apps.
    source = os.environ if supplied is None else supplied
    safe = {
        "HOME", "PATH", "LANG", "LANGUAGE", "USER", "LOGNAME", "SHELL", "TERM",
        "TMPDIR", "XDG_CONFIG_HOME", "XDG_CONFIG_DIRS", "XDG_DATA_HOME",
        "XDG_DATA_DIRS", "XDG_CACHE_HOME", "XDG_STATE_HOME", "DESKTOP_SESSION",
        "GNOME_SHELL_SESSION_MODE", "KDE_SESSION_VERSION",
    }
    locales = {"LC_ALL", "LC_CTYPE", "LC_MESSAGES", "LC_TIME", "LC_NUMERIC",
               "LC_MONETARY", "LC_COLLATE", "LC_PAPER", "LC_ADDRESS", "LC_NAME",
               "LC_MEASUREMENT", "LC_IDENTIFICATION", "LC_TELEPHONE"}
    env = {key: value for key, value in source.items() if key in safe | locales}
    home = Path.home()
    env.update(
        HOME=str(home),
        PATH=env.get("PATH", os.defpath),
        LANG=env.get("LANG", "C.UTF-8"),
        DISPLAY=":1",
        XAUTHORITY=str(home / ".local/state/ubuntu-desktop/Xauthority"),
        XDG_RUNTIME_DIR=str(home / ".local/state/ubuntu-desktop/runtime"),
        XDG_CURRENT_DESKTOP={"gnome": "ubuntu:GNOME", "kde": "KDE", "xfce": "XFCE"}[desktop],
        XDG_SESSION_TYPE="x11",
        LIBGL_ALWAYS_SOFTWARE="1",
    )
    return env


def launch_case(desktop, case, env):
    """Verify a fresh visible, WM-managed window of the requested application."""
    if not shutil.which(case.args[0], path=env.get("PATH")):
        raise AssertionError(f"{desktop}: expected {case.name} executable is not installed")

    def run(*command, timeout=5, check=False):
        return subprocess.run(command, env=env, capture_output=True, text=True,
                              timeout=timeout, check=check)

    def matching_windows():
        found = set(run("xdotool", "search", "--onlyvisible", "--class",
                        case.window_class).stdout.split())
        managed = run("xprop", "-root", "_NET_CLIENT_LIST", check=True).stdout
        clients = {str(int(value, 16)) for value in re.findall(r"0x[0-9a-fA-F]+", managed)}
        return found & clients

    before = matching_windows()
    start = time.monotonic()
    # Own a separate process group and separate D-Bus session. Never kill by
    # executable name, never close a previously existing window.
    process = subprocess.Popen(
        ["dbus-run-session", "--", *case.args], env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
    )
    window = None
    observed = {}
    try:
        deadline = start + 45
        while time.monotonic() < deadline:
            for candidate in sorted(matching_windows() - before):
                title = run("xdotool", "getwindowname", candidate).stdout.strip()
                observed[candidate] = title
                if case.title_fragment and case.title_fragment.casefold() not in title.casefold():
                    continue
                # Match only a true mapped window with useful dimensions.
                geometry = run("xdotool", "getwindowgeometry", "--shell", candidate)
                if geometry.returncode:
                    continue
                size = dict(line.split("=", 1) for line in geometry.stdout.splitlines()
                            if "=" in line)
                if int(size.get("WIDTH", 0)) >= 120 and int(size.get("HEIGHT", 0)) >= 80:
                    window = candidate
                    break
            if window:
                break
            time.sleep(.25)
        assert window, (
            f"{desktop}: {case.name} did not open expected visible managed window "
            f"(expected title fragment={case.title_fragment!r}, observed={observed!r}, "
            f"process exit={process.poll()!r})"
        )
        # Ensure the candidate stays mapped beyond its initial splash/init.
        time.sleep(.5)
        assert window in matching_windows() - before, f"{desktop}: {case.name} window disappeared"
        if case.title_fragment:
            title = run("xdotool", "getwindowname", window, check=True).stdout.strip()
            assert case.title_fragment.casefold() in title.casefold(), (
                f"{desktop}: {case.name} did not display its disposable fixture"
            )
        print(
            f"{desktop}: {case.name} real managed window {window} opened"
            + (" with offline fixture" if case.title_fragment else "")
            + f" in {round((time.monotonic() - start) * 1000)} ms",
            flush=True,
        )
    finally:
        # Close a window gracefully only if its PID belongs to our new group.
        # Then terminate our own group, never kill by name or target a preexisting
        # window. A leftover managed window is reported as a real cleanup failure.
        if window is not None:
            try:
                pid = int(run("xdotool", "getwindowpid", window).stdout.strip())
                if os.getpgid(pid) == process.pid:
                    run("xdotool", "windowclose", window)
            except (ValueError, OSError, subprocess.SubprocessError):
                pass
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait(timeout=5)
        if window is not None:
            deadline = time.monotonic() + 5
            while window in matching_windows() and time.monotonic() < deadline:
                time.sleep(.15)
            if window in matching_windows():
                # Only our own group may be signalled; refuse a process-wide kill.
                try:
                    pid = int(run("xdotool", "getwindowpid", window).stdout.strip())
                    if os.getpgid(pid) == process.pid:
                        os.killpg(process.pid, signal.SIGKILL)
                except (ValueError, OSError, subprocess.SubprocessError):
                    pass
                deadline = time.monotonic() + 3
                while window in matching_windows() and time.monotonic() < deadline:
                    time.sleep(.15)
                assert window not in matching_windows(), f"{desktop}: {case.name} window did not close"


def additional_native_apps_test(desktop, env=None):
    """Verify the additional selected native GUI programs and Firefox."""
    with tempfile.TemporaryDirectory(prefix="desktop-app-catalog-") as temp:
        root = Path(temp)
        app_env = session_environment(desktop, env)
        cases = application_cases(desktop, root)
        failures = []
        for case in cases:
            try:
                launch_case(desktop, case, app_env)
            except (AssertionError, subprocess.SubprocessError, OSError) as error:
                failures.append(f"{case.name}: {error}")
                print(f"{desktop}: {case.name} FAILED: {error}", flush=True)
        print(f"{desktop}: additional safe GUI launches {len(cases) - len(failures)}/{len(cases)} passed",
              flush=True)
        assert not failures, "\n".join(failures)
