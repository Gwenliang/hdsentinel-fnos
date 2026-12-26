import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "server"))
import snapshots as snapshot_mod  # noqa: E402


def scsi_disk(**overrides):
    disk = {
        "id": "disk1",
        "device": "/dev/sdb",
        "model": "HGST HSH721414AL42M0",
        "serial": "VEG655YY",
        "kind": "hdd",
        "protocol": "SCSI",
        "size": 14000519643136,
        "health": 100,
        "temperature": 32,
        "power_on_hours": 9054,
        "status": "ok",
        "smart_passed": True,
        "scsi": {
            "grown_defect_list": 0,
            "error_counter_log": {
                "read": {
                    "total_uncorrected_errors": 0,
                    "errors_corrected_by_rereads_rewrites": 0,
                },
                "write": {
                    "total_uncorrected_errors": 0,
                    "errors_corrected_by_rereads_rewrites": 0,
                },
                "verify": {
                    "total_uncorrected_errors": 0,
                    "errors_corrected_by_rereads_rewrites": 0,
                },
            },
        },
    }
    disk.update(overrides)
    return disk


def ata_disk(**overrides):
    disk = {
        "id": "ata1",
        "device": "/dev/sda",
        "model": "SATA",
        "serial": "SATA1",
        "kind": "hdd",
        "protocol": "ATA",
        "size": 1000000000000,
        "health": 100,
        "temperature": 35,
        "status": "ok",
        "smart_passed": True,
        "attributes": [],
    }
    disk.update(overrides)
    return disk


def attr(attr_id, raw):
    return {"id": attr_id, "raw": raw, "raw_string": str(raw)}


class SnapshotModuleTests(unittest.TestCase):
    def test_scsi_metrics(self):
        disk = scsi_disk()
        disk["scsi"]["grown_defect_list"] = 3
        disk["scsi"]["error_counter_log"]["read"]["total_uncorrected_errors"] = 2
        disk["scsi"]["error_counter_log"]["write"]["errors_corrected_by_rereads_rewrites"] = 4
        m = snapshot_mod.disk_metrics(disk)
        self.assertEqual(m["defects"], 3)
        self.assertEqual(m["uncorrected"], 2)
        self.assertEqual(m["rereads"], 4)

    def test_ata_metrics(self):
        disk = ata_disk(attributes=[attr(5, 7), attr(197, 2), attr(198, 1)])
        m = snapshot_mod.disk_metrics(disk)
        self.assertEqual(m["reallocated"], 7)
        self.assertEqual(m["pending"], 3)

    def test_fault_grades(self):
        base = scsi_disk()
        self.assertEqual(snapshot_mod.grade_fault(snapshot_mod.disk_metrics(base))[0], "g")
        failed = scsi_disk(smart_passed=False)
        self.assertEqual(snapshot_mod.grade_fault(snapshot_mod.disk_metrics(failed))[2], "smart_failed")
        bad = scsi_disk()
        bad["scsi"]["error_counter_log"]["read"]["total_uncorrected_errors"] = 5
        grade = snapshot_mod.grade_fault(snapshot_mod.disk_metrics(bad))
        self.assertEqual(grade[0], "r")
        self.assertEqual(grade[2], "uncorr")
        self.assertEqual(grade[3], 5)
        prev = snapshot_mod.build_disk_record(base)
        grown = scsi_disk()
        grown["scsi"]["grown_defect_list"] = 2
        grade = snapshot_mod.grade_fault(snapshot_mod.disk_metrics(grown), prev)
        self.assertEqual(grade[0], "r")
        self.assertEqual(grade[2], "defects_growth")
        self.assertEqual(grade[3], 2)
        pending = ata_disk(attributes=[attr(197, 4)])
        self.assertEqual(snapshot_mod.grade_fault(snapshot_mod.disk_metrics(pending))[2], "pending")
        reread = scsi_disk()
        reread["scsi"]["error_counter_log"]["read"]["errors_corrected_by_rereads_rewrites"] = 2
        self.assertEqual(snapshot_mod.grade_fault(snapshot_mod.disk_metrics(reread))[0], "y")

    def test_deltas_and_nochange(self):
        base = scsi_disk()
        prev = {"disks": [snapshot_mod.build_disk_record(base)]}
        self.assertFalse(snapshot_mod.snapshots_differ([snapshot_mod.build_disk_record(base)], prev))
        changed = scsi_disk()
        changed["scsi"]["grown_defect_list"] = 4
        recs = snapshot_mod.build_disks([changed], prev)
        self.assertTrue(snapshot_mod.snapshots_differ(recs, prev))
        deltas = snapshot_mod.compute_deltas(recs, prev)
        self.assertIn("缺陷数 0 → 4（+4）", deltas["disk1"][0])
        new = snapshot_mod.compute_deltas(
            [snapshot_mod.build_disk_record(scsi_disk(id="new", serial="NEW"))], prev
        )
        self.assertEqual(new["new"][0], "新盘加入（无历史基线）")

    def test_summary(self):
        disks = [scsi_disk(), scsi_disk(id="d2", serial="S2")]
        recs = snapshot_mod.build_disks(disks, None)
        self.assertEqual(snapshot_mod.summary(recs)["green"], 2)


if __name__ == "__main__":
    unittest.main()
