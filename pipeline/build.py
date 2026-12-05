from __future__ import annotations
import csv
import hashlib
import io
import shutil
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.common import DATA, ROOT, channels, day, load, now, save, safe_url
from pipeline.metrics import channel_metrics, overview, offset, window_dates, complete_sum, change, snapshot_at, nmi, money_total, unique_articles
from pipeline.quotes import consolidate, verified
from bokwatch.press import load_outlets, validate_config

def build():
    registry = load_outlets()
    errors = validate_config(registry)
    if errors:
        raise ValueError('; '.join(errors))
    fingerprint = hashlib.sha256((DATA / 'press.yaml').read_bytes() + (DATA / 'press_verified.json').read_bytes()).hexdigest()
    config = load(DATA / 'config.json')
    master = channels()
    included = [c for c in master if c['included']]
    snapshots = load(DATA / 'raw/snapshots.json', [])
    known = {c['channel_id'] for c in master}
    for s in snapshots:
        if s['channel_id'] not in known or day(s['collected_at']) != s['date'] or not safe_url(s.get('source_url'), ['youtube.com']):
            raise ValueError('Invalid snapshot source or date')
        for key in ['subscribers', 'views', 'videos']:
            if s.get(key) is not None and (not isinstance(s[key], int) or isinstance(s[key], bool) or s[key] < 0):
                raise ValueError('Invalid statistic')
    articles = load(DATA / 'raw/articles.json', [])
    # Only reviewer-linked articles may supply public metrics and quotes.
    valid_articles = [a for a in articles if a.get('verification_status') == 'verified' and a.get('reviewed_by') and a.get('reviewed_at') and safe_url(a.get('source_url'))]
    article_index = {a['id']: a for a in valid_articles}
    quotes = consolidate([q for q in load(DATA / 'review/quotes.json', []) if verified(q, article_index) and q.get('channel_id') in known])
    money = load(DATA / 'raw/superchat.json', [])
    from pipeline.import_data import validate_money
    validate_money(money)
    corpus = load(DATA / 'raw/corpus.json', {})
    corpus['current_registry_sha256'] = fingerprint
    date = day(now())
    logs = load(DATA / 'processed/status.json', {})
    # Targeted keyword results are a sample. No claims of full-period coverage from a single successful call.
    coverage = load(DATA / 'raw/news_coverage.json', {})
    news_available = all(d in coverage.get('complete_dates', []) for d in window_dates(offset(date, -59), date))
    rows = [channel_metrics(c, snapshots, valid_articles, quotes, money, corpus, config['nmi_baseline'], date, news_available) for c in master]
    video_records = load(DATA / 'raw/videos.json', [])
    for row in rows:
        sample = [v for v in video_records if v['channel_id'] == row['channel_id'] and v.get('source_url')]
        values = [v.get('views') for v in sample]
        total = complete_sum(values)
        row['average_recent_video_views'] = total / len(values) if total is not None else None
        row['recent_video_sample_size'] = len(values)
        cited_ids = {aid for q in quotes if q['channel_id'] == row['channel_id'] for aid in q['related_articles']}
        row['direct_citation_articles30'] = len([a for a in unique_articles(valid_articles, [row['channel_id']]) if a['id'] in cited_ids and offset(date,-29) <= day(a['published']) <= date]) if news_available else None
    series = []
    dates = sorted({s['date'] for s in snapshots} | {r['date'] for r in money} | {r['date'] for r in corpus.get('daily', [])})
    ids = [c['channel_id'] for c in included]
    for d in dates:
        item = {'date': d, 'subscribers': complete_sum((snapshot_at(snapshots, cid, d) or {}).get('subscribers') for cid in ids),
                'views': complete_sum(change(snapshots, cid, d, 1, 'views') for cid in ids),
                'superchat': complete_sum(money_total(money, cid, d, d) for cid in ids),
                'nmi': nmi(valid_articles, corpus, ids, d, d, config['nmi_baseline']) if ids else None}
        for group in ['progressive', 'conservative', 'unclassified']:
            members = [c['channel_id'] for c in included if c['political_orientation'] == group]
            item[group] = complete_sum(change(snapshots, cid, d, 1, 'views') for cid in members)
        series.append(item)
    for row in rows:
        for item in row['history']:
            item['superchat'] = money_total(money, row['channel_id'], item['date'], item['date'])
            item['news'] = len([a for a in unique_articles(valid_articles, [row['channel_id']]) if day(a['published']) == item['date']]) if item['date'] in coverage.get('complete_dates', []) else None
    public_quotes = [{k: v for k, v in q.items() if k not in ['evidence_excerpt', 'reviewed_by']} for q in quotes]
    latest_success = max([s['collected_at'] for s in snapshots], default=None)
    payload = {'schema_version': 1, 'built_at': now(), 'as_of': date, 'last_data_at': latest_success,
               'target_channels': 100, 'outlets_count': 47, 'registry_sha256': fingerprint,
               'status': logs, 'channels': rows, 'series': series,
               'overview': overview(rows, snapshots, valid_articles, quotes, corpus, config['nmi_baseline'], date, news_available, money),
               'quotes': public_quotes,
               'articles': [{k: a[k] for k in ['id','title','published','source_url','source_name','channel_ids','dup_of'] if k in a} for a in valid_articles],
               'events': [e for e in load(DATA / 'events.json', []) if e.get('verified') and safe_url(e['source_url'])],
               'videos': [v for v in video_records if v['channel_id'] in known and safe_url(v.get('source_url'), ['youtube.com'])],
               'baseline': config['nmi_baseline'], 'news_complete': news_available,
               'pending_articles': sum(a.get('verification_status') != 'verified' for a in articles),
               'pending_quotes': sum(q.get('verification_status') != 'verified' for q in load(DATA / 'review/quotes.json', [])),
               'outlets': [{'id': o['id'], 'name': o['name'], 'type': o['type']} for o in registry],
               'usage': load(DATA / 'processed/usage.json', [])[-90:]}
    target = ROOT / 'dist'
    target.mkdir(exist_ok=True)
    shutil.copytree(ROOT / 'site', target, dirs_exist_ok=True)
    save(target / 'data/dashboard.json', payload)
    save(DATA / 'processed/dashboard.json', payload)
    save(target / 'downloads/channels.json', rows)
    fields = ['channel_id','channel_name','political_orientation','subscribers','delta7','delta30','peak','drawdown','views30','views_growth','superchat30','news30','nmi','quotes30','source_url','collected_at']
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=fields, extrasaction='ignore')
    writer.writeheader()
    for r in rows:
        writer.writerow({k: 'N/A' if r.get(k) is None else r.get(k) for k in fields})
    (target / 'downloads/channels.csv').write_text('\ufeff' + stream.getvalue(), encoding='utf-8')
    origin = config['site_url']
    urls = [origin] + [origin + '?channel=' + c['channel_id'] for c in master]
    (target / 'sitemap.xml').write_text('<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + ''.join('<url><loc>' + u + '</loc></url>' for u in urls) + '</urlset>', encoding='utf-8')
    (target / 'robots.txt').write_text('User-agent: *\nAllow: /\nSitemap: ' + origin + 'sitemap.xml\n', encoding='utf-8')
    print(f'Build OK: {len(rows)} channels, {len(valid_articles)} verified articles, {len(quotes)} verified quotes, 47 outlets')

if __name__ == '__main__':
    build()
