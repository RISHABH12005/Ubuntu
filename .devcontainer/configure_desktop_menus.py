"""Create desktop-scoped menu masks for the DE packages shipped in the image.

The original applications and desktop entries remain installed. Other desktop
sessions and later user-installed launchers are not modified. A higher-priority
XDG_DATA_DIRS directory shadows a shipped foreign DE entry by its desktop ID.
"""
from pathlib import Path
import subprocess


FAMILIES = ("kde", "gnome", "xfce")
PACKAGE_PREFIXES = {
    "kde": ("kde-", "plasma-", "kwin-", "kio-", "kscreen-", "kwallet-"),
    "gnome": ("gnome-", "nautilus-"),
    "xfce": ("xfce4-", "xfconf-", "xfdesktop4-", "xfwm4-", "thunar-", "exo-"),
}
PACKAGE_NAMES = {
    "kde": {
        "ark", "dolphin", "gwenview", "kate", "kcalc", "konsole",
        "systemsettings", "khelpcenter", "kfind", "kmenuedit", "kinfocenter",
        "kscreen", "kwalletmanager", "kdeconnect", "kactivitymanagerd",
        "drkonqi", "plasma-discover", "spectacle",
    },
    "gnome": {
        "eog", "file-roller", "nautilus", "yelp", "baobab", "seahorse",
        "ubuntu-session", "gnome-shell", "gnome-session",
        "gnome-control-center", "gnome-initial-setup",
    },
    "xfce": {
        "xfdesktop4", "xfwm4", "xfconf", "thunar", "mousepad", "ristretto",
        "xarchiver", "parole", "catfish", "gigolo", "exo-utils", "xfburn",
    },
}
ID_PREFIXES = {
    "kde": ("org.kde.",),
    "gnome": ("org.gnome.",),
    "xfce": ("org.xfce.",),
}


def desktop_family(desktop_id, packages=()):
    """Only classify installed DE-family applications; keep common apps."""
    owners = set()
    for package in packages:
        # dpkg may return arch-qualified names, e.g. kde-config:amd64.
        package = package.split(":", 1)[0].lower()
        for family in FAMILIES:
            if package in PACKAGE_NAMES[family] or package.startswith(PACKAGE_PREFIXES[family]):
                owners.add(family)
    if len(owners) == 1:
        return next(iter(owners))
    if len(owners) > 1:
        return None
    for family, prefixes in ID_PREFIXES.items():
        if desktop_id.lower().startswith(prefixes):
            return family
    return None


def package_owners(paths):
    """Return package names, using dpkg's authoritative image file inventory."""
    if not paths:
        return {}
    result = subprocess.run(
        ["dpkg-query", "-S", *(str(path) for path in paths)],
        check=False, capture_output=True, text=True,
    )
    # Query may return 1 for a locally installed/unowned desktop entry.
    if result.returncode not in (0, 1):
        raise RuntimeError("Could not read desktop application package inventory")
    owners = {}
    for line in result.stdout.splitlines():
        package_list, delimiter, filename = line.partition(": /")
        if delimiter:
            owners[Path("/" + filename)] = tuple(package_list.split(", "))
    return owners


def hidden_entry(text):
    """Retain the original metadata and mask it in this data directory only."""
    output = []
    in_desktop_entry = False
    found_entry = False
    for line in text.splitlines():
        if line.startswith("[") and line.endswith("]"):
            in_desktop_entry = line == "[Desktop Entry]"
            if in_desktop_entry:
                if found_entry:
                    raise ValueError("Duplicate Desktop Entry section")
                found_entry = True
                output.extend((line, "Hidden=true", "NoDisplay=true"))
                continue
        if in_desktop_entry and line.partition("=")[0] in {"Hidden", "NoDisplay"}:
            continue
        output.append(line)
    if not found_entry:
        raise ValueError("Missing Desktop Entry section")
    return "\n".join(output) + "\n"


def create_desktop_menus(app_dir, scoped_root, owners):
    """Build masks by desktop ID; never overwrite the shared source entries."""
    inventory = {family: [] for family in FAMILIES}
    desktop_ids = set()
    for path in sorted(app_dir.rglob("*.desktop")):
        relative = path.relative_to(app_dir)
        desktop_id = "-".join(relative.parts)
        if desktop_id in desktop_ids:
            raise RuntimeError(f"Duplicate desktop ID: {desktop_id}")
        desktop_ids.add(desktop_id)
        family = desktop_family(desktop_id, owners.get(path, ()))
        if not family:
            continue
        inventory[family].append(desktop_id)
        for target in FAMILIES:
            if target == family:
                continue
            out = scoped_root / target / "applications" / relative
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(hidden_entry(path.read_text(encoding="utf-8")), encoding="utf-8")
    for family in FAMILIES:
        (scoped_root / family / "applications").mkdir(parents=True, exist_ok=True)
    return inventory


def configure_desktop_menus():
    app_dir = Path("/usr/share/applications")
    scoped_root = Path("/opt/desktop/scoped-data")
    paths = sorted(app_dir.rglob("*.desktop"))
    inventory = create_desktop_menus(app_dir, scoped_root, package_owners(paths))
    for family in FAMILIES:
        if not inventory[family]:
            raise RuntimeError(f"No {family} applications found in image")
        print(f"{family}: {len(inventory[family])} native desktop IDs kept in its own menu")
    return inventory