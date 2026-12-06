"""Reuse completed holdout decisions without another paid request.

Apply the production source gate exactly; an independent reference that
disagrees is a reason to leave an item under review rather than to release it.
"""
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.ai_quotes import (VERSION, agreement, article_fingerprint, broadcast_date, candidates,
                               ground_decision, publication_budget, quote_record, validate_decision)
from pipeline.common import DATA, channels, day, digest, load, now, save
from tools.quote_holdout_sample import CACHE
from tools.run_quote_holdout import identity_matches


def run():
    if not (DATA/'review/phase4_holdout_results.json').exists():
        raise SystemExit('Score the fixed holdout before separately importing archive quotes.')
    master=channels()
    by_channel={c['channel_id']:c for c in master}
    labels={r['case_id']:r for r in load(DATA/'review/phase4_holdout_labels.json')}
    predictions={p:load(CACHE/(p+'.json')) for p in ('gemini','openai')}
    articles=load(DATA/'raw/articles.json',[])
    by_article={a['id']:a for a in articles}
    quotes=load(DATA/'review/quotes.json',[])
    cache=load(DATA/'processed/ai_quote_cache.json',{})
    imported=[]
    for sampled in load(CACHE/'cases.json',[]):
        case=sampled['case']
        case_id=case['case_id']
        aid=sampled['article_id']
        article=by_article.get(aid)
        if not article or article.get('dup_of') or day(article['published'])<'2024-12-01':
            continue
        if not all(case_id in predictions[p] for p in predictions):
            continue
        original=load(CACHE/'sources'/(aid+'.json'),{})
        if original.get('sha256')!=sampled['original_body_sha256'] or article['source_url']!=sampled['source_url']:
            continue
        body=original['body']
        known={digest(c['quote_text']) for c in candidates(article,body,master)}
        prior=cache.get(aid) or {}
        if prior!=VERSION:
            reviewed={digest(case['quote_text'])}
            if isinstance(prior,dict) and prior.get('original_body_sha256')==original['sha256']:
                reviewed.update(prior.get('reviewed_candidate_hashes',[]))
            cache[aid]={'day':now()[:10],'extractor_version':VERSION,'lane':'historical',
                        'article_fingerprint':article_fingerprint(article),
                        'original_body_sha256':original['sha256'],
                        'state':'complete' if known<=reviewed else 'partial_complete',
                        'body_candidate_hashes':sorted(known),'reviewed_candidate_hashes':sorted(reviewed)}
        gold=labels[case_id]
        first,second=(ground_decision(case,predictions[p][case_id],body,master) for p in ('gemini','openai'))
        if not (gold['reviewable'] and gold['eligible'] and identity_matches(first,gold)
                and agreement(first,second) and all(validate_decision(case,d,body,master) for d in (first,second))):
            continue
        if any(q['evidence_article_id']==aid and q['quote_text']==case['quote_text'] and
               q['speaker_name']==first['speaker_name'] for q in quotes):
            continue
        if not publication_budget(case['quote_text'],aid,quotes):
            continue
        event=broadcast_date(first,second,article,by_channel[first['channel_id']])
        quote=quote_record(case,first,article,original['sha256'],event)
        quote.update(collection_lane='historical',review_protocol='frozen_holdout_plus_original')
        if article['verification_status']!='verified':
            article.update(verification_status='verified',reviewed_by='pipeline/'+VERSION,
                           reviewed_at=now(),original_body_sha256=original['sha256'])
        article['channel_ids']=sorted(set(article.get('channel_ids',[]))|{first['channel_id']})
        quotes.append(quote)
        imported.append({'quote_id':quote['quote_id'],'article_id':aid,
                         'published_at':article['published'],'source_name':article['source_name']})
    save(DATA/'raw/articles.json',articles)
    save(DATA/'review/quotes.json',quotes)
    save(DATA/'processed/ai_quote_cache.json',cache)
    if imported:
        index=DATA/'review/phase4_archive_import.json'
        records={r['quote_id']:r for r in load(index,[])}
        records.update({r['quote_id']:r for r in imported})
        save(index,list(records.values()))
    print('Additional archive quotes:',len(imported))
    if imported:
        print('Reporting dates:', min(r['published_at'] for r in imported),
              max(r['published_at'] for r in imported))


if __name__=='__main__':
    run()
