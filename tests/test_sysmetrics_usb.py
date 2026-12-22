"""USB-stick row of the SYS popup / lamp (sysmetrics_monitor.read_usb, summary_rows)."""
import os
import tempfile
import unittest
from unittest import mock

from carpediem import sysmetrics_monitor as sm
from carpediem.sysmetrics_monitor import SysMetrics, summary_rows


def metrics(**usb) -> SysMetrics:
    return SysMetrics(cpu_percent=10, mem_used_mb=500, mem_total_mb=4000, mem_percent=12.5, disk_free_gb=20,
                      disk_total_gb=32, disk_used_percent=37, status="ok", cpu_temp_c=50, **usb)


class UsbRowTests(unittest.TestCase):
    def test_not_monitored_adds_no_row(self):
        self.assertEqual([r.label for r in summary_rows(metrics())], ["CPU", "MEMORY", "DISK", "TEMP"])

    def test_row_shows_percent_and_free_space(self):
        rows = summary_rows(metrics(usb_mounted=True, usb_free_gb=12.3, usb_total_gb=29.0, usb_used_percent=57.6))
        usb = next(r for r in rows if r.label == "USB")
        self.assertEqual(usb.value, "58%   12.3 GB free")
        self.assertEqual(usb.level, "ok")
        self.assertAlmostEqual(usb.fraction, 0.576)
        self.assertEqual([r.label for r in rows], ["CPU", "MEMORY", "DISK", "USB", "TEMP"])

    def test_levels_follow_the_usb_thresholds(self):
        for used, level in ((79, "ok"), (80, "warn"), (95, "crit")):
            rows = summary_rows(metrics(usb_mounted=True, usb_free_gb=1, usb_total_gb=29, usb_used_percent=used))
            self.assertEqual(next(r for r in rows if r.label == "USB").level, level, used)

    def test_unmounted_is_critical(self):
        usb = next(r for r in summary_rows(metrics(usb_mounted=False)) if r.label == "USB")
        self.assertEqual((usb.value, usb.level, usb.fraction), ("NOT MOUNTED", "crit", None))


class ReadUsbTests(unittest.TestCase):
    def test_empty_or_missing_path_is_not_monitored(self):
        self.assertEqual(sm.read_usb(""), (None, None, None, None))
        self.assertEqual(sm.read_usb(os.path.join(tempfile.gettempdir(), "no-such-dir-xyz")), (None, None, None, None))

    def test_folder_without_a_mount_is_reported_unmounted(self):
        with tempfile.TemporaryDirectory() as d, mock.patch("os.path.ismount", return_value=False):
            self.assertEqual(sm.read_usb(d), (False, None, None, None))

    def test_mounted_reports_usage(self):
        with tempfile.TemporaryDirectory() as d, mock.patch("os.path.ismount", return_value=True), \
                mock.patch("shutil.disk_usage", return_value=mock.Mock(total=100 * 1024 ** 3, used=40 * 1024 ** 3,
                                                                        free=60 * 1024 ** 3)):
            mounted, free, total, pct = sm.read_usb(d)
        self.assertTrue(mounted)
        self.assertAlmostEqual(free, 60)
        self.assertAlmostEqual(total, 100)
        self.assertAlmostEqual(pct, 40)


if __name__ == "__main__":
    unittest.main()
