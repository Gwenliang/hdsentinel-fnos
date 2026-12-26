import errno
import hashlib
import os
import platform
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "server"))
import surface  # noqa: E402
from store import Store  # noqa: E402


class SurfaceLogicTests(unittest.TestCase):
    def test_boundaries_cover_device(self):
        total = 14_000_519_643_136
        b = surface.block_boundaries(total)
        self.assertEqual(len(b), 10001)
        self.assertEqual(b[0], 0)
        self.assertEqual(b[-1], (total // 4096) * 4096)
        self.assertTrue(all(b[i] <= b[i + 1] for i in range(10000)))
        self.assertGreater(b[7500], 0)

    def test_order(self):
        self.assertEqual(surface.ordered_blocks(3, 7, "sequential"), [3, 4, 5, 6, 7])
        self.assertEqual(surface.ordered_blocks(3, 7, "backward"), [7, 6, 5, 4, 3])
        self.assertEqual(surface.ordered_blocks(3, 7, "butterfly"), [3, 7, 4, 6, 5])
        import random
        r = surface.ordered_blocks(0, 99, "random", random.Random(1))
        self.assertEqual(sorted(r), list(range(100)))

    def test_lsblk_usage(self):
        raw = {"blockdevices": [{
            "name": "sdb", "path": "/dev/sdb", "type": "disk", "mountpoints": [None],
            "fstype": None,
        }]}
        self.assertFalse(surface.inspect_lsblk(raw, "/dev/sdb")["blocked"])

        mounted = {"blockdevices": [{
            "name": "sda", "path": "/dev/sda", "type": "disk", "mountpoints": [None],
            "fstype": None, "children": [{
                "name": "sda1", "path": "/dev/sda1", "type": "part",
                "mountpoints": ["/vol2"], "fstype": "ext4",
            }],
        }]}
        u = surface.inspect_lsblk(mounted, "/dev/sda")
        self.assertTrue(u["blocked"])
        self.assertIn("/vol2", u["mountpoints"])

        raid = {"blockdevices": [{
            "name": "sda", "path": "/dev/sda", "type": "disk", "mountpoints": [None],
            "fstype": None, "children": [{
                "name": "sda1", "path": "/dev/sda1", "type": "part",
                "mountpoints": [None], "fstype": "linux_raid_member",
            }],
        }]}
        self.assertTrue(surface.inspect_lsblk(raid, "/dev/sda")["blocked"])

        virtual = {"blockdevices": [{
            "name": "sda", "path": "/dev/sda", "type": "disk", "mountpoints": [None],
            "fstype": None, "children": [{
                "name": "md1", "path": "/dev/md1", "type": "raid1",
                "mountpoints": [None], "fstype": "LVM2_member",
            }],
        }]}
        self.assertTrue(surface.inspect_lsblk(virtual, "/dev/sda")["blocked"])

    def test_host_mountinfo_merge(self):
        lines = [
            "33 1 8:2 / / rw,relatime shared:1 - ext4 /dev/sda2 rw",
            "499 33 8:32 / /vol1/1000/HC620 rw - f2fs /dev/sdc rw",
            "571 33 259:1 / /vol1/My\\040Disk rw - vfat /dev/nvme0n1p1 rw",
            "26 33 0:6 / /dev rw - devtmpfs udev rw",
        ]
        names = {"8:2": "sda2", "8:32": "sdc", "259:1": "nvme0n1p1"}
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "mountinfo")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("\n".join(lines) + "\n")
            mounts = surface.read_host_mountinfo(path, resolver=lambda mm: names.get(mm))
        self.assertNotIn("0:6", mounts)
        data = {"blockdevices": [
            {"name": "sda", "path": "/dev/sda", "type": "disk", "mountpoints": [None],
             "fstype": None, "children": [
                 {"name": "sda2", "path": "/dev/sda2", "type": "part",
                  "mountpoints": [None], "fstype": None}]},
            {"name": "sdc", "path": "/dev/sdc", "type": "disk",
             "mountpoints": [None], "fstype": None},
            {"name": "nvme0n1", "path": "/dev/nvme0n1", "type": "disk",
             "mountpoints": [None], "fstype": None, "children": [
                 {"name": "nvme0n1p1", "path": "/dev/nvme0n1p1", "type": "part",
                  "mountpoints": [None], "fstype": None}]},
        ]}
        surface.merge_host_mountinfo(data, mounts)
        self.assertTrue(surface.inspect_lsblk(data, "/dev/sda")["blocked"])
        sdc = surface.inspect_lsblk(data, "/dev/sdc")
        self.assertTrue(sdc["blocked"])
        self.assertIn("/vol1/1000/HC620", sdc["mountpoints"])
        nvme = surface.inspect_lsblk(data, "/dev/nvme0n1")
        self.assertTrue(nvme["blocked"])
        self.assertIn("/vol1/My Disk", nvme["mountpoints"])

    def test_start_validation_before_io(self):
        class FakeNotifier:
            def get_settings(self):
                return {}

        with tempfile.TemporaryDirectory() as td:
            store = Store(os.path.join(td, "x.db"))
            tester = surface.SurfaceTester(store, FakeNotifier())
            disk = {"id": "x", "path": os.path.join(td, "missing.bin"), "size": 1 << 20, "model": "x"}
            with self.assertRaises(surface.SurfacePermission):
                tester.start(disk, "write", confirm="", test_only=True)
            with self.assertRaises(surface.SurfacePermission):
                tester.start(disk, "write", confirm="WRONG", test_only=True)
            with self.assertRaises(surface.SurfacePermission):
                tester.start(disk, "repair", confirm="", test_only=True)
            with self.assertRaises(surface.SurfacePermission):
                tester.start(disk, "quick", confirm="", test_only=True)
            with self.assertRaises(surface.SurfaceError):
                tester.start(disk, "quick", confirm="REPAIR", test_only=True)
            with self.assertRaises(surface.SurfaceError):
                tester.start(disk, "read", start_block=9, end_block=1, test_only=True)
            with self.assertRaises(surface.SurfaceError):
                tester.start(disk, "bogus", test_only=True)
            store.close()


@unittest.skipUnless(platform.system() == "Linux", "raw direct-I/O test requires Linux")
class SurfaceIoTest(unittest.TestCase):
    def test_write_refresh_read_on_regular_file(self):
        if not all(hasattr(os, name) for name in ("preadv", "pwritev", "O_DIRECT")):
            self.skipTest("Linux direct-I/O syscalls are unavailable")

        class FakeNotifier:
            def get_settings(self):
                return {}

            def wake(self):
                pass

        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "surface.bin")
            size = 16 * 1024 * 1024
            with open(path, "wb") as f:
                f.truncate(size)
            store = Store(os.path.join(td, "surface.db"))
            tester = surface.SurfaceTester(
                store, FakeNotifier(), "test", temperature_getter=lambda _: 40.0
            )
            disk = {"id": "test", "path": path, "size": size, "model": "surface.bin",
                    "type": None, "temperature": 40.0}

            def wait_done(timeout=60):
                deadline = time.time() + timeout
                while time.time() < deadline:
                    st = tester.status("test")
                    if st.get("active"):
                        time.sleep(0.05)
                        continue
                    latest = st.get("latest")
                    if latest and latest.get("status") != "running":
                        return latest
                    time.sleep(0.05)
                self.fail("surface test did not finish")

            tester.start(disk, "write", pattern="block", order="sequential",
                         start_block=0, end_block=199, confirm="ERASE",
                         destructive_allowed=True, test_only=True)
            res = wait_done()
            self.assertEqual(res["status"], "completed")
            self.assertEqual(res["errors"], 0)
            self.assertEqual(res["bad_blocks"], 0)
            self.assertEqual(len(res["blocks"]), 10000)
            self.assertEqual(set(res["blocks"][:200]), {"1"})
            self.assertEqual(set(res["blocks"][200:]), {"0"})

            with open(path, "rb") as f:
                before = hashlib.sha256(f.read()).hexdigest()
            tester.start(disk, "refresh", order="sequential",
                         start_block=0, end_block=199, confirm="REFRESH",
                         destructive_allowed=True, test_only=True)
            res = wait_done()
            self.assertEqual(res["status"], "completed")
            self.assertEqual(res["errors"], 0)
            with open(path, "rb") as f:
                after = hashlib.sha256(f.read()).hexdigest()
            self.assertEqual(before, after)

            tester.start(disk, "read", order="sequential",
                         start_block=0, end_block=199, test_only=True)
            res = wait_done()
            self.assertEqual(res["status"], "completed")
            self.assertEqual(res["errors"], 0)
            store.close()

    def test_repair_and_quick_repair_with_simulated_bad_sector(self):
        if not all(hasattr(os, name) for name in ("preadv", "pwritev", "O_DIRECT")):
            self.skipTest("Linux direct-I/O syscalls are unavailable")

        class FakeNotifier:
            def get_settings(self):
                return {}

            def wake(self):
                pass

        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "repair.bin")
            size = 16 * 1024 * 1024
            with open(path, "wb") as f:
                f.truncate(size)
            store = Store(os.path.join(td, "repair.db"))
            tester = surface.SurfaceTester(
                store, FakeNotifier(), "test", temperature_getter=lambda _: 40.0
            )
            disk = {"id": "test", "path": path, "size": size, "model": "repair.bin",
                    "type": None, "temperature": 40.0}

            def wait_done(timeout=60):
                deadline = time.time() + timeout
                while time.time() < deadline:
                    st = tester.status("test")
                    if st.get("active"):
                        time.sleep(0.05)
                        continue
                    latest = st.get("latest")
                    if latest and latest.get("status") != "running":
                        return latest
                    time.sleep(0.05)
                self.fail("repair test did not finish")

            original_read = tester._read_exact
            original_write = tester._write_exact
            state = {"repaired": False}
            bad_offset = 0

            def fake_read(fd, view, length, offset):
                if offset <= bad_offset < offset + length and not state["repaired"]:
                    raise OSError(errno.EIO, "simulated bad sector")
                return original_read(fd, view, length, offset)

            def fake_write(fd, view, length, offset):
                result = original_write(fd, view, length, offset)
                if offset <= bad_offset < offset + length:
                    state["repaired"] = True
                return result

            tester._read_exact = fake_read
            tester._write_exact = fake_write

            # block 2 covers the first 4K sector in this 16 MB file.
            tester.start(disk, "repair", order="sequential",
                         start_block=2, end_block=2, confirm="REPAIR",
                         destructive_allowed=True, test_only=True)
            res = wait_done()
            self.assertEqual(res["status"], "completed")
            self.assertEqual(res["mode"], "repair")
            self.assertEqual(res["errors"], 0)
            self.assertGreaterEqual(res["repaired"], 1)
            self.assertEqual(res["blocks"][2], "2")

            # Seed a previous test with one bad block and run quick repair.
            tid = store.surface_create(
                disk_id="test", device=path, model="repair.bin",
                mode="read", pattern="zero", order_name="sequential",
                start_block=2, end_block=2, bytes_total=4096,
            )
            blocks = "0" * 2 + "3" + "0" * 9997
            store.surface_update(tid, status="completed", blocks=blocks)
            state["repaired"] = False

            tester.start(disk, "quick", order="sequential",
                         start_block=0, end_block=9999, confirm="REPAIR",
                         destructive_allowed=True, test_only=True)
            res = wait_done()
            self.assertEqual(res["status"], "completed")
            self.assertEqual(res["mode"], "quick")
            self.assertEqual(res["errors"], 0)
            self.assertEqual(res["blocks"][2], "2")
            store.close()


if __name__ == "__main__":
    unittest.main()
