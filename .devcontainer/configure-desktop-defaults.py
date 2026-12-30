"""Verify the fresh Ubuntu image's native desktop assets; never rewrite user defaults.

KDE: the Noble Kubuntu settings package supplies native Plasma layout, themes and
wallpaper. GNOME: ubuntu-session and ubuntu-settings supply Ubuntu's Yaru defaults.
Xfce: use the native Ubuntu-packaged Xfce panel/session, not Xubuntu branding.
"""
from pathlib import Path
from shutil import which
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
