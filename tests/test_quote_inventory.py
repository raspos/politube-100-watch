"""Public counts reflect candidate-level evidence without releasing the private queue."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pipeline.ai_quotes import VERSION, article_fingerprint
from pipeline.collect_news import merge
from pipeline.common import digest, load, save
from pipeline.news_volume_scope import SELECTION_ID
from pipeline.quotes import candidate_inventory, extract, run
from test_pipeline import CID, article

LITERAL = "실제 기사에서 확인한 인용문입니다"
STAMP = "2026-12-07T09:00:00+09:00"
HOSTS = {CID: ["진행자"]}


def candidate_article(aid, **fields):
    return article(aid, title=f"진행자 “{LITERAL}”", reviewed_by="test", reviewed_at=STAMP, **fields)


def verified_quote(row):
    return {
        **extract(row)[0],
        "quote_id": "different-approved-id-" + row["id"],
        "verification_status": "verified",
        "speaker_name": "진행자",
        "speaker_role": "host",
        "channel_id": CID,
        "reviewed_by": "test",
        "reviewed_at": STAMP,
        "evidence_excerpt": f"진행자 “{LITERAL}”라고 말했다.",
        "topic": "검증 사례",
        "attribution_verified": True,
    }


def model_proof(row, *, state="complete", body_candidates=(), model_checked=()):
    return {
        "state": state,
        "article_fingerprint": article_fingerprint(row),
        "extractor_version": VERSION,
        "original_body_sha256": "a" * 64,
        "body_candidate_hashes": [digest(text) for text in body_candidates],
        "reviewed_candidate_hashes": [digest(text) for text in model_checked],
    }


class QuoteInventoryTests(unittest.TestCase):
    def test_each_candidate_classified_without_promoting_unreviewed_candidates(self):
        published, duplicate, unavailable, no_match, checked, queued, legacy = [
            candidate_article(aid, **({"dup_of": "published"} if aid == "duplicate" else {}))
            for aid in ["published", "duplicate", "unavailable", "no-match", "checked", "queued", "legacy"]
        ]
        records = [published, duplicate, unavailable, no_match, checked, queued, legacy]
        candidates = [extract(row)[0] for row in records]
        cache = {
            unavailable["id"]: {"day": STAMP[:10], "state": "source_unavailable"},
            no_match["id"]: model_proof(no_match, state="no_candidates"),
            checked["id"]: model_proof(checked, body_candidates=[LITERAL], model_checked=[LITERAL]),
            queued["id"]: model_proof(queued, state="partial_complete", body_candidates=[LITERAL]),
            legacy["id"]: VERSION,
        }
        assignments, totals = candidate_inventory(candidates, records, [verified_quote(published)], HOSTS, cache)
        expected = [
            "published_verified", "duplicate_noncanonical_source", "source_unavailable",
            "original_direct_report_not_found", "model_checked_awaiting_verification",
            "original_awaiting_model", "original_unreviewed",
        ]
        self.assertEqual(list(assignments.values()), expected)
        self.assertEqual(totals["states"], {**dict.fromkeys(expected, 1), "review_excluded": 0})
        self.assertEqual(totals["exclusions"], {"duplicate_source": 1, "unusable_source_url": 0})
        self.assertEqual(totals["pending"], 5)
        self.assertEqual(totals["total_candidates"], 7)
        self.assertEqual(totals["archive_published"], 1)
        self.assertNotIn(LITERAL, json.dumps(totals, ensure_ascii=False))
        self.assertNotIn(digest(LITERAL), json.dumps(totals))

    def test_same_host_https_repair_recovers_candidate_without_changing_dedup(self):
        canonical = candidate_article("canonical")
        duplicate = candidate_article("duplicate")
        pending = article(
            "recoverable", title="발표 “이전 주소를 복구해 확인할 직접 인용문입니다”",
            source_url="http://www.yna.co.kr/view/recoverable", verification_status="pending",
        )
        before = merge([], [canonical, duplicate, pending])

        def inventory(records):
            candidates = [case for item in records for case in extract(item)]
            return candidate_inventory(candidates, records, [], HOSTS, {})[1]

        baseline = inventory(before)
        duplicate_links = {item["id"]: item.get("dup_of") for item in before}
        https_source = {**pending, "source_url": "https://www.yna.co.kr/view/recoverable"}
        after = merge(before, [https_source])
        repaired = inventory(after)

        self.assertEqual(duplicate_links, {item["id"]: item.get("dup_of") for item in after})
        self.assertEqual(baseline["total_candidates"], repaired["total_candidates"])
        self.assertEqual(baseline["exclusions"], {"duplicate_source": 1, "unusable_source_url": 1})
        self.assertEqual(repaired["exclusions"], {"duplicate_source": 1, "unusable_source_url": 0})
        self.assertEqual(repaired["pending"], baseline["pending"] + 1)
        self.assertEqual(repaired["states"]["duplicate_noncanonical_source"], 1)

    def test_unrelated_articles_and_stale_cache_do_not_supply_evidence(self):
        evidence = candidate_article("evidence")
        linked = candidate_article("linked")
        stale = candidate_article("stale")
        invalid = candidate_article("invalid")
        withheld = candidate_article("withheld", volume_original_review={
            "method": SELECTION_ID, "state": "unavailable",
        })
        approval = {**verified_quote(evidence), "related_articles": ["evidence", "linked"]}
        rejected = {**verified_quote(invalid), "attribution_verified": False}
        articles = [evidence, linked, stale, invalid, withheld]
        candidates = [extract(row)[0] for row in articles]
        cache = {
            stale["id"]: model_proof({**stale, "summary": "이전 기사 내용"}, body_candidates=[LITERAL], model_checked=[LITERAL]),
            invalid["id"]: {**model_proof(invalid, state="no_candidates"), "extractor_version": "retired"},
        }
        assignments, totals = candidate_inventory(candidates, articles, [approval, rejected], HOSTS, cache)
        self.assertEqual(list(assignments.values()), [
            "published_verified", "original_unreviewed", "original_unreviewed",
            "original_unreviewed", "source_unavailable",
        ])
        self.assertEqual(totals["archive_published"], 1)

    def test_documented_exclusion_applies_only_to_the_exact_current_source(self):
        row = candidate_article("reviewed")
        cache = {row["id"]: model_proof(row, body_candidates=[LITERAL], model_checked=[LITERAL])}
        review = {
            "article_id": row["id"], "candidate_hash": digest(LITERAL),
            "source_url": row["source_url"], "original_body_sha256": "a" * 64,
            "decision": "archive_only", "reviewed_at": STAMP, "reviewed_by": "test",
        }
        for changes, excluded in (
            ({}, 1), ({"candidate_hash": "b" * 24}, 0), ({"original_body_sha256": "b" * 64}, 0),
            ({"source_url": "https://www.yna.co.kr/view/other"}, 0), ({"decision": "approve"}, 0),
            ({"reviewed_by": ""}, 0), ({"article_fingerprint": "b" * 24}, 0),
        ):
            with self.subTest(changes=changes):
                _, totals = candidate_inventory(extract(row), [row], [], HOSTS, cache, [{**review, **changes}])
                self.assertEqual(totals["states"]["review_excluded"], excluded)
                self.assertEqual(totals["pending"], 1 - excluded)
        revised = {**row, "summary": "원문 대조 후 갱신된 기사"}
        _, totals = candidate_inventory(extract(revised), [revised], [], HOSTS, cache, [review])
        self.assertEqual(totals["pending"], 1)
        self.assertEqual(totals["states"]["original_unreviewed"], 1)

    def test_regeneration_preserves_private_queue_and_does_not_rewrite_verified_archive(self):
        with tempfile.TemporaryDirectory(prefix="politube-quote-inventory-") as tmp:
            data = Path(tmp)
            current = candidate_article("current")
            archive = [verified_quote(current)]
            blocked = candidate_article("unpublished")
            previous = [{**extract(candidate_article("previous"))[0], "review_note": "수동 재확인 필요"}]
            save(data / "raw/articles.json", [current, blocked])
            save(data / "review/quotes.json", archive)
            save(data / "review/quote_candidates_private.json", previous)
            cache = {blocked["id"]: model_proof(blocked, state="no_candidates")}
            save(data / "processed/ai_quote_cache.json", cache)
            with patch("pipeline.quotes.DATA", data), patch("pipeline.quotes.status"), patch(
                "pipeline.quotes.channels", return_value=[{"channel_id": CID, "host_names": HOSTS[CID]}],
            ):
                run()
            self.assertEqual(load(data / "review/quotes.json"), archive)
            queue = load(data / "review/quote_candidates_private.json")
            self.assertEqual(queue[0], previous[0])
            self.assertEqual(queue[1]["inventory_state"], "original_direct_report_not_found")
            totals = load(data / "processed/quote_review_counts.json")
            self.assertEqual(totals["total_candidates"], 2)
            self.assertEqual(totals["pending"], 1)
            self.assertNotIn(LITERAL, json.dumps(totals, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
