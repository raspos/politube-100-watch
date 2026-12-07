from __future__ import annotations
import csv
import hashlib
import io
import os
import shutil
import sys
from collections import defaultdict
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.common import DATA, ROOT, channels, day, load, now, save, safe_url
from pipeline.metrics import channel_metrics, headline_observation_date, overview, offset, window_dates, complete_sum, change, snapshot_at, nmi, money_total, unique_articles, news_summary
from pipeline.quotes import consolidate, verified
from pipeline.youtube_policy import prune, publication, aggregation_enabled, derived_enabled
from bokwatch.press import load_outlets, validate_config
from pipeline.phase3_metrics import (
    cohort_id, overall_cohort_id, enrich_rows, issues, market, news_days, news_volume, refresh_news_review, relations, volume_health,
)
from pipeline.quote_pages import prepare_quote_pages, write_quote_pages
from pipeline.weekly import weekly_report, write_weekly_exports
from pipeline.ai_quotes import automatic_publication_allowed, publication_mode_allows_automatic

def build():
    prune()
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
    valid_articles = [a for a in articles if not a.get('dup_of') and a.get('verification_status') == 'verified' and a.get('reviewed_by') and a.get('reviewed_at') and safe_url(a.get('source_url'))]
    article_index = {a['id']: a for a in valid_articles}
    channel_hosts = {c['channel_id']: c['host_names'] for c in master}
    quotes = consolidate([q for q in load(DATA / 'review/quotes.json', []) if verified(q, article_index, channel_hosts) and q.get('channel_id') in known],article_index)
    money = load(DATA / 'raw/superchat.json', [])
    from pipeline.import_data import validate_money
    validate_money(money)
    corpus = load(DATA / 'raw/corpus.json', {})
    corpus['current_registry_sha256'] = fingerprint
    date = day(now())
    youtube_date = headline_observation_date(snapshots, (c['channel_id'] for c in included), date)
    logs = load(DATA / 'processed/status.json', {})
    # Targeted keyword results are a sample. No claims of full-period coverage from a single successful call.
    coverage = load(DATA / 'raw/news_coverage.json', {})
    ledger = refresh_news_review(load(DATA / 'processed/news_volume_daily.json', []), articles)
    orientation_scope = cohort_id(master, fingerprint, coverage)
    scope = overall_cohort_id(master, fingerprint, coverage)
    volume = news_volume(ledger, scope, master, date, orientation_scope=orientation_scope)
    volume['health'] = volume_health(ledger, scope, articles, date, coverage=coverage,
        review=load(DATA/'processed/news_verification.json', {}), master=master,
        registry_hash=fingerprint, orientation_scope=orientation_scope)
    comparable = all(d in coverage.get('complete_dates', []) for d in window_dates(offset(date, -59), date))
    news_available = bool(valid_articles or coverage.get('observed_at'))
    by_channel = defaultdict(list)
    for sample in snapshots:
        by_channel[sample['channel_id']].append(sample)
    rows = [channel_metrics(c, by_channel[c['channel_id']], valid_articles, quotes, money, corpus,
                            config['nmi_baseline'], date, news_available, youtube_date=youtube_date) for c in master]
    aggregate=aggregation_enabled();derived=derived_enabled()
    for row in rows:
        latest = snapshot_at(by_channel[row['channel_id']], row['channel_id'], youtube_date) or {}
        row['total_views']=latest.get('views')
        row['video_count']=latest.get('videos')
        row['master_channel_name']=row['channel_name']
        row['channel_name']=latest.get('observed_channel_name') or row['channel_name']
    video_records = load(DATA / 'raw/videos.json', [])
    for row in rows:
        row['selection_subscribers'] = row.get('selection_observation', {}).get('subscribers')
        row['selection_source_url'] = row.get('selection_observation', {}).get('source_url')
        row['selection_date'] = row.get('selection_observation', {}).get('source_date')
        row['news'] = news_summary(valid_articles, quotes, [row['channel_id']], date, news_available, comparable)
        row['news_growth'] = row['news']['change30']
        sample = [v for v in video_records if v['channel_id'] == row['channel_id'] and v.get('source_url')]
        total=complete_sum(v.get('views') for v in sample) if derived else None
        row['average_recent_video_views'] = total/len(sample) if total is not None and sample else None
        row['recent_video_sample_size'] = len(sample)
        cited_ids = {aid for q in quotes if q['channel_id'] == row['channel_id'] for aid in q['related_articles']}
        row['direct_citation_articles30'] = len([a for a in unique_articles(valid_articles, [row['channel_id']]) if a['id'] in cited_ids and offset(date,-29) <= day(a['published']) <= date]) if news_available else None
    enrich_rows(rows, snapshots, valid_articles, quotes, date, aggregate and derived, youtube_date=youtube_date)
    series = []
    dates = sorted({s['date'] for s in snapshots} | {r['date'] for r in money} | {r['date'] for r in corpus.get('daily', [])} | {day(a['published']) for a in valid_articles})
    article_days = news_days(valid_articles)
    ids = [c['channel_id'] for c in included]
    groups = {group: [c['channel_id'] for c in included if c['political_orientation'] == group]
              for group in ['progressive', 'conservative', 'unclassified']}
    for d in dates:
        latest = {cid: snapshot_at(by_channel[cid], cid, d) or {} for cid in ids}
        view_deltas = {cid: change(by_channel[cid], cid, d, 1, 'views') for cid in ids} if aggregate and derived else {}
        daily_article_ids = set().union(*(article_days[cid].get(d, set()) for cid in ids))
        item = {'date': d, 'subscribers': complete_sum(latest[cid].get('subscribers') for cid in ids) if aggregate else None,
                'total_views': complete_sum(latest[cid].get('views') for cid in ids) if aggregate else None,
                'views': complete_sum(view_deltas.get(cid) for cid in ids),
                'superchat': complete_sum(money_total(money, cid, d, d) for cid in ids),
                'nmi': nmi(valid_articles, corpus, ids, d, d, config['nmi_baseline']) if ids else None,
                'news': len(daily_article_ids) if daily_article_ids else None}
        for group, members in groups.items():
            item[group] = complete_sum(view_deltas.get(cid) for cid in members)
        series.append(item)
    for row in rows:
        by_date = {s['date']: s for s in row['history']}
        for d in dates:
            by_date.setdefault(d, {'date': d, 'subscribers': None, 'views': None})
        row['history'] = sorted(by_date.values(), key=lambda s: s['date'])
        for item in row['history']:
            item['superchat'] = money_total(money, row['channel_id'], item['date'], item['date'])
            daily_matches = article_days[row['channel_id']].get(item['date'], set())
            item['news'] = len(daily_matches) if daily_matches else None
    public_quotes = [{k: v for k, v in q.items() if k not in ['evidence_excerpt','venue_evidence', 'reviewed_by']} for q in quotes]
    latest_success = max([s['collected_at'] for s in snapshots] + [a['reviewed_at'] for a in valid_articles], default=None)
    news = news_summary(valid_articles, quotes, ids, date, news_available, comparable)
    for row in rows:
        row['news_share30'] = row['news30'] / news['days30'] * 100 if row['included'] and news['days30'] else None
    news['groups'] = {g: news_summary(valid_articles, quotes, [c['channel_id'] for c in included if c['political_orientation'] == g], date, news_available, comparable) for g in ['progressive','conservative','unclassified']}
    news['coverage'] = coverage
    payload = {'schema_version': 1, 'built_at': now(), 'as_of': date, 'youtube_as_of': youtube_date, 'last_data_at': latest_success,
               'target_channels': 100, 'outlets_count': 47, 'registry_sha256': fingerprint,
               'status': logs, 'channels': rows, 'series': series,
               'overview': overview(rows, snapshots, valid_articles, quotes, corpus, config['nmi_baseline'],
                                    date, news_available, money, youtube_date=youtube_date),
               'quotes': public_quotes,
               'articles': [{k: a[k] for k in ['id','title','published','source_url','source_name','channel_ids','dup_of'] if k in a} for a in valid_articles],
               'events': [e for e in load(DATA / 'events.json', []) if e.get('verified') and safe_url(e['source_url'])],
               'videos': [v for v in video_records if v['channel_id'] in known and safe_url(v.get('source_url'), ['youtube.com'])],
               'baseline': config['nmi_baseline'], 'news_complete': comparable, 'news': news,
               'pending_articles': sum(a.get('verification_status') == 'pending' and not a.get('dup_of') for a in articles),
               'pending_quotes': load(DATA / 'processed/quote_review_counts.json', {}).get('pending', 0),
               'outlets': [{'id': o['id'], 'name': o['name'], 'type': o['type']} for o in registry],
               'usage': load(DATA / 'processed/usage.json', [])[-90:]}
    payload['selection'] = {'subscribers': complete_sum(c.get('selection_observation', {}).get('subscribers') for c in included), 'date': '2026-12-06', 'source': '이슈타운·lazytube 공개 순위', 'api_measured': False}
    payload['groups'] = {
        group: overview([r for r in rows if r['political_orientation'] == group], snapshots, valid_articles,
                        quotes, corpus, config['nmi_baseline'], date, news_available, money, youtube_date=youtube_date)
        for group in ['progressive', 'conservative', 'unclassified']
    }
    payload['market']=market(rows,snapshots,aggregate and derived)
    payload['relations'] = relations(rows, volume, articles, quotes, date, aggregate and derived and youtube_date == date)
    payload['issues'] = issues(valid_articles, quotes, date, volume, sample_records=articles)
    payload['news_volume'] = {key: value for key, value in volume.items() if not key.startswith('comparison_')}
    row_by_id = {row['channel_id']: row for row in rows}
    for item in payload['relations']['details']:
        channel = row_by_id[item['channel_id']]
        for metric in ['news_per_million_views30', 'citations_per_million_views30']:
            channel[metric] = item[metric]
    payload['quote_evaluation']=load(DATA/'review/ai_quote_evaluation.json',{'sample_size':0,'automatic_publication_enabled':False})
    payload['quote_holdout']=load(DATA/'review/phase4_holdout_results.json')
    payload['quote_auto_publication']=publication_mode_allows_automatic(DATA) and automatic_publication_allowed(payload['quote_holdout'])
    payload['quote_model_comparison']=load(DATA/'review/phase5_model_comparison.json')
    quote_reaudit=load(DATA/'review/phase5_published_quote_audit.json',{})
    payload['quote_source_reaudit']={k:v for k,v in quote_reaudit.items() if k in ('audited_at','counts','publication_counts','review_kind')}
    promotion_reviews=load(DATA/'review/quote_promotion_reviews.json',[])
    promotion_cache=load(DATA/'processed/ai_quote_cache.json',{})
    payload['quote_publication_review']={
        'awaiting':sum(len(row.get('pending_promotion_hashes',[])) for row in promotion_cache.values() if isinstance(row,dict)),
        'approved':sum(row.get('decision')=='approve' for row in promotion_reviews),
        'not_published':sum(row.get('decision')=='archive_only' for row in promotion_reviews),
    }
    payload['quote_backlog']=load(DATA/'processed/quote_review_counts.json',{})
    payload['quote_operations']=load(DATA/'processed/quote_operations.json',[])[-30:]
    payload['weekly']=weekly_report(master,snapshots,ledger,scope,articles,quotes,date,youtube_enabled=aggregate and derived)
    for row in rows:row['news_volume_index7']=payload['news_volume']['channels'].get(row['channel_id'],{}).get('index7')
    publication(payload)
    payload['youtube_collection']=load(DATA/'processed/youtube_collection.json',{})
    payload['youtube_collection']['cross_owner_statistic_totals_published']=payload['overview'].get('subscribers') is not None
    target = ROOT / 'dist'
    target.mkdir(exist_ok=True)
    shutil.copytree(ROOT / 'site', target, dirs_exist_ok=True)
    page_index = prepare_quote_pages(payload,article_index)
    page_counts = write_quote_pages(target,payload,page_index,config['site_url'])
    write_weekly_exports(target,payload['weekly'])
    save(target / 'data/dashboard.json', payload)
    save(DATA / 'processed/dashboard.json', payload)
    comparison=[{'channel_id':r['channel_id'],'master_name':r['master_channel_name'],'api_name':r['channel_name'],
                 'external_subscribers':r['selection_subscribers'],'external_date':r['selection_date'],'external_source_url':r['selection_source_url'],
                 'api_subscribers':r['subscribers'],'api_collected_at':r['collected_at']} for r in rows if r.get('collected_at')]
    save(target/'data/youtube-comparison.json',comparison)
    usage=load(DATA/'processed/usage.json',[])
    ai_usage = load(DATA / 'processed/ai_usage.json', [])
    monthly_ai = [entry for entry in ai_usage if entry['at'][:7]==date[:7]]
    model_costs = {model:{
        'calls':sum(entry['model']==model for entry in monthly_ai),
        'estimated_usd':sum(entry.get('actual_usd') or 0 for entry in monthly_ai if entry['model']==model),
    } for model in sorted({entry['model'] for entry in monthly_ai})}
    last_quote_run = next(iter(reversed(payload['quote_operations'])), {})
    quote_costs={'by_model_month':model_costs,'maximum_month_usd':10,
                 'estimated_usd_per_completed_article':(last_quote_run.get('estimated_usd',0)/last_quote_run['articles_completed']
                     if last_quote_run.get('articles_completed') and not last_quote_run.get('unknown_cost_calls') else None),
                 'estimated_usd_per_published_quote':(last_quote_run.get('estimated_usd',0)/last_quote_run['quotes_added']
                     if last_quote_run.get('quotes_added') and not last_quote_run.get('unknown_cost_calls') else None)}
    report={'as_of':date,'youtube_as_of':youtube_date,'built_at':payload['built_at'],'channels':len(included),'target':100,
            'orientations':{g:sum(c['political_orientation']==g for c in included) for g in ['progressive','conservative','unclassified']},
            'identity_verified':sum(c.get('identity_verification',{}).get('verified') is True for c in included),
            'external_subscriber_observations':sum(c.get('selection_observation',{}).get('subscribers') is not None for c in included),
            'youtube_api_subscriber_channels':sum(r['subscribers'] is not None for r in rows if r['included']),
            'youtube_api_view_channels':sum(r['total_views'] is not None for r in rows if r['included']),
            'news_records':len(articles),'news_unique_after_dedupe':sum(not a.get('dup_of') for a in articles),
            'verified_articles':len(valid_articles),'verified_quotes':len(quotes),'pending_articles':payload['pending_articles'],
            'quote_backlog':payload['quote_backlog'],'quote_holdout':payload['quote_holdout'],
            'quote_auto_publication':payload['quote_auto_publication'],
            'quote_model_comparison':payload['quote_model_comparison'],'quote_source_reaudit':payload['quote_source_reaudit'],
            'quote_costs':quote_costs,
            'quote_publication_review':payload['quote_publication_review'],
            'quote_operations':payload['quote_operations'],
            'archive_quotes':{'count':sum(q.get('collection_lane')=='historical' for q in quotes),
                              'start':min((q['published_at'] for q in quotes if q.get('collection_lane')=='historical'),default=None),
                              'end':max((q['published_at'] for q in quotes if q.get('collection_lane')=='historical'),default=None)},
            'search_pages':page_counts,'weekly':{k:payload['weekly'][k] for k in ('status','period','coverage')},
            'news':news,'collection_period':{'start':min([a.get('collected_at') for a in articles if a.get('collected_at')],default=None),'end':max([a.get('collected_at') for a in articles if a.get('collected_at')],default=None)},
            'verified_news_publication_period':{'start':min([a['published'] for a in valid_articles],default=None),'end':max([a['published'] for a in valid_articles],default=None)},
            'api_calls_today':{k:sum(r.get('calls',0) for r in usage if r['component']==k and day(r['at'])==date) for k in ['youtube','news','news_review','ai_quotes']},
            'monthly_requests_projection':{'news':coverage.get('query_count',0)*30,'youtube_when_enabled':202*30},
            'monthly_cost_krw':{'additional_fixed_server_runner':0,'llm':None,'news_contract':None,'historical_data_contract':None,'total':None},
            'ai_usage':{'calls':len(ai_usage),'actual_usd':sum(r.get('actual_usd') or 0 for r in ai_usage),'unknown_cost_calls':sum(r.get('actual_usd') is None for r in ai_usage)},
            'quote_evaluation':payload['quote_evaluation'],'news_volume':{k:v for k,v in payload['news_volume'].items() if k not in ['channels','groups']},
            'youtube_observation_period':payload['market']['observations'],
            'schedule_kst':'09:17','status':logs,'site_url':config['site_url'],'history_since_2024_available':False,
            'source_commit':os.getenv('GITHUB_SHA'),'workflow_run_url':('https://github.com/'+os.environ['GITHUB_REPOSITORY']+'/actions/runs/'+os.environ['GITHUB_RUN_ID']) if os.getenv('GITHUB_RUN_ID') else None,
            'youtube_collection':payload['youtube_collection'],'youtube_policy':payload['youtube_policy'],
            'youtube_totals':{k:payload['overview'].get(k) for k in ['subscribers','total_views','video_count']},
            'unresolved':([] if payload['youtube_collection'].get('authentication_verified') else ['YouTube API 인증 미확인'])+([] if aggregate and derived and payload['youtube_policy']['long_term_authorization'] else ['API 예외 승인 범위 확인'])+['Playboard 과거 자료·재이용 권한','정식 NMI 분모와 기준 기간']+([] if volume['baseline'] else ['뉴스언급량 지수 기준일 30일 확보'])+([] if payload['relations']['enabled'] else ['같은 30일의 조회수·뉴스 비교 기간 확보'])}
    # Aggregates share the approved finite lifetime; do not freeze them in Git history.
    save(ROOT/'docs/phase2-status.json',{k:v for k,v in report.items() if k!='youtube_totals'})
    save(target/'data/operating-status.json',report)
    save(target / 'downloads/channels.json', rows)
    fields = ['channel_id','channel_name','political_orientation','subscribers','total_views','video_count','selection_subscribers','selection_source_url','selection_date','views24h','views7','views30','delta7','delta30','observed_peak','observed_drawdown','peak','drawdown','views_growth','superchat30','news7','news30','news_outlets30','news_volume_index7','nmi','quotes30','verified_quotes','total_views_per_subscriber','average_video_views','source_url','collected_at']
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=fields, extrasaction='ignore')
    writer.writeheader()
    for r in rows:
        writer.writerow({k: 'N/A' if r.get(k) is None else r.get(k) for k in fields})
    (target / 'downloads/channels.csv').write_text('\ufeff' + stream.getvalue(), encoding='utf-8')
    print(f'Build OK: {len(rows)} channels, {len(valid_articles)} verified articles, {len(quotes)} verified quotes, 47 outlets')

if __name__ == '__main__':
    build()
