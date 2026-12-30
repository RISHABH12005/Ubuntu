"""Verify native desktop assets and adapt image defaults to installed applications.

Only system image defaults are edited; user preferences are never rewritten.

KDE: the Noble Kubuntu settings package supplies native Plasma layout, themes and
wallpaper. GNOME: ubuntu-session and ubuntu-settings supply Ubuntu's Yaru defaults.
Xfce: use the native Ubuntu-packaged Xfce panel/session, not Xubuntu branding.
"""
from pathlib import Path
from shutil import which
import ast
import os
import subprocess
import xml.etree.ElementTree as ET

assets = {
    "KDE Plasma": (
        "/usr/share/kubuntu-default-settings/kf5-settings/kdeglobals",
        "/usr/share/kubuntu-default-settings/kf5-settings/plasmarc",
        "/usr/share/plasma/look-and-feel/org.kubuntu.desktop/contents/defaults",
        "/usr/share/plasma/layout-templates/org.kubuntu.desktop.defaultPanel/contents/layout.js",
        "/usr/share/plasma/desktoptheme/kubuntu/metadata.json",
        "/usr/share/wallpapers/KubuntuLight/contents/images/2560x1600.jpg",
    ),
    "Ubuntu GNOME": (
        "/usr/share/backgrounds/warty-final-ubuntu.png",
        "/usr/share/icons/Yaru/index.theme",
        "/usr/share/themes/Yaru/gtk-3.0/gtk.css",
        "/usr/share/gnome-shell/extensions/ubuntu-dock@ubuntu.com/metadata.json",
    ),
    "Xfce": (
        "/etc/xdg/xfce4/panel/default.xml",
        "/etc/xdg/xfce4/xfconf/xfce-perchannel-xml/xfce4-session.xml",
    ),
}
apps = {
    "KDE Plasma": ("startplasma-x11", "konsole", "dolphin", "systemsettings"),
    "Ubuntu GNOME": ("gnome-shell", "gnome-terminal", "nautilus", "gnome-control-center"),
    "Xfce": ("startxfce4", "xfce4-terminal", "thunar", "xfce4-settings-manager"),
}
for desktop, paths in assets.items():
    missing = [path for path in paths if not Path(path).is_file()]
    missing.extend(cmd for cmd in apps[desktop] if not which(cmd))
    if missing:
        raise SystemExit(f"{desktop}: missing native assets/applications: {missing}")
    print(f"{desktop}: native defaults and desktop applications verified")
ET.parse("/etc/xdg/xfce4/panel/default.xml")
assert which("firefox"), "Native Firefox launcher missing"

# Noble's full-install defaults pin Snap Firefox, Discover and other apps absent
# from this intentionally minimal container. Keep the native shell and layout,
# but use real installed desktop IDs so default pins are not dead placeholders.
application_dir = Path("/usr/share/applications")
kde_launchers = (
    "systemsettings.desktop",
    "org.kde.konsole.desktop",
    "org.kde.dolphin.desktop",
    "firefox.desktop",
)
gnome_favorites = (
    "firefox.desktop",
    "org.gnome.Nautilus.desktop",
    "org.gnome.Terminal.desktop",
    "org.gnome.TextEditor.desktop",
    "org.gnome.Settings.desktop",
)
for desktop_id in {*kde_launchers, *gnome_favorites}:
    assert (application_dir / desktop_id).is_file(), f"Missing launcher: {desktop_id}"

def replace_default(path, old, new):
    """Change one known package default; fail on unexpected upstream layout."""
    content = path.read_text()
    if content.count(old) == 1:
        path.write_text(content.replace(old, new, 1))
    elif content.count(new) != 1:
        raise RuntimeError(f"Unexpected native default in {path}")

kde_globals = Path("/usr/share/kubuntu-default-settings/kf5-settings/kdeglobals")
replace_default(kde_globals, "BrowserApplication=firefox_firefox.desktop",
                "BrowserApplication=firefox.desktop")

task_config = Path("/usr/share/plasma/plasmoids/org.kde.plasma.taskmanager/contents/config/main.xml")
tree = ET.parse(task_config)
entries = [entry for entry in tree.iter() if entry.tag.rsplit("}", 1)[-1] == "entry"
           and entry.get("name") == "launchers"]
assert len(entries) == 1, "Unexpected Plasma launcher schema"
default = next(child for child in entries[0] if child.tag.rsplit("}", 1)[-1] == "default")
old_pins = "applications:systemsettings.desktop,applications:org.kde.discover.desktop,preferred://filemanager,preferred://browser"
new_pins = ",".join(f"applications:{desktop_id}" for desktop_id in kde_launchers)
assert default.text in (old_pins, new_pins), "Unexpected upstream Plasma pins"
replace_default(task_config, f"<default>{old_pins}</default>", f"<default>{new_pins}</default>")
ET.parse(task_config)

schemas = Path("/usr/share/glib-2.0/schemas")
override = schemas / "99_ubuntu-desktop-portal.gschema.override"
override.write_text("[org.gnome.shell:ubuntu]\nfavorite-apps = "
                    + repr(list(gnome_favorites)) + "\n")
subprocess.run(["glib-compile-schemas", "--strict", str(schemas)], check=True)
default_favorites = subprocess.check_output(
    ["gsettings", "get", "org.gnome.shell", "favorite-apps"],
    env={**os.environ, "XDG_CURRENT_DESKTOP": "ubuntu:GNOME", "GSETTINGS_BACKEND": "memory"},
    text=True,
)
assert ast.literal_eval(default_favorites.strip()) == list(gnome_favorites)
print("KDE and Ubuntu GNOME: all default pinned launchers resolve to installed applications")

# XDG-scoped menu masks keep each shipped desktop family out of the others.
from configure_desktop_menus import configure_desktop_menus
configure_desktop_menus()
