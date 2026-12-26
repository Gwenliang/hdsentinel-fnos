import copy
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "server"))
import smart  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def device() -> dict:
    return {"path": "/dev/test", "type": None, "size": 1, "model": "TEST", "serial": "TEST"}


SETTINGS = {
    "temp_warn": {"hdd": 50, "ssd": 60, "nvme": 65},
    "temp_crit": {"hdd": 60, "ssd": 70, "nvme": 75},
    "health_warn": 60,
    "health_crit": 30,
}


class SmartParseTests(unittest.TestCase):
    def test_sas_6tb(self):
        p = smart.parse_disk(device(), load("sas_6tb.json"), SETTINGS)
        self.assertEqual(p["kind"], "hdd")
        self.assertEqual(p["protocol"], "SCSI")
        self.assertEqual(p["interface"], "SAS (SPL-4)")
        self.assertEqual(p["health"], 100)
        self.assertEqual(p["status"], "ok")
        self.assertEqual(p["temperature"], 30)
        self.assertTrue(p["selftest"]["in_progress"])
        self.assertEqual(p["selftest"]["estimated_seconds"], 40658)
        self.assertGreaterEqual(len(p["selftests"]), 3)

    def test_sas_14tb(self):
        p = smart.parse_disk(device(), load("sas_14tb.json"), SETTINGS)
        self.assertEqual(p["kind"], "hdd")
        self.assertEqual(p["interface"], "SAS (SPL-4)")
        self.assertEqual(p["temperature"], 32)
        self.assertFalse(p["selftest"]["in_progress"])

    def test_sata_ssd(self):
        p = smart.parse_disk(device(), load("sata_ssd.json"), SETTINGS)
        self.assertEqual(p["kind"], "ssd")
        self.assertEqual(p["protocol"], "ATA")
        self.assertEqual(p["interface"], "SATA 3.2")
        self.assertEqual(p["form_factor"], "2.5 inches")
        self.assertEqual(len(p["attributes"]), 29)
        self.assertEqual(p["health"], 100)
        self.assertEqual(p["status"], "ok")

    def test_nvme_ssd(self):
        p = smart.parse_disk(device(), load("nvme_ssd.json"), SETTINGS)
        self.assertEqual(p["kind"], "nvme")
        self.assertEqual(p["protocol"], "NVME")
        self.assertEqual(p["interface"], "NVMe 1.4")
        self.assertEqual(p["temperature"], 34)
        self.assertEqual(p["health"], 100)
        self.assertEqual(p["status"], "ok")

    def test_failed_smart_and_nvme_warnings(self):
        j = load("nvme_ssd.json")
        j["smart_status"]["passed"] = False
        j["nvme_smart_health_information_log"]["media_errors"] = 3
        j["nvme_smart_health_information_log"]["critical_warning"] = 4
        p = smart.parse_disk(device(), j, SETTINGS)
        self.assertEqual(p["status"], "crit")
        self.assertLess(p["health"], 60)
        self.assertTrue(any("未通过" in w for w in p["warnings"]))
        self.assertTrue(any("严重警告" in w for w in p["warnings"]))

    def test_temperature_thresholds(self):
        j = load("sas_6tb.json")
        j["temperature"]["current"] = 55
        p = smart.parse_disk(device(), j, SETTINGS)
        self.assertEqual(p["status"], "warn")
        self.assertTrue(any("预警阈值" in w for w in p["warnings"]))
        j["temperature"]["current"] = 65
        p = smart.parse_disk(device(), j, SETTINGS)
        self.assertEqual(p["status"], "crit")
        self.assertTrue(any("危险阈值" in w for w in p["warnings"]))

    def test_ata_pending_sector(self):
        j = load("sata_ssd.json")
        for attr in j["ata_smart_attributes"]["table"]:
            if attr["id"] == 197:
                attr["raw"]["value"] = 5
                attr["raw"]["string"] = "5"
        p = smart.parse_disk(device(), j, SETTINGS)
        self.assertGreater(len(p["warnings"]), 0)
        self.assertTrue(any("待映射扇区 5" in w for w in p["warnings"]))
        self.assertEqual(p["status"], "warn")
        self.assertLess(p["health"], 100)

    def test_hdsentinel_solid_parser(self):
        text = (
            "/dev/nvme0 33 100   253 WDC_PC_SN530_SDBPNPZ-256G 22354G805944 244198\n"
            "/dev/sda   29 100 11349 TOSHIBA_MG06SCA600E 81D0A0G4FKHE 5723166\n"
            "/dev/sdb   32  ?    -1 HGST____HSH721414AL42M0 VEG655YY 13351935\n"
        )
        parsed = smart.parse_hdsentinel_solid(text)
        self.assertEqual(parsed["/dev/sda"]["health"], 100)
        self.assertEqual(parsed["/dev/sda"]["temperature"], 29)
        self.assertEqual(parsed["/dev/nvme0"]["health"], 100)
        self.assertNotIn("/dev/sdb", parsed)

    def test_selftest_command_construction(self):
        with mock.patch.object(smart, "_run", return_value=(0, "Testing has begun.", "")) as run:
            ok, text = smart.run_selftest("smartctl", {"path": "/dev/sda", "type": None}, "short")
            self.assertTrue(ok)
            cmd = run.call_args.args[0]
            self.assertEqual(cmd, ["smartctl", "-t", "short", "/dev/sda"])
        with mock.patch.object(smart, "_run", return_value=(0, "Abort command issued.", "")) as run:
            ok, _ = smart.run_selftest("smartctl", {"path": "/dev/sda", "type": "megaraid,0"}, "abort")
            self.assertTrue(ok)
            self.assertEqual(run.call_args.args[0], ["smartctl", "-X", "-d", "megaraid,0", "/dev/sda"])
        with self.assertRaises(smart.SmartError):
            smart.run_selftest("smartctl", {"path": "/dev/sda"}, "offline")


if __name__ == "__main__":
    unittest.main()
