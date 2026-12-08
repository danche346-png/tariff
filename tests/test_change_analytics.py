import importlib.util
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "build_change_analytics.py"
SPEC = importlib.util.spec_from_file_location("change_analytics", SCRIPT)
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)
TZ = ZoneInfo("Asia/Shanghai")


class ChangeAnalyticsTests(unittest.TestCase):
    def test_subsite_timestamp_is_converted_to_beijing(self):
        dt = MOD.parse_history_timestamp("2026-12-08 04:00:00", 8)
        self.assertEqual(dt.strftime("%Y-%m-%d %H:%M:%S"), "2026-12-08 12:00:00")

    def test_missing_days_are_unknown_not_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for site in MOD.SITES:
                data = root / site["dir"]
                data.mkdir(parents=True)
                (data / "latest.json").write_text(json.dumps({
                    "updated": "2026-12-08 03:00:00",
                    "sections": [{"section": "beijing", "name": "北京"}],
                }), encoding="utf-8")
                ts = "2026-12-08 03:00:00" if site["id"] != "mobile" else "2026-12-08 11:00:00"
                history = [{
                    "ts": ts,
                    "quanguo": {"added": 0, "removed": 2, "modified": 0, "restored": 0,
                                "removed_names": ["全国业务A", "全国业务B"]},
                    "beijing": {"added": 1, "removed": 3, "modified": 1, "restored": 1,
                                "removed_names": ["北京业务A"]},
                }]
                (data / "history.json").write_text(json.dumps(history), encoding="utf-8")
            now = datetime(2026, 12, 8, 18, 0, tzinfo=TZ)
            result = MOD.build_analytics(root, now)
            mobile = result["summaries"]["mobile"]
            self.assertEqual(mobile["today"]["removed"], 5)
            self.assertEqual(mobile["today"]["added"], 1)
            self.assertEqual(mobile["today"]["restored"], 1)
            self.assertFalse(mobile["today"]["partial"])
            self.assertIsNone(result["daily"][-2]["carriers"]["mobile"])
            self.assertEqual(result["daily"][-1]["carriers"]["mobile"]["removed"], 5)
            self.assertEqual(result["provinceRank"][0]["region"], "beijing")
            self.assertEqual(result["provinceRank"][0]["removed"], 12)
            self.assertTrue(any(x.get("placeholder") for x in result["removalItems"]))

    def test_alert_requires_minimum_observed_days(self):
        alert = MOD._alert_for_site(
            [{"date": "2026-12-08", "counts": {"removed": 500}}] * 3,
            datetime(2026, 11, 9).date(), 1,
        )
        self.assertEqual(alert["status"], "insufficient")
        self.assertEqual(alert["observedDays"], 1)

    def test_history_file_failure_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for site in MOD.SITES:
                data = root / site["dir"]
                data.mkdir(parents=True)
                (data / "latest.json").write_text("{}", encoding="utf-8")
            result = MOD.build_analytics(root, datetime(2026, 12, 8, tzinfo=TZ))
            self.assertTrue(result["summaries"]["mobile"]["today"]["status"] == "unavailable")


if __name__ == "__main__":
    unittest.main()
