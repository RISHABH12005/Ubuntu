"""Exercise the menu masking against disposable, package-owned fixture entries."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

MODULE = Path(__file__).resolve().parents[1] / ".devcontainer/configure_desktop_menus.py"
spec = importlib.util.spec_from_file_location("configure_desktop_menus", MODULE)
menus = importlib.util.module_from_spec(spec)
spec.loader.exec_module(menus)


class DesktopMenuTests(unittest.TestCase):
    def test_classification_uses_package_inventory_and_native_ids(self):
        self.assertEqual(menus.desktop_family("systemsettings.desktop", ("systemsettings:amd64",)), "kde")
        self.assertEqual(menus.desktop_family("xfce4-taskmanager.desktop", ("xfce4-taskmanager",)), "xfce")
        self.assertEqual(menus.desktop_family("xfburn.desktop", ("xfburn",)), "xfce")
        self.assertEqual(menus.desktop_family("org.gnome.Nautilus.desktop", ("nautilus",)), "gnome")
        self.assertEqual(menus.desktop_family("org.kde.konsole.desktop"), "kde")
        self.assertEqual(menus.desktop_family("org.xfce.Terminal.desktop"), "xfce")
        self.assertIsNone(menus.desktop_family("firefox.desktop", ("firefox",)))
        self.assertIsNone(menus.desktop_family("org.gnome.Evince.desktop", ("evince:amd64",)))
        self.assertEqual(menus.desktop_family("galculator.desktop", ("galculator",)), "xfce")
        self.assertIsNone(menus.desktop_family("custom-app.desktop", ("custom-app",)))
        self.assertIsNone(menus.desktop_family("shared.desktop", ("gnome-shell", "plasma-desktop")))

    def test_dpkg_ownership_queries_keep_arch_qualified_and_unowned_entries(self):
        output = "kate:amd64: /usr/share/applications/org.kde.kate.desktop\n"
        output += "exo-utils, thunar: /usr/share/applications/exo-file-manager.desktop\n"
        with patch.object(menus.subprocess, "run", return_value=SimpleNamespace(returncode=1, stdout=output)):
            owners = menus.package_owners([
                Path("/usr/share/applications/org.kde.kate.desktop"),
                Path("/usr/share/applications/exo-file-manager.desktop"),
                Path("/usr/share/applications/my-local-app.desktop"),
            ])
        self.assertEqual(owners[Path("/usr/share/applications/org.kde.kate.desktop")], ("kate:amd64",))
        self.assertEqual(owners[Path("/usr/share/applications/exo-file-manager.desktop")], ("exo-utils", "thunar"))
        self.assertNotIn(Path("/usr/share/applications/my-local-app.desktop"), owners)

    def test_scope_preserves_shared_launchers_and_original_entries(self):
        from collections import defaultdict

        entries = {
            "systemsettings.desktop": ("systemsettings", "kde"),
            "org.kde.konsole.desktop": ("konsole", "kde"),
            "org.kde.dolphin.desktop": ("dolphin", "kde"),
            "org.gnome.Settings.desktop": ("gnome-control-center", "gnome"),
            "org.gnome.Nautilus.desktop": ("nautilus", "gnome"),
            "org.gnome.Terminal.desktop": ("gnome-terminal", "gnome"),
            "xfce4-settings-manager.desktop": ("xfce4-settings", "xfce"),
            "thunar.desktop": ("thunar", "xfce"),
            "xfce4-terminal.desktop": ("xfce4-terminal", "xfce"),
            "xfburn.desktop": ("xfburn", "xfce"),
            "firefox.desktop": ("firefox", None),
            "org.gnome.Evince.desktop": ("evince", None),
            "galculator.desktop": ("galculator", "xfce"),
            "my-app.desktop": ("my-app", None),
        }
        with tempfile.TemporaryDirectory() as temp:
            app_dir = Path(temp) / "system-apps"
            scoped = Path(temp) / "scoped"
            app_dir.mkdir()
            originals = {}
            packages = {}
            expected = defaultdict(list)
            for app_id, (package, family) in entries.items():
                path = app_dir / app_id
                contents = f"[Desktop Entry]\nName={app_id}\nType=Application\nExec=app\nNoDisplay=false\n"
                path.write_text(contents, encoding="utf-8")
                originals[path] = contents
                packages[path] = (package,)
                if family:
                    expected[family].append(app_id)
            inventory = menus.create_desktop_menus(app_dir, scoped, packages)
            self.assertEqual({k: set(v) for k, v in inventory.items()}, {k: set(v) for k, v in expected.items()})
            for target in menus.FAMILIES:
                for app_id, (_, family) in entries.items():
                    mask = scoped / target / "applications" / app_id
                    should_mask = family is not None and target != family
                    self.assertEqual(mask.exists(), should_mask, (target, app_id))
                    if should_mask:
                        contents = mask.read_text(encoding="utf-8")
                        self.assertIn("Hidden=true", contents)
                        self.assertIn("NoDisplay=true", contents)
                        self.assertNotIn("NoDisplay=false", contents)
                        self.assertIn("Exec=app", contents)
            for path, original in originals.items():
                self.assertEqual(path.read_text(encoding="utf-8"), original)

    def test_native_visibility_preserves_entries_and_excludes_foreign_desktops(self):
        original = "[Desktop Entry]\nName=Application Finder\nExec=xfce4-appfinder\nNotShowIn=Other;\n[Desktop Action New]\nExec=app\n"
        rewritten = menus.native_visibility(original, "xfce")
        self.assertIn("NotShowIn=Other;GNOME;KDE;ubuntu;", rewritten)
        self.assertIn("Exec=xfce4-appfinder", rewritten)
        self.assertTrue(rewritten.endswith("[Desktop Action New]\nExec=app\n"))
        self.assertEqual(menus.native_visibility(rewritten, "xfce"), rewritten)
        kde = "[Desktop Entry]\nName=KDE Application\nOnlyShowIn=KDE;GNOME;XFCE;Other;\nExec=app\n"
        self.assertIn("OnlyShowIn=KDE;Other;", menus.native_visibility(kde, "kde"))
        self.assertNotIn("NotShowIn=", menus.native_visibility(kde, "kde"))
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            owned = root / "xfce4-appfinder.desktop"
            custom = root / "org.gnome.custom.desktop"
            for path in (owned, custom):
                path.write_text("[Desktop Entry]\nName=Test\nExec=app\n", encoding="utf-8")
            self.assertEqual(menus.enforce_native_visibility([owned, custom], {owned:("xfce4-appfinder",)}), 1)
            self.assertIn("NotShowIn=GNOME;KDE;ubuntu;", owned.read_text(encoding="utf-8"))
            self.assertNotIn("NotShowIn=", custom.read_text(encoding="utf-8"))

    def test_mask_changes_only_desktop_entry_group(self):
        original = ("[Desktop Entry]\nName=Application\nHidden=false\nNoDisplay=false\n"
                    "[Desktop Action Settings]\nName=Settings\nHidden=false\n")
        rewritten = menus.hidden_entry(original)
        self.assertEqual(rewritten.count("Hidden=true"), 1)
        self.assertEqual(rewritten.count("NoDisplay=true"), 1)
        self.assertTrue(rewritten.endswith("[Desktop Action Settings]\nName=Settings\nHidden=false\n"))
        with self.assertRaises(ValueError):
            menus.hidden_entry("[Other]\nHidden=false\n")

    def test_duplicate_desktop_ids_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            app_dir = Path(temp) / "apps"
            (app_dir / "nested").mkdir(parents=True)
            for path in (app_dir / "nested-app.desktop", app_dir / "nested/app.desktop"):
                path.write_text("[Desktop Entry]\nName=App\n", encoding="utf-8")
            with self.assertRaises(RuntimeError):
                menus.create_desktop_menus(app_dir, Path(temp) / "scoped", {})


if __name__ == "__main__":
    unittest.main()