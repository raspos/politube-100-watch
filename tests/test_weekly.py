"""Weekly compute/export policy and auditable closed-day health."""

import json
import tempfile
import unittest
from pathlib import Path

from pipeline.common import channels
from pipeline.metrics import offset, window_dates
from pipeline.news_volume_scope import SELECTION_ID
from pipeline.phase3_metrics import DEFAULT_DEDUPLICATION, cohort_id, volume_health
from pipeline.weekly import closed_week, weekly_report, write_weekly_exports
from test_pipeline import article, snap

MONDAY = "2026-12-07"
START, END = closed_week(MONDAY)
SCOPE = "test-cohort"


class ClosedWeekTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.master = channels()
        cls.ids = [row["channel_id"] for row in cls.master if row["included"]]

    def snapshots(self):
        rows = []
        for n, cid in enumerate(self.ids, 1):
            for date, factor in [(START, 0), (offset(START, 1), 1), (MONDAY, 7)]:
                subscriber_delta = -20 if n == 1 else n
                rows.append({
                    **snap(date, subs=1000 + subscriber_delta * factor, views=1000 + n * factor),
                    "channel_id": cid,
                    "source": "youtube_data_api_v3",
                    "source_url": "https://www.youtube.com/channel/" + cid,
                })
        return rows

    def test_last_closed_week_always_monday_to_sunday(self):
        for today in window_dates(MONDAY, "2026-12-13"):
            self.assertEqual(closed_week(today), ("2026-11-30", "2026-12-06"))
        self.assertEqual(closed_week("2026-12-14"), ("2026-12-07", "2026-12-13"))

    def test_market_denominator_full_cohort_actual_endpoints_and_daily_gaps(self):
        snapshots = self.snapshots()
        report = weekly_report(self.master, snapshots, [], SCOPE, [], [], MONDAY)
        self.assertEqual(report["status"], "ready")
        market = report["market"]
        self.assertEqual(market["total_views_gain"], 7 * 5050)
        self.assertAlmostEqual(sum(market["group_view_shares"].values()), 100)
        self.assertAlmostEqual(market["top5_share"], 490 * 100 / 5050)
        self.assertAlmostEqual(market["top10_share"], 955 * 100 / 5050)
        self.assertEqual(market["top_view_channels"][0]["value"], 700)
        self.assertEqual(market["top_subscriber_losses"][0]["value"], -140)
        self.assertEqual(market["daily_views"][0], {"date": START, "views": 5050})
        self.assertIsNone(market["daily_views"][1]["views"])
        self.assertIsNone(report["media"]["verified_articles"])
        self.assertIsNone(weekly_report(
            self.master, snapshots, [], SCOPE, [], [], MONDAY, youtube_enabled=False,
        )["market"]["total_views_gain"])
        snapshots[-1]["source"] = "third_party"
        sparse = weekly_report(self.master, snapshots, [], SCOPE, [], [], MONDAY)
        self.assertEqual(sparse["status"], "awaiting_observations")
        self.assertEqual(sparse["coverage"]["view_channels"], 99)
        self.assertIsNone(sparse["downloads"])

    def test_no_negative_views_and_missing_subscribers_remain_null(self):
        snapshots = self.snapshots()
        snapshots[-1]["subscribers"] = None
        report = weekly_report(self.master, snapshots, [], SCOPE, [], [], MONDAY)
        self.assertIsNone(report["market"]["top_subscriber_gains"])
        self.assertEqual(report["coverage"]["subscriber_channels"], 99)
        snapshots[-1]["views"] = 999
        report = weekly_report(self.master, snapshots, [], SCOPE, [], [], MONDAY)
        self.assertEqual(report["status"], "awaiting_observations")
        self.assertIsNone(report["market"]["top_view_channels"])

    def test_media_and_quotes_use_verified_closed_publication_days(self):
        cid, other = self.ids[:2]
        books = [
            article("a", END, title="비상계엄 논란", press_id="yna", source_name="연합뉴스"),
            article("b", END, title="비상 계엄 검토", press_id="other", source_name="다른 매체"),
            article("dup", END, press_id="third", dup_of="a"),
            article("today", MONDAY, press_id="fourth"),
        ]
        ledger = [{
            "date": observed, "cohort_id": SCOPE, "collection_ok": True, "review_complete": True,
            "channel_article_ids": {cid: ["a", "b"], other: ["a"]} if observed == END else {},
        } for observed in window_dates(START, END)]
        quote = {
            "quote_id": "literal", "reviewed_at": END + "T09:00:00+09:00", "channel_id": cid,
            "verification_status": "verified", "speaker_name": "발언자", "quote_text": "확인한 원문 직접 인용",
            "related_articles": [row["id"] for row in books],
        }
        report = weekly_report(self.master, self.snapshots(), ledger, SCOPE, books, [quote], MONDAY)
        self.assertEqual(report["media"]["verified_articles"], 2)
        self.assertEqual(report["media"]["top_channels"][0]["value"], 2)
        self.assertEqual(report["media"]["issues"], [{"topic": "비상계엄", "articles": 2}])
        self.assertEqual(report["quotes"]["new_verified_count"], 1)
        self.assertEqual(report["quotes"]["most_cited"]["outlet_count"], 2)
        self.assertEqual(report["quotes"]["most_cited"]["article_count"], 2)
        ledger[0]["review_complete"] = False
        report = weekly_report(self.master, self.snapshots(), ledger, SCOPE, books, [quote], MONDAY)
        self.assertEqual(report["coverage"]["news_days"], 6)
        self.assertIsNone(report["media"]["top_channels"])
        self.assertEqual(report["quotes"]["new_verified_count"], 1)

    def test_exports_only_exist_when_latest_week_has_full_observations(self):
        with tempfile.TemporaryDirectory(prefix="politube-weekly-") as temp:
            target = Path(temp)
            report = weekly_report(self.master, self.snapshots(), [], SCOPE, [], [], MONDAY)
            write_weekly_exports(target, report)
            directory = target / "downloads"
            report_path = directory / "weekly.json"
            markdown_path = directory / "weekly.md"
            self.assertEqual(json.loads(report_path.read_text(encoding="utf-8")), report)
            self.assertIn("2026-11-30 ~ 2026-12-06", markdown_path.read_text(encoding="utf-8"))
            write_weekly_exports(target, weekly_report(self.master, [], [], SCOPE, [], [], MONDAY))
            self.assertFalse(report_path.exists())
            self.assertFalse(markdown_path.exists())

    def test_weekly_news_prefers_first_overall_sample_across_orientation_changes(self):
        cid = self.ids[0]
        ledger = [{
            "date": observed, "cohort_id": "group-before" if observed < END else "group-after",
            "overall_cohort_id": SCOPE, "collection_ok": True, "review_complete": True,
            "channel_article_ids": {cid: ["first"]} if observed == END else {},
            "collected_at": offset(observed, 1) + "T09:17:00+09:00",
        } for observed in window_dates(START, END)]
        ledger.append({
            **ledger[-1], "cohort_id": "group-most-recent", "channel_article_ids": {cid: ["later"]},
            "collected_at": MONDAY + "T16:00:00+09:00",
        })
        first = article("first", END, title="비상계엄 논란")
        report = weekly_report(self.master, self.snapshots(), ledger, SCOPE, [first], [], MONDAY)
        self.assertEqual(report["coverage"]["news_days"], 7)
        self.assertEqual(report["media"]["verified_articles"], 1)


class VolumeHealthTests(unittest.TestCase):
    def test_preserves_existing_deduplication_scope_and_versions_real_changes(self):
        master = channels()
        current = cohort_id(master, "registry", {"query_limit": 100})
        explicit = cohort_id(master, "registry", {
            "query_limit": 100, "deduplication_method": DEFAULT_DEDUPLICATION,
        })
        modified = cohort_id(master, "registry", {"query_limit": 100, "deduplication_method": "v2"})
        self.assertEqual(current, explicit)
        self.assertNotEqual(modified, current)

    def test_health_distinguishes_missing_failed_pending_and_real_zero(self):
        def record(i, **flags):
            return {
                "date": offset(MONDAY, i), "cohort_id": SCOPE,
                "collection_ok": True, "review_complete": True,
                "channel_article_ids": {}, "pending_articles": 0,
                "candidate_article_ids": [], **flags,
            }

        ledger = [
            record(-8, cohort_id="old", query_limit=50),
            record(-4),
            record(-3, collection_ok=False),
            record(-2, review_complete=False, pending_articles=1, candidate_article_ids=["pending"]),
            record(-1, channel_article_ids={"channel": ["verified"]}, candidate_article_ids=["verified"]),
        ]
        waiting = {"id": "pending", "volume_original_review": {"method": SELECTION_ID, "state": "unavailable"}}
        health = volume_health(ledger, SCOPE, [waiting], MONDAY, coverage={"query_limit": 100},
                               review={"requests": 20, "network_errors": 2, "body_unavailable": 3})
        self.assertEqual([r["state"] for r in health["recent_days"][-4:]], [
            "normal", "collection_failed", "review_pending", "normal",
        ])
        self.assertEqual([r["verified"] for r in health["recent_days"][-4:]], [0, None, None, 1])
        self.assertEqual(health["recent_days"][0]["state"], "missing")
        self.assertEqual(health["pending_original_access"], 1)
        self.assertEqual(health["last_normal_date"], END)
        self.assertEqual(health["scope_changes"][0]["changes"], ["query_limit"])
        self.assertEqual(health["original_access_latest"]["failure_rate"], 0.25)
        self.assertEqual(health["weekday_breakdown"][-1]["average_verified_articles"], 1)
        self.assertIsNone(health["weekday_breakdown"][0]["average_verified_articles"])


if __name__ == "__main__":
    unittest.main()
