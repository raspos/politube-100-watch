"""Bounded candidate-only news pilot. Never writes production articles or quotes.

Unreviewed article text and literal quote candidates remain in an ignored local
directory. Only counts and collection diagnostics are suitable for publication.
"""
from __future__ import annotations
import argparse
import copy
import os
from pathlib import Path
import re
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import DATA,ROOT,day,digest,load,now,save
from pipeline.collect_news import upstream,normalise,verified_outlet
from pipeline.quotes import extract
from bokwatch import dedupe

PRIVATE=DATA/'review/news_pilot_private'

def compact(text):
    return ''.join(text.split()).casefold()

def channel_terms(candidate):
    name=re.sub(r'^\[[^\]]+\]\s*','',candidate['channel_name']).strip()
    return list(dict.fromkeys([name,*candidate.get('aliases',[]),*candidate.get('search_keywords',[])]))

def query_plan(candidates):
    # One channel query and one host query per candidate: at most 20 requests for 10 candidates.
    plan=[]
    for candidate in candidates:
        terms=channel_terms(candidate)
        plan.append({'query':terms[0],'kind':'channel','channel_id':candidate['channel_id']})
        if candidate.get('host_names'):
            plan.append({'query':candidate['host_names'][0],'kind':'host','channel_id':candidate['channel_id']})
    return list({(p['query'],p['channel_id'],p['kind']):p for p in plan}.values())

def match_reason(article,candidate):
    text=compact(article.get('title','')+' '+article.get('summary',''))
    if any(compact(k) in text for k in candidate.get('exclusion_keywords',[]) if k):
        return {'kind':'excluded_keyword','terms':[]}
    matches=[k for k in channel_terms(candidate) if k and compact(k) in text]
    long=[k for k in matches if len(compact(k))>=3]
    if long:return {'kind':'channel_term','terms':long}
    # Two-character names such as 새날 are ordinary words too; never treat them as strong matches.
    if matches:return {'kind':'short_name_ambiguous','terms':matches}
    hosts=[n for n in candidate.get('host_names',[]) if n and compact(n) in text]
    if hosts:return {'kind':'host_only','terms':hosts}
    return {'kind':'unmatched','terms':[]}

def merge_samples(old,new):
    merged={a['id']:copy.deepcopy(a) for a in old}
    for article in new:
        previous=merged.get(article['id'])
        if previous:
            previous['retrieved_queries']=sorted(set(previous.get('retrieved_queries',[]))|set(article.get('retrieved_queries',[])))
            # Preserve explicit local review decisions when a URL is returned again.
        else:merged[article['id']]=copy.deepcopy(article)
    articles=sorted(merged.values(),key=lambda a:a['published'],reverse=True)
    dedupe.mark(articles)
    return articles

def summarize(articles,quotes,candidates,requests,calls,cache_hits,errors,raw_count,accepted_count,rejected_count,stamp,last_success):
    deduped=[a for a in articles if not a.get('dup_of')]
    by_channel=[]
    for c in candidates:
        counts={k:0 for k in ['channel_term','short_name_ambiguous','host_only','unmatched','excluded_keyword']}
        for a in deduped:
            reason=a.get('candidate_matches',{}).get(c['channel_id'])
            if reason:counts[reason['kind']]+=1
        by_channel.append({'channel_id':c['channel_id'],'channel_name':c['channel_name'],'lexical_candidates':counts['channel_term'],
                           'host_only_candidates':counts['host_only'],'ambiguous_short_name_candidates':counts['short_name_ambiguous'],
                           'excluded_keyword_candidates':counts['excluded_keyword']})
    outlets={}
    for a in deduped:outlets[a['source_name']]=outlets.get(a['source_name'],0)+1
    dates=[a['published'] for a in articles]
    scope_counts={k:0 for k in ['lexical_candidate_articles','host_only_review_articles','short_name_review_articles','unmatched_review_articles']}
    for a in deduped:
        kinds={v['kind'] for v in a.get('candidate_matches',{}).values()}
        group='lexical_candidate_articles' if 'channel_term' in kinds else 'host_only_review_articles' if 'host_only' in kinds else 'short_name_review_articles' if 'short_name_ambiguous' in kinds else 'unmatched_review_articles'
        scope_counts[group]+=1
    return {'schema_version':1,'pilot_only':True,'collected_at':stamp,'last_success_at':last_success,'outlets_registry_count':47,
            'candidate_channels':len(candidates),'planned_queries':len(requests),'api_calls':calls,'cache_hits':cache_hits,
            'api_errors':len(errors),'raw_items_returned':raw_count,'accepted_items_before_url_dedupe':accepted_count,
            'rejected_items_before_url_dedupe':rejected_count,'stored_unique_urls':len(articles),'duplicate_articles':len(articles)-len(deduped),
            'deduplicated_articles':len(deduped),'quote_candidates':len(quotes),'verified_quotes':0,
            'manual_reviewed_articles':sum(bool(a.get('pilot_review')) for a in articles),'precision':None,
            'full_article_reviewed_articles':sum(a.get('pilot_review',{}).get('scope')=='full_article' for a in articles),
            'nmi':None,'nmi_denominator_available':False,'published_articles':0,'published_quotes':0,
            'estimated_api_cost_krw':None,'by_channel':by_channel,'by_outlet':outlets,
            'publication_range':{'earliest':min(dates),'latest':max(dates)} if dates else None,
            'candidate_scope':scope_counts,
            'state':'partial' if errors and articles else 'failed' if errors else 'ok' if articles else 'empty'}

def write_review(articles,quotes):
    # Private local review file. No quotation candidates are committed or shipped to dist.
    clean=lambda s:str(s).replace('|','／').replace('\n',' ')
    lines=['# 뉴스 시험 수집 · 비공개 검토','',
           '확정 언급량·NMI·검증된 발언이 아닙니다. 채널명 문자열 일치와 진행자 이름 단독 일치를 나누어 원문에서 확인하세요.','',
           '| 기사 ID | 매체 | 보도일 | 제목·원문 | 중복 연결 |','| --- | --- | --- | --- | --- |']
    for a in articles:
        lines.append('| '+a['id']+' | '+clean(a['source_name'])+' | '+a['published']+' | ['+clean(a['title'])+']('+a['source_url']+') | '+str(a.get('dup_of',''))+' |')
    lines+=['','## 인용문 검토 후보','', '발언자·발언일·맥락은 미확정입니다. 원문 검증 전 공개할 수 없습니다.','']
    for q in quotes:
        lines.extend(['- '+q['quote_id']+' · '+q['evidence_article_id']+': '+clean(q['quote_text'])])
    (PRIVATE/'review.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')

def collect(display=20):
    if not 1<=display<=20:raise ValueError('Pilot display must be between 1 and 20')
    candidates=load(DATA/'review/channel_candidates.json',[])[:10]
    if not candidates:raise ValueError('No review candidates')
    cid,secret=os.getenv('NAVER_CLIENT_ID'),os.getenv('NAVER_CLIENT_SECRET')
    if not cid or not secret:raise ValueError('News API credentials unavailable')
    mod=upstream();matcher=mod.PressMatcher()
    if len(matcher.outlets)!=47:raise ValueError('Original 47-outlet registry required')
    stamp=now();plan=query_plan(candidates);old=load(PRIVATE/'articles.json',[])
    # Preserve earlier samples with insufficient publisher verification in a private quarantine.
    quarantined=load(PRIVATE/'quarantined_articles.json',[])
    accepted_old=[]
    for a in old:
        publisher=verified_outlet(a['source_url'],matcher)
        if publisher and publisher['id']==a['press_id']:accepted_old.append(a)
        else:quarantined.append({**a,'quarantine_reason':'publisher_host_not_explicitly_verified'})
    save(PRIVATE/'quarantined_articles.json',list({a['id']:a for a in quarantined}.values()))
    old=accepted_old
    new=[];errors=[];calls=cache_hits=raw_count=accepted=rejected=0
    for request in plan:
        query=request['query'];cache=ROOT/'.cache/news_pilot'/day(stamp)/(digest(query+'|'+str(display))+'.json')
        if cache.exists():items=load(cache);cache_hits+=1
        else:
            calls+=1
            items,error=mod.fetch_from_naver(cid,secret,query,display=display)
            if error:
                errors.append({'query':query,'reason':'API HUB request failed'})
                continue
            save(cache,items)
        raw_count+=len(items)
        for item in items:
            article=normalise(item,matcher,mod.clean_html)
            if not article or not article['title']:
                rejected+=1;continue
            accepted+=1
            article['retrieved_queries']=[query]
            article['candidate_matches']={c['channel_id']:match_reason(article,c) for c in candidates}
            article['candidate_channel_ids']=[k for k,v in article['candidate_matches'].items() if v['kind'] in ['channel_term','short_name_ambiguous','host_only']]
            article['pilot_only']=True
            new.append(article)
    articles=merge_samples(old,new)
    allowed_article_ids={a['id'] for a in articles}
    old_quotes=load(PRIVATE/'quotes.json',[])
    quarantined_quotes=load(PRIVATE/'quarantined_quotes.json',[])+[q for q in old_quotes if q['evidence_article_id'] not in allowed_article_ids]
    save(PRIVATE/'quarantined_quotes.json',list({q['quote_id']:q for q in quarantined_quotes}.values()))
    quote_map={q['quote_id']:q for q in old_quotes if q['evidence_article_id'] in allowed_article_ids}
    for article in articles:
        if article.get('dup_of'):continue
        for q in extract(article):quote_map.setdefault(q['quote_id'],{**q,'pilot_only':True})
    quotes=list(quote_map.values())
    save(PRIVATE/'articles.json',articles);save(PRIVATE/'quotes.json',quotes)
    save(PRIVATE/'query_plan.json',plan);save(PRIVATE/'errors.json',errors)
    previous=load(DATA/'review/news_pilot_summary.json',{})
    success=stamp if articles and not errors else previous.get('last_success_at')
    summary=summarize(articles,quotes,candidates,plan,calls,cache_hits,errors,raw_count,accepted,rejected,stamp,success)
    summary['quarantined_prior_articles']=len({a['id'] for a in quarantined})
    usage=load(PRIVATE/'usage.json',[]);usage.append({'at':stamp,'calls':calls,'cache_hits':cache_hits,'cost_krw':None,'state':summary['state']})
    summary['total_api_calls']=sum(r['calls'] for r in usage)
    save(DATA/'review/news_pilot_summary.json',summary)
    save(PRIVATE/'usage.json',usage)
    write_review(articles,quotes)
    return summary

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--display',type=int,default=20);args=parser.parse_args()
    import json
    print(json.dumps(collect(args.display),ensure_ascii=False))
