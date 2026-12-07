"""Collect distinct existing public sources for the Phase 5 evidence study."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import random
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.ai_quotes import QUOTATION, fetch_body, report_quotes
from pipeline.common import DATA, ROOT, channels, day, digest, load, save
from pipeline.verify_news import literal_channel_ids, search_literal_channel_ids

CACHE=ROOT/'.cache/phase5-study'
VENUE=re.compile(r'유튜브|출연|방송|인터뷰')
OTHER=re.compile(r'입장문|성명서|보도자료|페이스북|사회관계망|인스타그램|SNS|전해졌다|라는 취지|라디오|최고위원회의|기자회견')


def earlier_ids():
    values={r['article_id'] for r in load(DATA/'review/ai_quote_gold_manifest.json',[])}
    values.update(r['article_id'] for r in load(DATA/'review/phase4_holdout_manifest.json',{}).get('articles',[]))
    for q in load(DATA/'review/quotes.json',[]):
        values.update(q['related_articles'])
    return values


def original(article):
    file=CACHE/'originals'/(article['id']+'.json')
    if source:=load(file):
        return source
    try:
        source=fetch_body(article)
    except Exception:
        return None
    if source:
        save(file,source)
    return source


def candidates(article, source, master):
    body=source['body']
    original_direct={m.start() for m in report_quotes(body)}
    records=[]
    for m in QUOTATION.finditer(body):
        quote=m.group(1) or m.group(2)
        if len(quote.split())>25:
            continue
        prefix=body[max(0,m.start()-400):m.start()]
        local=body[max(0,m.start()-400):min(len(body),m.end()+160)]
        possible=literal_channel_ids(prefix,master)
        has_venue=bool(possible and VENUE.search(prefix) and m.start() in original_direct)
        off_platform=bool(OTHER.search(prefix[-170:]))
        if not has_venue and not off_platform:
            continue
        source_channels=set(possible)|set(article.get('channel_ids',[]))|set(article.get('candidate_channel_ids',[]))
        choices=[{k:c[k] for k in ('channel_id','channel_name','aliases','host_names')}
                 for c in master if c['channel_id'] in source_channels]
        if not choices:
            continue
        records.append({'case_id':digest(article['id']+'|p5|'+str(m.start())+'|'+quote),
                        'article_id':article['id'],'published_at':article['published'],'original_url':article['source_url'],
                        'outlet':article['source_name'],'body_sha256':source['sha256'],'article_title':article['title'],
                        'quote_text':quote,'context':local,'channels':choices[:8],'offset':m.start(),
                        'direct_marker':m.start() in original_direct,'possible_venue':has_venue,
                        'possible_alternative':off_platform})
    return records


def collect(limit=180):
    excluded=earlier_ids()
    master=channels()
    rows=[a for a in load(DATA/'raw/articles.json',[]) if not a.get('dup_of')
          and a['id'] not in excluded and '2024-12-01'<=day(a['published'])<'2026-12-01']
    rng=random.Random('phase5-distinct-evidence-20261207')
    rng.shuffle(rows)
    def score(a):
        excerpt=a['title']+' '+(a.get('summary') or '')
        program=bool(search_literal_channel_ids(a,master))
        return (program and bool(VENUE.search(excerpt)),program, bool(QUOTATION.search(excerpt)))
    strong=sorted(rows,key=score,reverse=True)
    confusing=[a for a in rows if OTHER.search(a['title']+' '+(a.get('summary') or '')) and QUOTATION.search(a['title']+' '+(a.get('summary') or ''))]
    selected={}
    for left,right in zip(strong,confusing):
        selected[left['id']]=left
        selected[right['id']]=right
        if len(selected)>=limit:
            break
    for a in strong:
        if len(selected)>=limit:
            break
        selected[a['id']]=a
    records=[]
    acquired=0
    with ThreadPoolExecutor(max_workers=8) as pool:
        for i,(a,source) in enumerate(zip(selected.values(),pool.map(original,selected.values())),1):
            if source:
                acquired+=1
                records.extend(candidates(a,source,master))
            if i%30==0:
                print('Originals checked',i,'usable',acquired,'candidate contexts',len(records),flush=True)
    save(CACHE/'candidates.json',records)
    save(CACHE/'source_coverage.json',{'attempted':len(selected),'acquired':acquired,'contexts':len(records)})
    print('Collected',acquired,'originals with',len(records),'candidate contexts')


if __name__=='__main__':
    collect()
