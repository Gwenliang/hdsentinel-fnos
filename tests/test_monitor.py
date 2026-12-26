import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "server"))
import monitor as monitor_mod  # noqa: E402
import smart  # noqa: E402
from store import Store  # noqa: E402

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "sas_6tb.json"


class FakeNotifier:
    def __init__(self):
        self.wakes = 0

    def wake(self):
        self.wakes += 1


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(str(Path(self.tmp.name) / "monitor.db"))
        self.settings = {
            "interval": 60,
            "retain_days": 30,
            "avoid_spinup": True,
            "repeat_min": 360,
            "notify_recover": True,
            "health_warn": 60,
            "health_crit": 30,
            "temp_warn": {"hdd": 50, "ssd": 60, "nvme": 65},
            "temp_crit": {"hdd": 60, "ssd": 70, "nvme": 75},
            "pushplus_token": "",
            "webhook_url": "http://127.0.0.1:9/hook",
            "auth_password": "",
        }
        self.notifier = FakeNotifier()
        self.monitor = monitor_mod.Monitor(str(ROOT), self.settings, self.store, self.notifier)
        self.monitor.smartctl = "smartctl"
        self.device = {
            "path": "/dev/sda", "type": None, "snapshot": None,
            "size": 6001175126016, "model": "TEST", "serial": "TEST",
        }

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def _scan_with(self, j):
        with mock.patch.object(smart, "discover_devices", return_value=[self.device]), \
                mock.patch.object(smart, "read_smart", return_value=copy.deepcopy(j)):
            self.monitor.scan()

    def test_status_transition_and_recovery(self):
        base = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self._scan_with(base)
        self.assertEqual(len(self.monitor.overview()["disks"]), 1)
        self.assertEqual(self.monitor.overview()["summary"]["ok"], 1)
        self.assertEqual(self.store.events(), [])

        hot = copy.deepcopy(base)
        hot["temperature"]["current"] = 70
        self._scan_with(hot)
        self.assertEqual(self.monitor.overview()["summary"]["crit"], 1)
        events = self.store.events()
        self.assertTrue(any(e["level"] == "crit" and "良好" in e["title"] and "危险" in e["title"] for e in events))
        self.assertTrue(any(e["notify"] == 1 for e in events))
        self.assertGreaterEqual(self.notifier.wakes, 1)

        cool = copy.deepcopy(base)
        self._scan_with(cool)
        self.assertEqual(self.monitor.overview()["summary"]["ok"], 1)
        events = self.store.events()
        self.assertTrue(any("危险 → 良好" in e["title"] for e in events))

    def test_standby_is_reported_without_alert(self):
        with mock.patch.object(smart, "discover_devices", return_value=[self.device]), \
                mock.patch.object(smart, "read_smart", return_value={"_standby": True}):
            self.monitor.scan()
        disks = self.monitor.overview()["disks"]
        self.assertEqual(disks[0]["status"], "standby")
        self.assertIsNone(disks[0]["health"])
        self.assertEqual(self.store.events(), [])

    def test_official_health_overrides_primary_and_source(self):
        disk = {
            "path": "/dev/sda", "kind": "hdd", "status": "ok",
            "health": 100, "health_notes": [], "warnings": [],
        }
        self.monitor._apply_official_health(
            disk, {"/dev/sda": {"health": 50, "temperature": 30}}, self.settings
        )
        self.assertEqual(disk["health"], 50)
        self.assertEqual(disk["health_heuristic"], 100)
        self.assertEqual(disk["health_source"], "hdsentinel")
        self.assertEqual(disk["status"], "warn")
        self.assertTrue(any("HDSentinel" in w for w in disk["warnings"]))

    def test_official_nvme_controller_maps_to_namespace(self):
        self.assertEqual(
            self.monitor._official_entry(
                {"path": "/dev/nvme0n1"}, {"/dev/nvme0": {"health": 100}}
            ),
            {"health": 100},
        )

    def test_unknown_disk_keeps_error(self):
        with mock.patch.object(smart, "discover_devices", return_value=[self.device]), \
                mock.patch.object(smart, "read_smart", side_effect=smart.SmartError("boom")):
            self.monitor.scan()
        disk = self.monitor.overview()["disks"][0]
        self.assertEqual(disk["status"], "unknown")
        self.assertIn("boom", disk["error"])


if __name__ == "__main__":
    unittest.main()
