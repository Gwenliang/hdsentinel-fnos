import os
import platform
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "server"))
import blockread  # noqa: E402
from store import Store  # noqa: E402


class BlockReadLogicTests(unittest.TestCase):
    def test_geometry_and_range(self):
        size = 16 * 1024 * 1024
        geo = blockread.geometry(size)
        self.assertEqual(geo["total_sectors"], 32768)
        self.assertEqual(geo["total_blocks"], 128)
        r = blockread.normalize_range(0, 32767, size, blockread.DEFAULT_BLOCK_SIZE)
        self.assertEqual(r["total_bytes"], size)
        self.assertEqual(r["total_blocks"], 128)
        with self.assertRaises(blockread.BlockReadError):
            blockread.normalize_range(0, 32768, size, blockread.DEFAULT_BLOCK_SIZE)
        with self.assertRaises(blockread.BlockReadError):
            blockread.normalize_range(5, 1, size, blockread.DEFAULT_BLOCK_SIZE)

    def test_bins(self):
        self.assertEqual(blockread._bin_key(0.1), "lt3")
        self.assertEqual(blockread._bin_key(2.9), "lt3")
        self.assertEqual(blockread._bin_key(3.0), "lt10")
        self.assertEqual(blockread._bin_key(9.9), "lt10")
        self.assertEqual(blockread._bin_key(10.0), "lt50")
        self.assertEqual(blockread._bin_key(50.0), "lt150")
        self.assertEqual(blockread._bin_key(150.0), "lt500")
        self.assertEqual(blockread._bin_key(500.0), "ge500")


@unittest.skipUnless(platform.system() == "Linux", "block-read I/O test requires Linux")
class BlockReadIoTest(unittest.TestCase):
    def test_read_regular_file(self):
        class FakeNotifier:
            def get_settings(self):
                return {}

            def wake(self):
                pass

        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "block.img")
            size = 16 * 1024 * 1024
            with open(path, "wb") as f:
                f.truncate(size)
            store = Store(os.path.join(td, "block.db"))
            scanner = blockread.BlockReadScanner(store, FakeNotifier(), "test")
            disk = {"id": "block-test", "path": path, "size": size, "model": "block.img"}
            scanner.start(disk, start_lba=0, end_lba=32767, timeout_ms=3000,
                          block_size=blockread.DEFAULT_BLOCK_SIZE, test_only=True)
            deadline = time.time() + 30
            latest = None
            while time.time() < deadline:
                st = scanner.status("block-test")
                if st.get("active"):
                    time.sleep(0.03)
                    continue
                latest = st.get("latest")
                if latest:
                    break
                time.sleep(0.03)
            self.assertIsNotNone(latest)
            self.assertEqual(latest["status"], "completed")
            self.assertEqual(latest["total_blocks"], 128)
            self.assertEqual(latest["blocks_done"], 128)
            self.assertEqual(sum(int(v) for v in latest["bins"].values()), 128)
            self.assertEqual(latest["errors"]["err"], 0)
            self.assertEqual(latest["errors"]["time"], 0)
            self.assertIn("LBA 块级读测报告", blockread.report_text(latest))
            store.close()


if __name__ == "__main__":
    unittest.main()
