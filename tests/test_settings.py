import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "server"))
import app  # noqa: E402


class SettingsTests(unittest.TestCase):
    def test_merge_validation(self):
        base = dict(app.DEFAULT_SETTINGS)
        base["temp_warn"] = dict(app.DEFAULT_SETTINGS["temp_warn"])
        base["temp_crit"] = dict(app.DEFAULT_SETTINGS["temp_crit"])
        out = app.merge_settings(base, {
            "interval": 120,
            "temp_warn": {"hdd": 52},
            "temp_crit": {"hdd": 62},
            "snapshot_auto_hours": 24,
            "snapshot_keep_days": 90,
            "snapshot_keep_max": 300,
            "pushplus_token": "tok",
        })
        self.assertEqual(out["interval"], 120)
        self.assertEqual(out["snapshot_auto_hours"], 24)
        self.assertEqual(out["snapshot_keep_days"], 90)
        self.assertEqual(out["snapshot_keep_max"], 300)
        self.assertEqual(out["temp_warn"]["hdd"], 52)
        self.assertEqual(out["temp_crit"]["hdd"], 62)
        self.assertEqual(out["pushplus_token"], "tok")
        with self.assertRaises(ValueError):
            app.merge_settings(base, {"temp_crit": {"hdd": 50}})
        with self.assertRaises(ValueError):
            app.merge_settings(base, {"interval": 5})
        with self.assertRaises(ValueError):
            app.merge_settings(base, {"snapshot_auto_hours": 5})
        with self.assertRaises(ValueError):
            app.merge_settings(base, {"webhook_url": "ftp://bad"})

    def test_public_settings_does_not_leak_secrets(self):
        s = dict(app.DEFAULT_SETTINGS)
        s["pushplus_token"] = "secret-token"
        s["destructive_password"] = "secret-pass"
        public = app.public_settings(s)
        self.assertNotIn("pushplus_token", public)
        self.assertNotIn("destructive_password", public)
        self.assertTrue(public["pushplus_configured"])
        self.assertTrue(public["destructive_password_configured"])

    def test_clear_and_replace(self):
        base = dict(app.DEFAULT_SETTINGS)
        base["pushplus_token"] = "old"
        base["destructive_password"] = "oldpass"
        out = app.merge_settings(base, {"clear_pushplus": True, "clear_destructive_password": True})
        self.assertEqual(out["pushplus_token"], "")
        self.assertEqual(out["destructive_password"], "")
        out = app.merge_settings(base, {"pushplus_token": "new", "destructive_password": "newpass"})
        self.assertEqual(out["pushplus_token"], "new")
        self.assertEqual(out["destructive_password"], "newpass")


if __name__ == "__main__":
    unittest.main()
