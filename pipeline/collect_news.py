"""Port gaemi-index's PressMatcher, API HUB request, cleaning and persistent merge.
The upstream stock seeds and stock tagging are deliberately never executed.
"""
from __future__ import annotations
import datetime as dt
import hashlib
import importlib.util
import json
import os
import sys
from email.utils import parsedate_to_datetime
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.common import DATA, ROOT, KST, channels, day, digest, load, now, safe_url, save, status
from pipeline.metrics import article_matches
from pipeline.news_volume_scope import SELECTION_ID
from bokwatch import dedupe

def upstream():
    spec = importlib.util.spec_from_file_location('gaemi_news', ROOT / 'vendor/gaemi/fetch_gaemi_news.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.DATA_DIR = str(DATA)
    return module

def verified_outlet(link, matcher):
    # A parent can host several publications (e.g. a daily paper and a weekly).
    # Use verified hosts only; never inherit a publication name from a parent domain.
    hosts={matcher.extract_domain('https://'+domain):outlet for domain,outlet in matcher.domain_to_outlet.items()}
    return hosts.get(matcher.extract_domain(link))

def normalise(item, matcher, clean):
    link = item.get('originallink') or item.get('link')
    outlet = verified_outlet(link,matcher)
    if not outlet:
        return None
    raw = item.get('pubDate') or item.get('published')
    if not raw:
        return None
    try:
        try:
            ts = parsedate_to_datetime(raw)
        except (ValueError, TypeError):
            ts = dt.datetime.fromisoformat(raw.replace('Z', '+00:00'))
        if ts.tzinfo is None:
            return None
    except (ValueError, TypeError):
        return None
    # Some search results still use HTTP for established press hosts. Preserve
    # the collected identifier while opening the source on the same HTTPS host.
    source_url = 'https://' + link[len('http://'):] if link.startswith('http://') else link
    if not safe_url(source_url):
        return None
    return {'id': digest(link), 'title': clean(item.get('title', '')), 'summary': clean(item.get('description') or item.get('summary', ''))[:250],
            'source_url': source_url, 'link': link, 'published': ts.astimezone(KST).isoformat(),
            'press_id': outlet['id'], 'source_name': outlet['name'], 'channel_ids': [],
            'candidate_channel_ids': [], 'verification_status': 'pending', 'collected_at': now()}

def merge(old, new):
    out = {a['id']: a for a in old}
    for a in new:
        if a['id'] not in out:
            out[a['id']] = a
            continue
        previous = out[a['id']]
        if previous.get('verification_status') == 'pending':
            if not previous.get('summary'):
                previous['summary'] = a.get('summary', '')
            previous_url = previous.get('source_url', '')
            if previous_url.startswith('http://') and a.get('source_url') == 'https://' + previous_url[len('http://'):]:
                previous['source_url'] = a['source_url']
    articles = list(out.values())
    dedupe.mark(articles)
    return sorted(articles, key=lambda a: a['published'], reverse=True)

def collect():
    selected = [c for c in channels() if c['active_status'] == 'active' and c.get('included', True)]
    if not selected:
        status('news', 'waiting', '채널 마스터 입력 대기 · 47개 매체 설정 완료')
        return
    mod = upstream()
    matcher = mod.PressMatcher()
    if len(matcher.outlets) != 47:
        raise ValueError('47개 매체 원본 목록 불일치')
    cid, sec = os.getenv('NAVER_CLIENT_ID'), os.getenv('NAVER_CLIENT_SECRET')
    if not cid or not sec:
        status('news', 'waiting', '네이버 API HUB 키 연결 대기')
        return
    from pipeline.pilot_news import match_reason
    from pipeline.verify_news import search_literal_channel_ids
    plan = [{'channel_id': c['channel_id'], 'kind': kind, 'query': term} for c in selected for kind, terms in [('channel', [c['channel_name'], *c['aliases'], *c['search_keywords']]), ('host', c['host_names'] if c.get('host_search_enabled', True) else [])] for term in terms if term]
    queries = sorted({p['query'] for p in plan})
    new, errors, calls = {}, [], 0
    literal_candidates = set()
    for query in queries:
        cache = ROOT / '.cache/news' / day(now()) / (digest(query) + '.json')
        if cache.exists():
            items = load(cache)
        else:
            calls += 1
            items, error = mod.fetch_from_naver(cid, sec, query, display=100)
            if error:
                # Upstream exceptions may contain credential-bearing URLs; retain only a safe category.
                errors.append({'query': query, 'reason': 'API HUB request failed'})
                continue
            save(cache, items)
            save(DATA / 'raw/news_api' / day(now()) / (digest(query) + '.json'), items)
        for item in items:
            article = normalise(item, matcher, mod.clean_html)
            if not article:
                continue
            aid = article['id']
            retrievals = [p for p in plan if p['query'] == query]
            if aid in new:
                prior = new[aid]['retrieved_queries']
                prior.extend(p for p in retrievals if p not in prior)
                continue
            text = article['title'] + ' ' + article['summary']
            literal_ids = set(search_literal_channel_ids(article, selected))
            article['candidate_channel_ids'] = [
                c['channel_id'] for c in selected
                if c['channel_id'] in literal_ids or article_matches(article, c)
                or any(n in text for n in c['host_names'])
            ]
            article['candidate_matches'] = {c['channel_id']: match_reason(article, c) for c in selected if c['channel_id'] in article['candidate_channel_ids']}
            article['retrieved_queries'] = retrievals
            if article['candidate_channel_ids']:
                new[aid] = article
            if literal_ids:
                literal_candidates.add(aid)
    # Empty/error responses retain every previously valid article and success timestamp.
    if new:
        save(DATA / 'raw/articles.json', merge(load(DATA / 'raw/articles.json', []), new.values()))
    state = 'partial' if new and errors else 'ok' if new else 'failed' if errors else 'empty'
    status('news', state, f'검색 {len(queries)}개 · 수집 {len(new)}건 · 검토 대기 · 오류 {len(errors)}건', calls)
    save(DATA / 'review/news_errors.json', {'at': now(), 'errors': errors})
    query_hash = hashlib.sha256(json.dumps(plan, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    coverage = {'observed_at': now(), 'method': 'NAVER API HUB · 채널명/별칭/검토된 진행자명 검색 · 최신 최대 100건/검색어',
                'query_count': len(queries), 'channel_count': len(selected), 'outlet_count': len(matcher.outlets),
                'failed_queries': len(errors), 'query_plan_sha256': query_hash, 'query_limit': 100,
                'verification_method': 'original-body-channel-literal-v2+ai-quotes-v3',
                'volume_selection': SELECTION_ID,
                'complete_dates': [],
                'full_corpus': False, 'limitations': ['검색 색인·최신 결과 제한', '관련성·원문 검토 대기 제외', '과거 기간 완전성 미확인', '언론사 전체 생산량 아님']}
    save(DATA / 'raw/news_coverage.json', coverage)
    return coverage, literal_candidates

if __name__ == '__main__':
    collect()
