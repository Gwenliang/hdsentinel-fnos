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


class FaultAlertTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(str(Path(self.tmp.name) / "fault.db"))
        self.settings = {
            "interval": 60,
            "retain_days": 30,
            "avoid_spinup": True,
            "repeat_min": 360,
            "notify_recover": True,
            "health_warn": 60,
            "health_crit": 30,
            "snapshot_auto_hours": 6,
            "snapshot_keep_days": 180,
            "snapshot_keep_max": 500,
            "temp_warn": {"hdd": 50, "ssd": 60, "nvme": 65},
            "temp_crit": {"hdd": 60, "ssd": 70, "nvme": 75},
            "pushplus_token": "",
            "webhook_url": "http://127.0.0.1:9/hook",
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

    def _with_uncorrected(self, count):
        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        data["scsi_error_counter_log"]["read"]["total_uncorrected_errors"] = count
        return data

    def test_first_baseline_is_silent_then_new_fault_and_worse(self):
        self._scan_with(self._with_uncorrected(5))
        self.assertEqual([e for e in self.store.events() if e["kind"] == "fault"], [])
        self._scan_with(self._with_uncorrected(5))
        self.assertEqual([e for e in self.store.events() if e["kind"] == "fault"], [])
        self._scan_with(self._with_uncorrected(7))
        faults = [e for e in self.store.events() if e["kind"] == "fault"]
        self.assertEqual(len(faults), 1)
        self.assertIn("恶化", faults[0]["title"])
        self.assertEqual(faults[0]["notify"], 1)
        self.assertGreaterEqual(self.notifier.wakes, 1)

    def test_new_fault_status_notify_is_suppressed_then_recovery(self):
        self._scan_with(json.loads(FIXTURE.read_text(encoding="utf-8")))
        self.assertEqual(self.store.events(), [])
        self._scan_with(self._with_uncorrected(5))
        events = self.store.events()
        faults = [e for e in events if e["kind"] == "fault"]
        statuses = [e for e in events if e["kind"] == "status"]
        self.assertEqual(len(faults), 1)
        self.assertEqual(faults[0]["notify"], 1)
        self.assertTrue(any(e["notify"] == 0 for e in statuses))

        self._scan_with(self._with_uncorrected(5))
        self.assertEqual(len([e for e in self.store.events() if e["kind"] == "fault"]), 1)

        self._scan_with(self._with_uncorrected(7))
        worse = [e for e in self.store.events() if e["kind"] == "fault"]
        self.assertEqual(len(worse), 2)
        self.assertIn("恶化", worse[0]["title"])

        self._scan_with(self._with_uncorrected(0))
        recovered = [e for e in self.store.events() if e["kind"] == "fault_recover"]
        self.assertEqual(len(recovered), 1)
        self.assertEqual(recovered[0]["notify"], 1)
        self.assertIn("故障已恢复", recovered[0]["title"])
        self.assertEqual(self.monitor._fault_state, {})

    def test_fault_state_survives_monitor_restart(self):
        self._scan_with(json.loads(FIXTURE.read_text(encoding="utf-8")))
        self._scan_with(self._with_uncorrected(5))
        self.assertEqual(len([e for e in self.store.events() if e["kind"] == "fault"]), 1)
        restarted = monitor_mod.Monitor(str(ROOT), self.settings, self.store, self.notifier)
        restarted.smartctl = "smartctl"
        with mock.patch.object(smart, "discover_devices", return_value=[self.device]), \
                mock.patch.object(smart, "read_smart", return_value=self._with_uncorrected(5)):
            restarted.scan()
        self.assertEqual(len([e for e in self.store.events() if e["kind"] == "fault"]), 1)

    def test_auto_snapshot_nochange_and_manual_snapshot(self):
        self._scan_with(json.loads(FIXTURE.read_text(encoding="utf-8")))
        first = self.store.latest_snapshot()
        self.assertIsNotNone(first)
        self.assertFalse(first["nochange"])
        self.monitor._save_snapshot(
            self.monitor.disks, self.monitor.last_scan or 1, self.settings, auto=True
        )
        latest = self.store.latest_snapshot()
        self.assertTrue(latest["nochange"])
        manual = self.monitor.snapshot_now()
        self.assertFalse(manual["nochange"])
        self.assertEqual(len(manual["disks"]), 1)


if __name__ == "__main__":
    unittest.main()
