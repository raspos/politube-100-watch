"""Freeze a source-backed holdout before running any reference or measured model.

Original bodies and model contexts stay in the ignored .cache directory.
"""
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from pathlib import Path
import random
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.ai_quotes import QUOTATION, candidates, fetch_body
from pipeline.common import DATA, ROOT, channels, day, digest, load, now, save
from pipeline.verify_news import search_literal_channel_ids, literal_channel_ids

CACHE = ROOT / '.cache/phase4_holdout'
FROZEN = DATA / 'review/phase4_holdout_manifest.json'
DESIGN = 'article-v1-pre-phase3-events-4-periods-program-vs-name'
TARGETS = (
    ('2024', '2024-01-01', '2024-12-31'),
    ('2025', '2025-01-01', '2025-12-31'),
    ('2026H1', '2026-01-01', '2026-06-30'),
    ('2026H2', '2026-07-01', '2026-11-25'),
)


def is_same_title(first, second):
    return SequenceMatcher(None, first, second, autojunk=False).ratio() >= .73


def title_key(article):
    return re.sub(r'[^가-힣a-z0-9]', '', article['title'].lower())


def take_case(article, body, master):
    matching = set(literal_channel_ids(body, master))
    has_named_channel = bool(matching)
    direct = candidates(article, body, master)

    def quality(case):
        span = case['context']
        return (len(literal_channel_ids(span, master)),
                sum(any(host in span for host in c['host_names']) for c in case['channels']),
                min(len(case['quote_text']), 90))

    if direct:
        case = max(direct, key=quality)
        case['pipeline_screened'] = False
    else:
        # Keep a title-only, indirect, or non-attributed negative article in
        # the denominator. The production deterministic gate would screen it.
        match = QUOTATION.search(body) or QUOTATION.search(article['title'])
        literal = (match.group(1) or match.group(2)) if match else ''
        pos = body.find(literal) if literal else -1
        span = body[max(0,pos-450):pos+len(literal)+300] if pos >= 0 else body[:750]
        ids = matching | set(article.get('candidate_channel_ids', [])) | set(article.get('channel_ids', []))
        choices = [c for c in master if c['channel_id'] in ids]
        case = {'case_id':digest(article['id']+'|screened'), 'article_id':article['id'],
                'quote_text':literal,'context':span,'article_title':article['title'],
                'published_at':article['published'],'pipeline_screened':True,
                'channels':[{k:c[k] for k in ('channel_id','channel_name','aliases','host_names')} for c in choices[:12]]}
    # Fixed extra context for reference review only, kept below full source length.
    hint = body[:550] if len(body)>750 else ''
    return case, hint, has_named_channel


def fetch(article):
    path = CACHE / 'sources' / (article['id'] + '.json')
    previous = load(path)
    if previous:
        return previous
    try:
        source = fetch_body(article)
    except Exception:
        return None
    if source:
        save(path, source)
    return source


def prepare():
    if FROZEN.exists():
        raise SystemExit('Holdout already frozen; do not resample after predictions')
    master = channels()
    articles = load(DATA/'raw/articles.json', [])
    dev = load(DATA/'review/ai_quote_gold_manifest.json', [])
    excluded = {row['article_id'] for row in dev}
    dev_urls = {row['source_url'] for row in dev}
    selected, titles, by_outlet = [], [], {}
    skip = 0
    for period, lower, upper in TARGETS:
        eligible = [
            a for a in articles if lower<=day(a['published'])<=upper and not a.get('dup_of')
            and a['id'] not in excluded and a['source_url'] not in dev_urls
        ]
        for kind in ('program', 'name'):
            wanted = 13 if kind=='program' else 12
            queue = [a for a in eligible if bool(search_literal_channel_ids(a,master)) == (kind=='program')]
            random.Random('politube-phase4-2026-12-07:'+period+kind).shuffle(queue)
            acquired = 0
            # Batch only a small number above the remaining quota. Fetch and
            # selection order stay deterministic even when sources are slow.
            with ThreadPoolExecutor(max_workers=8) as pool:
                while queue and acquired<wanted:
                    batch, queue = queue[:12], queue[12:]
                    batch = [a for a in batch if by_outlet.get(a['press_id'],0)<14
                             and not any(is_same_title(title_key(a), key) for key in titles)]
                    for a, source in zip(batch,pool.map(fetch,batch)):
                        if acquired>=wanted:
                            break
                        if not source:
                            skip += 1
                            continue
                        key = title_key(a)
                        if by_outlet.get(a['press_id'],0)>=14 or any(is_same_title(key, prior) for prior in titles):
                            continue
                        case, hint, named = take_case(a, source['body'],master)
                        selected.append({
                            'article_id':a['id'],'source_url':a['source_url'],'publisher':a['source_name'],
                            'press_id':a['press_id'],'published_at':a['published'],'stratum':period+'-'+kind,
                            'original_body_sha256':source['sha256'],'named_program_in_body':named,
                            'case':case,'reference_intro':hint,
                        })
                        titles.append(key)
                        by_outlet[a['press_id']] = by_outlet.get(a['press_id'],0)+1
                        acquired += 1
            print(period,kind,acquired,'/',wanted,flush=True)
    save(CACHE/'cases.json', selected)
    if len(selected)<100:
        raise SystemExit(f'Only {len(selected)} eligible originals. No evaluation run.')
    save(FROZEN, {'design':DESIGN,'frozen_at':now(),'article_count':len(selected),'source_unavailable':skip,
                  'development_article_ids':sorted(excluded),
                  'articles':[{**{k:v for k,v in s.items() if k not in ('case','reference_intro')},
                               'case_id':s['case']['case_id'],'pipeline_screened':s['case']['pipeline_screened']}
                              for s in selected]})
    print('Frozen',len(selected),'articles across',len(by_outlet),'outlets. Unavailable while sampling',skip)


if __name__=='__main__':
    prepare()
