from __future__ import annotations
import argparse
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.common import status
from pipeline.collect_youtube import collect as youtube
from pipeline.collect_news import collect as news
from pipeline.quotes import run as quotes
from pipeline.build import build
from pipeline.verify_news import run as verify_news
from pipeline.youtube_policy import prune

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--collect', action='store_true')
    parser.add_argument('--repair-youtube-samples', action='store_true')
    args = parser.parse_args()
    prune()
    stages = [('youtube', youtube), ('news', news), ('news_review', verify_news), ('quotes', quotes)] if args.collect else [('quotes', quotes)]
    if args.repair_youtube_samples:stages=[('youtube',lambda:youtube(repair_only=True)),('quotes',quotes)]
    for name, action in stages:
        try:
            action()
        except Exception as e:
            # Do not serialize exception strings: request URLs may contain keys.
            status(name, 'failed', '수집 실패 · 마지막 정상 데이터 유지 · ' + type(e).__name__)
    build()

if __name__ == '__main__':
    main()
