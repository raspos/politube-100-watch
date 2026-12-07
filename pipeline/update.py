from __future__ import annotations
import argparse
import hashlib
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.common import DATA, channels, load, now, save, status
from pipeline.collect_youtube import collect as youtube
from pipeline.collect_news import collect as news
from pipeline.quotes import run as quotes
from pipeline.build import build
from pipeline.verify_news import run as verify_news
from pipeline.youtube_policy import prune
from pipeline.ai_quotes import run as ai_quotes
from pipeline.phase3_metrics import overall_cohort_id, pending_volume_review, record_news_day, refresh_news_review


def attempt(name, action):
    try:
        return action()
    except Exception as error:
        # Request exceptions may contain credential-bearing URLs.
        status(name, 'failed', '수집 실패 · 마지막 정상 데이터 유지 · ' + type(error).__name__)
        return None

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--collect', action='store_true')
    parser.add_argument('--repair-youtube-samples', action='store_true')
    args = parser.parse_args()
    prune()
    if args.repair_youtube_samples:
        attempt('youtube', lambda: youtube(repair_only=True))
    elif args.collect:
        attempt('youtube', youtube)
        collection = attempt('news', news)
        registry_hash = hashlib.sha256((DATA / 'press.yaml').read_bytes() + (DATA / 'press_verified.json').read_bytes()).hexdigest()
        coverage, observed_ids = collection or (load(DATA / 'raw/news_coverage.json', {}), None)
        master = channels()
        path = DATA / 'processed/news_volume_daily.json'
        ledger = record_news_day(
            load(path, []), coverage, master, registry_hash,
            load(DATA / 'raw/articles.json', []), now(), observed_ids,
        )
        priority = pending_volume_review(ledger, overall_cohort_id(master, registry_hash, coverage))
        attempt('news_review', lambda: verify_news(volume_ids=priority))
        attempt('ai_quotes', ai_quotes)
        save(path, refresh_news_review(ledger, load(DATA / 'raw/articles.json', [])))
    attempt('quotes', quotes)
    build()

if __name__ == '__main__':
    main()
