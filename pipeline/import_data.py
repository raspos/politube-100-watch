"""Explicit, validated imports; no scraping, inferred history or implicit classification."""
from __future__ import annotations
import argparse
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.common import DATA, channels, day, load, save, safe_url

def validate_money(rows):
    seen = set()
    for r in rows:
        key = (r['channel_id'], r['date'])
        if key in seen or r.get('amount') is None or isinstance(r['amount'], bool) or r['amount'] < 0:
            raise ValueError('invalid/duplicate Super Chat observation')
        seen.add(key)
        if not r.get('permission_reference') or not safe_url(r.get('source_url')) or not r.get('verified'):
            raise ValueError('source, verification and reuse permission required')
        if r.get('currency') != 'KRW' or r.get('period_timezone') != 'Asia/Seoul':
            raise ValueError('currency or reporting day mismatch: no implicit conversion')
        day(r['date'] + 'T00:00:00+09:00')
    return rows

def main():
    p = argparse.ArgumentParser()
    p.add_argument('kind', choices=['channels', 'superchat', 'corpus'])
    p.add_argument('path', type=Path)
    args = p.parse_args()
    payload = load(args.path)
    if args.kind == 'channels':
        channels(payload)
        target = DATA / 'channels.json'
    elif args.kind == 'superchat':
        validate_money(payload)
        known = {c['channel_id'] for c in channels()}
        if any(r['channel_id'] not in known for r in payload):
            raise ValueError('unknown channel')
        target = DATA / 'raw/superchat.json'
    else:
        if not payload.get('registry_sha256') or not payload.get('method_id') or 'daily' not in payload:
            raise ValueError('corpus continuity metadata missing')
        target = DATA / 'raw/corpus.json'
    save(target, payload)
    print('Validated import:', args.kind)

if __name__ == '__main__':
    main()
