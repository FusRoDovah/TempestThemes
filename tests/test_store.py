"""Shared theme folder tests. Each test uses its own temporary folder (never the real %APPDATA%)."""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))

from tempest_themes import (ConfigWatcher, ThemeError, ThemeStore, assigned_theme_id,  # noqa: E402
                            compatibility, load_theme)
from tempest_themes.store import default_config, normalize_config  # noqa: E402


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="tempest-test-"))
        self.home = ThemeStore("tempesthome", self.tmp)
        self.dl = ThemeStore("tempestdl", self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class Setup(StoreTest):
    def test_any_app_can_create_the_folder(self):
        self.dl.ensure()  # TempestHome never ran
        self.assertTrue(self.dl.config_path.is_file())
        self.assertEqual(len(self.dl.list_themes()), 12)
        self.assertEqual(self.dl.resolve().theme.id, "default")

    def test_ensure_is_safe_to_repeat(self):
        self.home.ensure()
        self.home.set_global("ultrakill")
        self.dl.ensure()
        self.assertEqual(self.dl.read_config()["global"], "ultrakill")

    def test_newer_bundled_version_refreshes_builtin_only(self):
        self.home.ensure()
        old = self.tmp / "themes" / "skyrim" / "theme.json"
        data = json.loads(old.read_text(encoding="utf-8"))
        data["version"] = "0.9.0"
        data["colors"]["primary"] = "#123456"
        old.write_text(json.dumps(data), encoding="utf-8")
        self.dl.ensure()
        self.assertEqual(load_theme(old.parent).data["colors"]["primary"], "#93C5FD")

    def test_newer_store_version_is_kept(self):
        self.home.ensure()
        f = self.tmp / "themes" / "skyrim" / "theme.json"
        data = json.loads(f.read_text(encoding="utf-8"))
        data["version"] = "9.0.0"
        data["colors"]["primary"] = "#123456"
        f.write_text(json.dumps(data), encoding="utf-8")
        self.dl.ensure()  # an older app must not downgrade themes shipped by a newer app
        self.assertEqual(load_theme(f.parent).data["colors"]["primary"], "#123456")

    def test_user_theme_with_builtin_id_is_never_overwritten(self):
        self.home.ensure()
        f = self.tmp / "themes" / "retrowave" / "theme.json"
        data = json.loads(f.read_text(encoding="utf-8"))
        data["builtIn"] = False
        data["version"] = "0.0.1"
        f.write_text(json.dumps(data), encoding="utf-8")
        self.dl.ensure()
        self.assertFalse(load_theme(f.parent).data["builtIn"])


class ModesAndPrecedence(StoreTest):
    def setUp(self):
        super().setUp()
        self.home.ensure()

    def test_global_with_overrides_is_default(self):
        self.assertEqual(self.home.read_config()["mode"], "global-with-overrides")

    def test_override_beats_global(self):
        self.home.set_global("retrowave")
        self.home.set_app_theme("skyrim", app_id="tempestdl")
        self.assertEqual(self.dl.resolve().theme.id, "skyrim")
        self.assertEqual(self.dl.resolve().reason, "override")
        self.assertEqual(self.home.resolve().theme.id, "retrowave")

    def test_override_does_not_change_other_apps(self):
        self.dl.set_app_theme("ultrakill")
        self.assertEqual(self.home.resolve().theme.id, "default")

    def test_global_mode_ignores_overrides_but_keeps_them(self):
        self.dl.set_app_theme("skyrim")
        self.home.set_global("oblivion")
        self.home.set_mode("global")
        self.assertEqual(self.dl.resolve().theme.id, "oblivion")
        self.home.set_mode("global-with-overrides")
        self.assertEqual(self.dl.resolve().theme.id, "skyrim")  # restored

    def test_individual_mode(self):
        self.home.set_mode("individual")
        self.home.set_global("oblivion")
        self.assertEqual(self.dl.resolve().theme.id, "default")
        self.assertEqual(self.dl.resolve().reason, "app-default")
        self.dl.set_app_theme("silver-wolf")
        self.assertEqual(self.dl.resolve().theme.id, "silver-wolf")

    def test_follow_global_again(self):
        self.home.set_global("retrowave")
        self.dl.set_app_theme("skyrim")
        self.dl.set_app_theme(None)
        self.assertEqual(self.dl.resolve().theme.id, "retrowave")
        self.assertEqual(self.dl.read_config()["apps"]["tempestdl"]["theme"], "skyrim")  # remembered

    def test_unknown_theme_rejected(self):
        with self.assertRaises(ValueError):
            self.home.set_global("does-not-exist")
        with self.assertRaises(ValueError):
            self.home.set_mode("chaos")

    def test_recent_themes(self):
        self.home.set_global("retrowave")
        self.home.set_global("skyrim")
        self.home.set_global("retrowave")
        self.assertEqual(self.home.read_config()["recent"][:2], ["retrowave", "skyrim"])


class Fallbacks(StoreTest):
    def test_works_with_no_folder_at_all(self):
        store = ThemeStore("tempestdl", self.tmp / "missing")
        r = store.resolve()
        self.assertEqual((r.theme.id, r.source), ("default", "bundled"))

    def test_corrupt_config_is_ignored(self):
        self.home.ensure()
        self.home.config_path.write_text("{ not json", encoding="utf-8")
        self.assertEqual(self.dl.resolve().theme.id, "default")

    def test_bad_values_in_config_are_dropped(self):
        cfg = normalize_config({"mode": "x", "global": "../evil", "apps": {"Bad App": {}, "tempestdl": {"theme": 5, "override": "yes"}}})
        self.assertEqual(cfg["mode"], "global-with-overrides")
        self.assertEqual(cfg["global"], "default")
        self.assertEqual(cfg["apps"], {"tempestdl": {}})
        self.assertEqual(normalize_config(None), default_config())

    def test_last_good_used_when_theme_breaks(self):
        self.home.ensure()
        imported = self._import_custom("neon-test")
        self.dl.set_app_theme(imported.id)
        self.assertEqual(self.dl.resolve().theme.id, "neon-test")
        (self.tmp / "themes" / "neon-test" / "theme.json").write_text("broken", encoding="utf-8")
        r = self.dl.resolve()
        self.assertEqual((r.theme.id, r.source), ("neon-test", "last-good"))

    def test_bundled_used_when_store_copy_broken(self):
        self.home.ensure()
        self.home.set_global("skyrim")
        (self.tmp / "themes" / "skyrim" / "motif.svg").write_text("<svg><script/></svg>", encoding="utf-8")
        r = self.dl.resolve()
        self.assertEqual((r.theme.id, r.source), ("skyrim", "bundled"))

    def _import_custom(self, theme_id: str):
        f = self.tmp / "x.tempest-theme"
        self.home.export_theme("retrowave", f)
        payload = json.loads(f.read_text(encoding="utf-8"))
        payload["theme"]["id"] = theme_id
        payload["theme"]["name"] = "Neon Test"
        f.write_text(json.dumps(payload), encoding="utf-8")
        return self.home.import_theme(f)


class ImportExport(StoreTest):
    def setUp(self):
        super().setUp()
        self.home.ensure()
        self.file = self.tmp / "out.tempest-theme"

    def test_round_trip_gets_new_id_and_is_not_builtin(self):
        self.home.export_theme("retrowave", self.file)
        theme = self.home.import_theme(self.file)
        self.assertEqual(theme.id, "retrowave-2")
        self.assertFalse(theme.data["builtIn"])
        self.assertEqual(load_theme(self.tmp / "themes" / "retrowave").data["builtIn"], True)  # untouched

    def test_import_rejects_dangerous_motif(self):
        self.home.export_theme("default", self.file)
        payload = json.loads(self.file.read_text(encoding="utf-8"))
        payload["theme"]["id"] = "evil"
        payload["theme"]["motifSvg"] = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 900"><script>x</script></svg>'
        self.file.write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaises(ThemeError):
            self.home.import_theme(self.file)
        self.assertFalse((self.tmp / "themes" / "evil").exists())

    def test_import_rejects_garbage(self):
        for content in (b"\x00\x01", b"[]", b'{"tempestThemeFile": 2, "theme": {}}', b"x" * (600 * 1024)):
            self.file.write_bytes(content)
            with self.subTest(content=content[:20]):
                with self.assertRaises(ThemeError):
                    self.home.import_theme(self.file)

    def test_builtin_cannot_be_deleted_custom_can(self):
        with self.assertRaises(ValueError):
            self.home.delete_theme("default")
        self.home.export_theme("default", self.file)
        t = self.home.import_theme(self.file)
        self.home.delete_theme(t.id)
        self.assertFalse((self.tmp / "themes" / t.id).exists())


class Concurrency(StoreTest):
    def test_parallel_writers_do_not_corrupt_config(self):
        self.home.ensure()
        apps = [ThemeStore(f"app-{i}", self.tmp) for i in range(6)]
        errors = []

        def work(store):
            try:
                for _ in range(10):
                    store.set_app_theme("skyrim")
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=work, args=(s,)) for s in apps]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        cfg = json.loads(self.home.config_path.read_text(encoding="utf-8"))
        self.assertEqual(len(cfg["apps"]), 6)


class Watcher(StoreTest):
    def test_change_is_noticed(self):
        self.home.ensure()
        seen = threading.Event()
        got = []
        w = ConfigWatcher(self.dl, lambda r: (got.append(r.theme.id), seen.set()), interval=0.05)
        w.start()
        try:
            threading.Event().wait(0.2)
            self.home.set_global("ultrakill")
            self.assertTrue(seen.wait(3))
            self.assertEqual(got[-1], "ultrakill")
        finally:
            w.stop()


class Compatibility(unittest.TestCase):
    def test_reports(self):
        t = load_theme(ROOT / "themes" / "retrowave")
        full = compatibility(t.data, ["colors", "shape", "typography", "motif", "motif-animation", "transparency"], t.animations)
        self.assertEqual(full["status"], "full")
        part = compatibility(t.data, ["colors"], t.animations)
        self.assertEqual(part["status"], "partial")
        self.assertIn("motif", part["unsupported"])
        self.assertEqual(compatibility(t.data, [], t.animations)["status"], "none")

    def test_assigned_theme_id_pure(self):
        cfg = default_config()
        self.assertEqual(assigned_theme_id(cfg, "x"), ("default", "global"))


if __name__ == "__main__":
    unittest.main()


class Saving(StoreTest):
    """Theme editors (TempestHome's Theme Creator) save custom themes through save_theme()."""

    def setUp(self):
        super().setUp()
        self.home.ensure()
        base = load_theme(self.tmp / "themes" / "default")
        self.data = dict(base.data)
        self.motif = (base.folder / "motif.svg").read_text(encoding="utf-8")

    def test_new_theme_gets_a_free_id_and_is_valid_everywhere(self):
        self.data["id"] = self.home.new_theme_id("Default")  # taken by the built-in
        self.assertEqual(self.data["id"], "default-2")
        self.data["name"] = "My Default"
        saved = self.home.save_theme(self.data, self.motif)
        self.assertFalse(saved.data["builtIn"])
        self.assertIn("default-2", [t.id for t in self.dl.list_themes()])
        self.dl.set_global("default-2")
        self.assertEqual(self.dl.resolve().theme.id, "default-2")
        self.assertEqual(self.home.new_theme_id("Ünïcode Name!"), "n-code-name")

    def test_builtin_themes_are_never_changed(self):
        self.data["colors"] = dict(self.data["colors"], primary="#FF0000")
        with self.assertRaises(ThemeError):
            self.home.save_theme(self.data, self.motif)
        self.assertEqual(load_theme(self.tmp / "themes" / "default").data["colors"]["primary"], "#00E5FF")

    def test_saving_again_keeps_history_and_versions_can_be_read(self):
        self.data.update(id="mine", name="Mine")
        self.home.save_theme(self.data, self.motif)
        self.assertEqual(self.home.theme_history("mine"), [])
        second = dict(self.data, name="Mine 2", colors=dict(self.data["colors"], primary="#123456"))
        second.pop("motif")
        self.home.save_theme(second)
        self.assertFalse((self.tmp / "themes" / "mine" / "motif.svg").exists())
        history = self.home.theme_history("mine")
        self.assertEqual([h["name"] for h in history], ["Mine"])
        data, motif = self.home.read_version("mine", history[0]["version"])
        self.assertEqual(data["colors"]["primary"], "#00E5FF")
        self.assertEqual(motif, self.motif)
        self.home.save_theme(data, motif)   # restoring is saving an old version again
        self.assertEqual(load_theme(self.tmp / "themes" / "mine").data["name"], "Mine")
        self.assertEqual(len(self.home.theme_history("mine")), 2)
        with self.assertRaises(ValueError):
            self.home.read_version("mine", "../../theme-config")
        self.home.delete_theme("mine")
        self.assertEqual(self.home.theme_history("mine"), [])

    def test_invalid_themes_and_motifs_are_refused_before_writing(self):
        bad = dict(self.data, id="bad", name="Bad", colors=dict(self.data["colors"], primary="red"))
        with self.assertRaises(ThemeError):
            self.home.save_theme(bad, self.motif)
        evil = dict(self.data, id="evil", name="Evil")
        with self.assertRaises(ThemeError):
            self.home.save_theme(evil, '<svg xmlns="http://www.w3.org/2000/svg"><script>x</script></svg>')
        with self.assertRaises(ThemeError):
            self.home.save_theme(dict(self.data, id="nomotif", name="No motif"))   # names a motif, none given
        self.assertFalse(any((self.tmp / "themes" / n).exists() for n in ("bad", "evil", "nomotif")))
