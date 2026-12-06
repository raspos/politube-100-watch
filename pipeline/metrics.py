"""Strict missing-data arithmetic. Search results never supply the NMI denominator."""
from __future__ import annotations
import datetime as dt
from .common import channels, complete_sum, day, digest, pct
from .youtube_policy import aggregation_enabled, derived_enabled

def offset(date, days):
    return (dt.date.fromisoformat(date) + dt.timedelta(days=days)).isoformat()

def snapshot_at(snapshots, cid, date):
    values = [s for s in snapshots if s['channel_id'] == cid and s['date'] == date and s.get('source_url')]
    return max(values, key=lambda s: s['collected_at']) if values else None

def headline_observation_date(snapshots, channel_ids, end):
    """Choose one real KST observation date rather than mixing different days."""
    ids = set(channel_ids)
    coverage = {}
    for sample in snapshots:
        cid, date = sample['channel_id'], sample['date']
        if cid in ids and date <= end and sample.get('source_url') and any(
            sample.get(metric) is not None for metric in ('subscribers', 'views', 'videos')
        ):
            coverage.setdefault(date, set()).add(cid)
    complete = [date for date, observed in coverage.items() if observed == ids]
    return max(complete, default=max(coverage, default=None))

def change(snapshots, cid, date, days, key):
    a, b = snapshot_at(snapshots, cid, date), snapshot_at(snapshots, cid, offset(date, -days))
    if not a or not b or a.get(key) is None or b.get(key) is None:
        return None
    value = a[key] - b[key]
    # Cumulative view totals can fall after deletions; those deltas are not negative views.
    return value if key != 'views' or value >= 0 else None

def window_dates(start, end):
    return [offset(start, n) for n in range((dt.date.fromisoformat(end) - dt.date.fromisoformat(start)).days + 1)]

def article_matches(article, channel):
    text = article.get('title', '') + ' ' + article.get('summary', '')
    compact = ''.join(text.split()).lower()
    if any(''.join(k.split()).lower() in compact for k in channel['exclusion_keywords'] if k):
        return False
    # A host's name alone is ambiguous: it enters the review queue, not published metrics.
    terms = [channel['channel_name'], *channel['aliases'], *channel['search_keywords']]
    return any(len(''.join(k.split())) >= 3 and ''.join(k.split()).lower() in compact for k in terms if k)

def unique_articles(articles, ids=None):
    eligible = [a for a in articles if not a.get('dup_of') and a.get('verification_status') == 'verified']
    if ids is not None:
        eligible = [a for a in eligible if set(a.get('channel_ids', [])) & set(ids)]
    return list({a['id']: a for a in eligible}.values())

def nmi(articles, corpus, ids, start, end, baseline):
    if not corpus or not baseline or not baseline.get('verified') or not corpus.get('continuity_verified'):
        return None
    fingerprint = corpus.get('registry_sha256')
    if not fingerprint or fingerprint != baseline.get('registry_sha256') or fingerprint != corpus.get('current_registry_sha256'):
        return None
    if corpus.get('method_id') != baseline.get('method_id'):
        return None
    daily = {r['date']: r for r in corpus.get('daily', [])}
    def share(a, b):
        dates = window_dates(a, b)
        if not dates or any(d not in daily or not daily[d].get('complete') or daily[d].get('outlets_count') != 47 or daily[d].get('total_unique_articles', 0) <= 0 for d in dates):
            return None
        # Article IDs in the corpus must use the same deduplication method as numerator.
        universe = set().union(*(set(daily[d].get('article_ids', [])) for d in dates))
        if any(len(set(daily[d].get('article_ids', []))) != daily[d]['total_unique_articles'] for d in dates):
            return None
        related = {r['id'] for r in unique_articles(articles, ids) if a <= day(r['published']) <= b}
        if not related <= universe:
            return None
        return len(related) / len(universe) if universe else None
    current = share(start, end)
    base = share(baseline['start'], baseline['end'])
    return current / base * 100 if current is not None and base is not None and base > 0 else None

def period_news(articles, ids, start, end, available=False):
    if not available:
        return None
    return len([a for a in unique_articles(articles, ids) if start <= day(a['published']) <= end])

def news_summary(articles, quotes, ids, date, available, comparable=False):
    """Observed, reviewed search results; never an estimate of the whole press corpus."""
    selected = [a for a in unique_articles(articles, ids) if offset(date, -29) <= day(a['published']) <= date]
    counts = {str(n): period_news(articles, ids, offset(date, 1-n), date, available) for n in [1, 7, 30]}
    prior = period_news(articles, ids, offset(date, -59), offset(date, -30), available)
    cited = {aid for q in quotes if q.get('verification_status') == 'verified' and q.get('channel_id') in ids for aid in q['related_articles']}
    return {'daily': counts['1'], 'days7': counts['7'], 'days30': counts['30'],
            'change30': pct(counts['30'], prior) if comparable else None,
            'outlets30': len({a['press_id'] for a in selected}) if available else None,
            'direct_citations30': len({a['id'] for a in selected if a['id'] in cited}) if available else None,
            'comparison_verified': comparable, 'scope': 'reviewed_keyword_search_sample'}

def money_total(records, cid, start, end):
    rows = {r['date']: r for r in records if r['channel_id'] == cid and r.get('verified') and r.get('permission_reference') and r.get('source_url') and r.get('currency') == 'KRW' and r.get('period_timezone') == 'Asia/Seoul'}
    dates = window_dates(start, end)
    if any(d not in rows or not rows[d].get('complete') or rows[d].get('amount') is None for d in dates):
        return None
    return sum(rows[d]['amount'] for d in dates)

def channel_metrics(c, snapshots, articles, quotes, money, corpus, baseline, date, news_available, *, youtube_date=None):
    cid = c['channel_id']
    observed = youtube_date or date
    latest = snapshot_at(snapshots, cid, observed) or {}
    subs = latest.get('subscribers')
    api_source=any(s.get('source')=='youtube_data_api_v3' for s in snapshots if s['channel_id']==cid)
    restricted=api_source and not derived_enabled()
    v30 = None if restricted else change(snapshots, cid, observed, 30, 'views')
    prev30 = None if restricted else change(snapshots, cid, offset(observed, -30), 30, 'views')
    prior = snapshot_at(snapshots, cid, offset(observed, -30)) or {}
    # An observed maximum is not an all-time maximum.
    peak = c.get('verified_all_time_peak')
    peak = peak if peak and peak.get('verified') and peak.get('source_url') and peak.get('value', -1) >= (subs or 0) else None
    start = offset(date, -29)
    q30 = [q for q in quotes if q['channel_id'] == cid and q.get('verification_status') == 'verified' and start <= day(q['published_at']) <= date]
    return {**c, 'subscribers': subs, 'api_source':api_source, 'api_restricted': restricted, 'delta7': None if restricted else change(snapshots, cid, observed, 7, 'subscribers'),
            'delta30': None if restricted else change(snapshots, cid, observed, 30, 'subscribers'), 'subscriber_growth': None if restricted else pct(subs, prior.get('subscribers')),
            'peak': peak['value'] if peak else None, 'drawdown': pct(subs, peak['value']) if peak and not restricted else None,
            'observed_peak': None if restricted else max(
                (s['subscribers'] for s in snapshots if s['channel_id'] == cid and s['date'] <= observed and s.get('subscribers') is not None), default=None),
            'views30': v30, 'views_growth': pct(v30, prev30), 'superchat30': money_total(money, cid, start, date),
            'news30': period_news(articles, [cid], start, date, news_available),
            'news_growth': None,
            'nmi': nmi(articles, corpus, [cid], start, date, baseline), 'quotes30': len(q30) if news_available else None,
            'views_per_subscriber': v30 / subs if v30 is not None and subs else None,
            'source_url': latest.get('source_url'), 'collected_at': latest.get('collected_at'),
            'history': sorted([s for s in snapshots if s['channel_id'] == cid], key=lambda s: s['date'])}

def overview(rows, snapshots, articles, quotes, corpus, baseline, date, news_available, money=None, *, youtube_date=None):
    selected = [r for r in rows if r['included']]
    ids = [r['channel_id'] for r in selected]
    observed = youtube_date or date
    restricted=not aggregation_enabled() and any(r.get('api_source') or r.get('api_restricted') for r in selected)
    subscribers = None if restricted else complete_sum(r['subscribers'] for r in selected)
    old_subs = None if restricted else complete_sum((snapshot_at(snapshots, cid, offset(observed, -30)) or {}).get('subscribers') for cid in ids)
    views = None if restricted else complete_sum(r['views30'] for r in selected)
    old_views = None if restricted else complete_sum(change(snapshots, cid, offset(observed, -30), 30, 'views') for cid in ids)
    delta = None if restricted else complete_sum(r['delta30'] for r in selected)
    old_delta = None if restricted else complete_sum(change(snapshots, cid, offset(observed, -30), 30, 'subscribers') for cid in ids)
    sc = complete_sum(r['superchat30'] for r in selected)
    old_sc = complete_sum(money_total(money or [], cid, offset(date, -59), offset(date, -30)) for cid in ids)
    nmi_value = nmi(articles, corpus, ids, offset(date, -29), date, baseline) if ids else None
    old_nmi = nmi(articles, corpus, ids, offset(date, -59), offset(date, -30), baseline) if ids else None
    q7 = [q for q in quotes if q['channel_id'] in ids and offset(date, -6) <= day(q['published_at']) <= date]
    pq7 = [q for q in quotes if q['channel_id'] in ids and offset(date, -13) <= day(q['published_at']) <= offset(date, -7)]
    total_views=None if restricted else complete_sum(r.get('total_views') for r in selected)
    comparable=all(r['delta30'] is not None for r in selected) and bool(selected)
    return {'subscribers': subscribers, 'total_views':total_views,
            'video_count':None if restricted else complete_sum(r.get('video_count') for r in selected),
            'subscriber_change': pct(subscribers, old_subs), 'views30': views, 'views_change': pct(views, old_views),
            'superchat30': sc, 'superchat_change': pct(sc, old_sc), 'delta30': delta, 'delta_change': pct(delta, old_delta), 'nmi': nmi_value, 'nmi_change': pct(nmi_value, old_nmi),
            'quotes7': len(q7) if news_available and ids else None, 'quotes_change': None,
            'channels': len(selected), 'coverage': {k: sum(r[k] is not None for r in selected) for k in ['subscribers','views30','superchat30','nmi']},
            'growing': sum(r['delta30']>0 for r in selected) if comparable else None, 'declining': sum(r['delta30']<0 for r in selected) if comparable else None,
            'total_views_top5_share':sum(sorted([r['total_views'] for r in selected],reverse=True)[:5])/total_views*100 if total_views and derived_enabled() else None,
            'total_views_top10_share':sum(sorted([r['total_views'] for r in selected],reverse=True)[:10])/total_views*100 if total_views and derived_enabled() else None,
            'top5_share': sum(sorted([r['views30'] for r in selected], reverse=True)[:5]) / views * 100 if views else None,
            'top10_share': sum(sorted([r['views30'] for r in selected], reverse=True)[:10]) / views * 100 if views else None}
