"""Set the fresh image's distro defaults, never modifying a user's home."""
from pathlib import Path
import re
import configparser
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


# Native theme defaults are installed at system level; user overrides still win.

def merge_xfce(channel, values):
    path = Path("/etc/xdg/xdg-xubuntu/xfce4/xfconf/xfce-perchannel-xml") / (channel + ".xml")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        tree = ET.parse(path)
        root = tree.getroot()
    else:
        root = ET.Element("channel", name=channel, version="1.0")
        tree = ET.ElementTree(root)
    for group, properties in values.items():
        node = next((element for element in root.findall("property") if element.get("name") == group), None)
        if node is None:
            node = ET.SubElement(root, "property", name=group, type="empty")
        for key, (kind, value) in properties.items():
            prop = next((element for element in node.findall("property") if element.get("name") == key), None)
            if prop is None:
                prop = ET.SubElement(node, "property", name=key)
            prop.set("type", kind)
            prop.set("value", value)
    ET.indent(tree, space="  ")
    tree.write(path, encoding="utf-8", xml_declaration=True)

# Greybird-dark is a native Xubuntu GTK theme; choose only installed themes.
xfce_theme = next(name for name in ("Greybird-dark", "Greybird")
                  if (Path("/usr/share/themes") / name / "gtk-3.0").is_dir())
xfce_window_theme = next((name for name in (xfce_theme, "Greybird")
                          if (Path("/usr/share/themes") / name / "xfwm4").is_dir()), "Default")
merge_xfce("xsettings", {
    "Net": {"ThemeName": ("string", xfce_theme), "IconThemeName": ("string", "Yaru")},
    "Gtk": {"FontName": ("string", "Ubuntu 11"), "MonospaceFontName": ("string", "Ubuntu Mono 11")},
    "Xft": {"Antialias": ("int", "1"), "Hinting": ("int", "1"), "HintStyle": ("string", "hintslight")},
})
merge_xfce("xfwm4", {"general": {"theme": ("string", xfce_window_theme),
                                  "title_font": ("string", "Ubuntu Medium 11")}})
# Retain the distribution panel plugins; improve control sizes for mouse/touch.
for panel_path in (Path("/etc/xdg/xdg-xubuntu/xfce4/panel/default.xml"),
                   Path("/etc/xdg/xfce4/panel/default.xml")):
    if not panel_path.is_file():
        continue
    panel_tree = ET.parse(panel_path)
    for panel in panel_tree.iter("property"):
        if re.fullmatch(r"panel-\d+", panel.get("name", "")):
            size = next((element for element in panel.findall("property") if element.get("name") == "size"), None)
            if size is not None:
                size.set("value", "38")
    ET.indent(panel_tree, space="  ")
    panel_tree.write(panel_path, encoding="utf-8", xml_declaration=True)

# Use the installed Breeze Dark scheme for native Qt/KDE apps (not a skin).
scheme = Path("/usr/share/color-schemes/BreezeDark.colors")
if scheme.is_file():
    source = configparser.RawConfigParser(strict=False, interpolation=None)
    source.optionxform = str
    source.read(scheme)
    target = Path("/etc/xdg/kdeglobals")
    settings = configparser.RawConfigParser(strict=False, interpolation=None)
    settings.optionxform = str
    settings.read(target)
    for section in source.sections():
        if section.startswith(("Colors:", "ColorEffects:")):
            if not settings.has_section(section):
                settings.add_section(section)
            for key, value in source[section].items():
                settings.set(section, key, value)
    for section, key, value in (("General", "ColorScheme", "BreezeDark"),
                                ("Icons", "Theme", "breeze-dark")):
        if not settings.has_section(section):
            settings.add_section(section)
        settings.set(section, key, value)
    with target.open("w") as file:
        settings.write(file, space_around_delimiters=False)
    print("Plasma native Breeze Dark scheme configured")
print("Xfce native theme:", xfce_theme)

# Match Plasma panel/widget appearance to the native KDE color scheme when available.
if (Path("/usr/share/plasma/desktoptheme/breeze-dark")).is_dir():
    target = Path("/etc/xdg/plasmarc")
    settings = configparser.RawConfigParser(strict=False, interpolation=None)
    settings.optionxform = str
    settings.read(target)
    if not settings.has_section("Theme"):
        settings.add_section("Theme")
    settings.set("Theme", "name", "breeze-dark")
    with target.open("w") as file:
        settings.write(file, space_around_delimiters=False)
