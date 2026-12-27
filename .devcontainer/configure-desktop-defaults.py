"""Set the fresh image's distro defaults, never modifying a user's home."""
from pathlib import Path
import re
import xml.etree.ElementTree as ET

APPS = Path("/usr/share/applications")
groups = [
    ("systemsettings.desktop", "org.kde.systemsettings.desktop"),
    ("org.kde.konsole.desktop",),
    ("org.kde.dolphin.desktop",),
    ("firefox.desktop", "firefox_firefox.desktop"),
]
launchers = [f"applications:{selected}" for group in groups
             if (selected := next((name for name in group if (APPS / name).is_file()), None))]
assert len(launchers) >= 3, f"Expected installed terminal, file manager and browser: {launchers}"
root = Path("/usr/share/plasma/plasmoids")
files = {path.resolve() for path in (
    root / "org.kde.plasma.icontasks/contents/config/main.xml",
    root / "org.kde.plasma.taskmanager/contents/config/main.xml",
) if path.is_file()}
assert files, "Plasma task manager defaults not found"
changed = 0
for path in sorted(files):
    content = path.read_text()
    def patch(match):
        global changed
        part = match.group()
        replacement, count = re.subn(r"<default>.*?</default>",
                                     "<default>" + ",".join(launchers) + "</default>",
                                     part, count=1, flags=re.S)
        changed += count
        return replacement
    updated = re.sub(r'<entry\s+name="launchers"[^>]*>.*?</entry>', patch, content, flags=re.S)
    ET.fromstring(updated)
    if updated != content:
        path.write_text(updated)
assert changed, "Plasma task launcher default did not match"
assert Path("/usr/share/backgrounds/warty-final-ubuntu.png").is_file()
assert Path("/usr/share/icons/Yaru/index.theme").is_file()
assert Path("/etc/xdg/xdg-xubuntu").is_dir()
print("Ubuntu and Xubuntu distro appearance assets present; Plasma pins:", ", ".join(launchers))
