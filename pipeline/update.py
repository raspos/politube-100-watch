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
from pipeline.phase3_metrics import record_news_day

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--collect', action='store_true')
    parser.add_argument('--repair-youtube-samples', action='store_true')
    args = parser.parse_args()
    prune()
    stages = [('youtube', youtube), ('news', news), ('news_review', verify_news), ('ai_quotes',ai_quotes), ('quotes', quotes)] if args.collect else [('quotes', quotes)]
    if args.repair_youtube_samples:stages=[('youtube',lambda:youtube(repair_only=True)),('quotes',quotes)]
    collection = None
    for name, action in stages:
        try:
            result = action()
            if name == 'news':
                collection = result
        except Exception as e:
            # Do not serialize exception strings: request URLs may contain keys.
            status(name, 'failed', '수집 실패 · 마지막 정상 데이터 유지 · ' + type(e).__name__)
    if args.collect:
        registry_hash = hashlib.sha256((DATA / 'press.yaml').read_bytes() + (DATA / 'press_verified.json').read_bytes()).hexdigest()
        coverage, observed_ids = collection or (load(DATA / 'raw/news_coverage.json', {}), None)
        path = DATA / 'processed/news_volume_daily.json'
        ledger = record_news_day(
            load(path, []), coverage, channels(), registry_hash,
            load(DATA / 'raw/articles.json', []), now(), observed_ids,
        )
        save(path, ledger)
    build()

if __name__ == '__main__':
    main()
