import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "server"))
from store import Store  # noqa: E402


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(str(Path(self.tmp.name) / "test.db"))

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_history_and_downsampling(self):
        now = time.time()
        for i in range(1000):
            self.store.add_sample(now - 1000 + i, "disk1", 30 + i % 5, 100 - i * 0.02, "ok")
        self.store.add_sample(now, "disk2", 40, 90, "warn")
        points = self.store.history("disk1", 1, max_points=120)
        self.assertGreater(len(points), 50)
        self.assertLessEqual(len(points), 120)
        self.assertTrue(all(p["temp"] is not None for p in points))
        self.assertEqual(self.store.last_sample("disk2")["status"], "warn")

    def test_events_and_pending(self):
        eid = self.store.add_event(time.time(), "warn", "status", "标题", "内容", "disk1", notify=True)
        pending = self.store.pending_events()
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["id"], eid)
        self.store.mark_event(eid, True, "")
        self.assertEqual(self.store.pending_events(), [])
        self.assertEqual(self.store.events(limit=10)[0]["title"], "标题")

    def test_event_retry_backoff(self):
        eid = self.store.add_event(time.time(), "crit", "fault", "故障", "内容", "disk1", notify=True)
        self.store.mark_event_retry(eid, "timeout", 3, int(time.time()) + 300)
        self.assertEqual(self.store.pending_events(), [])
        self.store.mark_event_retry(eid, "timeout", 6, 0)
        pending = self.store.pending_events()
        self.assertEqual(pending[0]["id"], eid)
        self.assertEqual(pending[0]["notify_attempts"], 6)

    def test_prune(self):
        old = time.time() - 3 * 86400
        self.store.add_sample(old, "disk1", 30, 100, "ok")
        self.store.add_sample(time.time(), "disk1", 31, 99, "ok")
        self.store.prune(1)
        rows = self.store.export_rows("disk1", 24 * 365)
        self.assertEqual(len(rows), 1)
        self.assertGreater(rows[0]["ts"], old + 86400)

    def test_snapshots_and_prune(self):
        now = time.time()
        self.store.add_snapshot(now - 10 * 86400, False, False, [{"key": "old"}], {}, {})
        self.store.add_snapshot(now, True, False, [{"key": "new"}], {}, {})
        self.store.add_snapshot(now, True, True, [], {}, {})
        self.assertEqual(self.store.snapshot_count(), 3)
        self.assertEqual(len(self.store.snapshots(limit=2)), 2)
        self.assertEqual(self.store.latest_snapshot()["nochange"], 1)
        self.assertEqual(self.store.latest_snapshot(full_only=True)["disks"][0]["key"], "new")
        self.store.prune_snapshots(keep_days=1, keep_max=1)
        remaining = self.store.snapshots(all_items=True)
        self.assertEqual(len(remaining), 2)
        self.assertEqual(remaining[0]["nochange"], 1)

    def test_alert_state_and_meta(self):
        self.assertEqual(self.store.load_alert_state(), {})
        self.store.save_alert_state("d1", "uncorr", 5, "bad", 1)
        self.assertEqual(self.store.load_alert_state()["d1"]["kind"], "uncorr")
        self.store.set_meta("fault_alert_inited", "1")
        self.assertEqual(self.store.get_meta("fault_alert_inited"), "1")
        self.store.clear_alert_state({"other"})
        self.assertEqual(self.store.load_alert_state(), {})
        self.store.save_alert_state("d2", "", 0, "", 1)
        self.assertEqual(self.store.load_alert_state(), {})


if __name__ == "__main__":
    unittest.main()
