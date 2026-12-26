import json
import os
import platform
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "server"))
import badsector  # noqa: E402
from store import Store  # noqa: E402


class BadSectorLogicTests(unittest.TestCase):
    def test_geometry_and_ranges(self):
        size = 512_110_190_592
        geo = badsector.geometry(size)
        self.assertGreater(geo["total_cylinders"], 62000)
        self.assertEqual(geo["cylinder_bytes"], 8_225_280)
        r = badsector.normalize_range("cylinder", 0, 1, size)
        self.assertEqual(r["start_byte"], 0)
        self.assertEqual(r["end_byte"], 2 * 8_225_280)
        r = badsector.normalize_range("sector", 0, 16064, size)
        self.assertEqual(r["start_cylinder"], 0)
        self.assertEqual(r["end_cylinder"], 0)
        r = badsector.normalize_range("mb", 0, 0, size)
        self.assertEqual(r["start_byte"], 0)
        self.assertEqual(r["end_byte"], 8_225_280)
        with self.assertRaises(badsector.BadSectorError):
            badsector.normalize_range("sector", 5, 1, size)

    def test_classification(self):
        b = 100
        self.assertEqual(badsector.thresholds_for_b(b), (20.0, 100.0, 200.0, 300.0, 400.0, 600.0))
        self.assertEqual(badsector.thresholds_for_b(345), (69.0, 345.0, 690.0, 1035.0, 1380.0, 2070.0))
        self.assertEqual(badsector.classify_ms(1, None, 3000, b), "excellent")
        self.assertEqual(badsector.classify_ms(20, None, 3000, b), "excellent")
        self.assertEqual(badsector.classify_ms(21, None, 3000, b), "good")
        self.assertEqual(badsector.classify_ms(100, None, 3000, b), "good")
        self.assertEqual(badsector.classify_ms(101, None, 3000, b), "normal")
        self.assertEqual(badsector.classify_ms(201, None, 3000, b), "fair")
        self.assertEqual(badsector.classify_ms(301, None, 3000, b), "poor")
        self.assertEqual(badsector.classify_ms(401, None, 3000, b), "serious")
        self.assertEqual(badsector.classify_ms(601, None, 3000, b), "serious")
        self.assertEqual(badsector.classify_ms(900, None, 3000, b), "serious")
        self.assertEqual(badsector.classify_ms(900, None, 500, b), "damaged")
        self.assertEqual(badsector.classify_ms(1, OSError("boom"), 3000, b), "damaged")

    def test_default_b_by_device(self):
        self.assertEqual(badsector.default_b_ms({"protocol": "NVME", "kind": "nvme"}), 80.0)
        self.assertEqual(badsector.default_b_ms({"protocol": "SCSI", "kind": "hdd"}), 345.0)
        self.assertEqual(badsector.default_b_ms({"interface": "USB", "kind": "hdd"}), 480.0)
        self.assertEqual(badsector.default_b_ms({"interface": "USB", "kind": "ssd"}), 1047.0)
        self.assertEqual(badsector.default_b_ms({"protocol": "ATA", "kind": "ssd"}), 80.0)
        self.assertEqual(badsector.default_b_ms({}), 480.0)


@unittest.skipUnless(platform.system() == "Linux", "buffered disk read test requires Linux")
class BadSectorIoTest(unittest.TestCase):
    def test_detect_and_repair_regular_file(self):
        class FakeNotifier:
            def get_settings(self):
                return {}

            def wake(self):
                pass

        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "bad.img")
            size = 16 * 1024 * 1024
            with open(path, "wb") as f:
                f.truncate(size)
            store = Store(os.path.join(td, "bad.db"))
            scanner = badsector.BadSectorScanner(store, FakeNotifier(), "test")
            disk = {"id": "bad-test", "path": path, "size": size, "model": "bad.img"}

            def wait_done(timeout=30):
                deadline = time.time() + timeout
                while time.time() < deadline:
                    st = scanner.status("bad-test")
                    if st.get("active"):
                        time.sleep(0.03)
                        continue
                    if st.get("latest"):
                        return st["latest"]
                    time.sleep(0.03)
                self.fail("bad-sector task did not finish")

            scanner.start(disk, unit="cylinder", start=0, end=2,
                          timeout_ms=3000, accurate=False, prevent_sleep=False,
                          slow_threshold_ms=0, test_only=True)
            res = wait_done()
            self.assertEqual(res["status"], "completed")
            self.assertEqual(res["phase"], "detect")
            self.assertEqual(res["b_ms"], 480.0)
            self.assertEqual(res["slow_threshold_ms"], 1920)
            self.assertEqual(sum(int(v) for v in (res["counts"] or {}).values()), 3)
            self.assertEqual(res["bad_count"], 0)

            # Seed a completed detection with a damaged cylinder and repair it.
            tid = store.badsector_create(
                disk_id="bad-test", device=path, model="bad.img", unit="cylinder",
                start_value=0, end_value=2, start_cylinder=0, end_cylinder=2,
                start_byte=0, end_byte=size, timeout_ms=3000, accurate=False,
                prevent_sleep=False, slow_threshold_ms=0,
                total_cylinders=3, total_bytes=size,
            )
            details = [{
                "cylinder": 0, "lba_start": 0, "sectors": badsector.SECTORS_PER_CYLINDER,
                "bytes": badsector.CYLINDER_BYTES, "elapsed_ms": 4000.0,
                "class": "damaged", "bad": True, "error": "simulated", "repair": "",
            }]
            store.badsector_update(
                tid, status="completed", phase="detect", bad_count=1,
                counts=json.dumps({"damaged": 1}), details=json.dumps(details),
                message="simulated",
            )
            scanner.repair(disk, include_slow=False, test_only=True)
            res = wait_done()
            self.assertEqual(res["phase"], "repair")
            self.assertEqual(res["status"], "completed")
            self.assertEqual(res["repaired_count"], 1)
            self.assertEqual(res["details"][0]["repair"], "repaired")
            store.close()


if __name__ == "__main__":
    unittest.main()
