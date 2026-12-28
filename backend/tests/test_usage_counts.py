"""The anonymous usage counts: what is fetched, and when nothing is."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests

from backend import usage_counts
from backend.store import Store


class UsageCountsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name) / "test.db")
        self.fail_on = None
        self.fetched = []

        def get(url, **options):
            self.assertTrue(url.startswith(usage_counts.BASE))
            self.assertEqual(options["headers"], {"User-Agent": "Simpld"})
            name = url.removeprefix(usage_counts.BASE)
            if name == self.fail_on:
                raise requests.ConnectionError()
            self.fetched.append(name)
            return MagicMock()
        for patcher in (patch("backend.usage_counts.requests.get", side_effect=get), patch.object(usage_counts, "SYSTEM", "mac"),
                        patch.dict("os.environ", {"DO_NOT_TRACK": ""})):
            patcher.start()
            self.addCleanup(patcher.stop)

    def set(self, **values):
        for key, value in values.items():
            self.store.set_setting(key, json.dumps(value))

    def count(self):
        self.fetched.clear()
        done = usage_counts.count_if_due(self.store)
        return done, list(self.fetched)

    def yesterday(self):
        self.set(usage_counted={**json.loads(self.store.setting("usage_counted")), "day": "2000-01-01"})

    def test_nothing_is_counted_before_the_notice_or_when_off(self):
        self.assertEqual(self.count(), (False, []))
        self.set(usage_notice=True, usage_counts=False)
        self.assertEqual(self.count(), (False, []))
        self.set(usage_counts=True)
        with patch.dict("os.environ", {"DO_NOT_TRACK": "1"}):
            self.assertEqual(self.count(), (False, []))

    def test_a_copy_counts_itself_once_and_a_day_once(self):
        self.set(usage_notice=True)
        self.assertEqual(self.count(), (True, ["installed-mac", "active-month", "active-week", "active-day"]))
        self.assertEqual(self.count(), (True, []))
        self.yesterday()
        self.assertEqual(self.count(), (True, ["active-day"]))

    def test_tokens_add_up_and_the_rest_waits_for_the_next_day(self):
        self.set(usage_notice=True)
        self.store.add_usage(12_000, 1_900)  # 13k, and 900 left over
        _, names = self.count()
        self.assertEqual([name for name in names if name.startswith(("tokens", "reached"))], ["tokens-1k", "tokens-4k", "tokens-8k", "reached-10k"])
        self.store.add_usage(100, 0)
        self.yesterday()
        self.assertEqual(self.count()[1], ["tokens-1k", "active-day"])

    def test_a_dropped_connection_never_counts_twice(self):
        self.set(usage_notice=True)
        self.store.add_usage(3_000, 0)
        self.fail_on = "tokens-2k"
        self.assertEqual(self.count(), (False, ["installed-mac", "tokens-1k"]))
        self.fail_on = None
        self.assertEqual(self.count(), (True, ["tokens-2k", "active-month", "active-week", "active-day"]))

    def test_every_counter_has_a_file(self):
        self.set(usage_notice=True)
        self.store.add_usage(2**40, 0)
        _, names = self.count()
        self.assertLessEqual(set(names), set(usage_counts.files()))
        self.assertEqual(len(names), len(set(names)))

    def test_the_public_page_adds_the_counters_up(self):
        from scripts import usage_stats
        day = {"installed-windows": 3, "installed-mac": 1, "tokens-1k": 2, "tokens-8k": 1, "active-week": 9, "active-month": 12}
        # 2026-12-28 is a Monday.
        page = usage_stats.page({"2026-11-30": {"active-week": 2, "active-month": 5}, "2026-12-27": {"active-week": 6, "active-month": 10}, "2026-12-29": day})
        for row in ("| Installs | 4 |", "| Windows / Mac / Linux | 3 / 1 / 0 |", "| Active this week | 3 |", "| Active this month | 7 |",
                    "| Tokens processed | 10,000 |", "| Average tokens per install | 2,500 |", "| Installs past 100,000 tokens | 0 |"):
            self.assertIn(row, page)

    def test_a_copy_run_from_source_never_starts(self):
        with patch("backend.usage_counts.time.sleep", side_effect=AssertionError):
            usage_counts.run(self.store)


if __name__ == "__main__":
    unittest.main()
