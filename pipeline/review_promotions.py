"""Apply explicit source-reviewed decisions to held two-model candidates."""
from __future__ import annotations
import argparse
import datetime as dt
import hashlib
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.ai_quotes import article_fingerprint, fetch_body, publication_budget, quote_record, report_quotes, reviewed_literals, validate_decision
from pipeline.common import DATA, ROOT, channels, day, digest, load, now, safe_url, save
from pipeline.quote_evidence import assess
from pipeline.quotes import verified


def anchored_date(decision, original, article):
    evidence = decision.get('date_evidence', '')
    date = decision.get('spoken_date')
    if not date:
        return None
    normalized = dt.date.fromisoformat(date)
    year, month, ordinal = normalized.year, normalized.month, normalized.day
    explicit = re.search(rf'(?<!\d){year}\s*[-.년]\s*0?{month}\s*[-.월]\s*0?{ordinal}(?!\d)', evidence)
    if (not explicit or not evidence or evidence not in original or len(evidence)>650
            or not re.search(r'방송|출연|인터뷰',evidence) or date>day(article['published'])):
        raise ValueError('spoken date needs an explicit original broadcast date')
    return normalized.isoformat()


def apply(decisions, source_dir, reviewer, data=DATA, master=None, stamp=None):
    """Validate the whole decision set before changing any stored result."""
    if not reviewer.strip():
        raise ValueError('named reviewer required')
    stamp = stamp or now()
    strict_mode = load(data/'config.json',{}).get('quote_publication_mode')=='operator_review'
    master = master if master is not None else channels()
    channel_hosts = {c['channel_id']: c['host_names'] for c in master}
    article_path = data/'raw/articles.json'
    cache_path = data/'processed/ai_quote_cache.json'
    quote_path = data/'review/quotes.json'
    audit_path = data/'review/quote_promotion_reviews.json'
    articles = load(article_path, [])
    by_id = {a['id']: a for a in articles}
    cache = load(cache_path, {})
    quotes = load(quote_path, [])
    audit = load(audit_path, [])
    accepted = excluded = resolved = 0
    for decision in decisions:
        aid = decision['article_id']
        proof = decision['candidate_hash']
        if not all(isinstance(key,str) and re.fullmatch(r'[a-f0-9]{24}',key) for key in (aid,proof)):
            raise ValueError('invalid article or quotation identifier')
        article = by_id.get(aid)
        record = cache.get(aid)
        fingerprint = article_fingerprint(article) if article else None
        if article and isinstance(record, dict) and proof in reviewed_literals(
            audit, article, record.get('original_body_sha256'), fingerprint, ('approve', 'archive_only')
        ):
            continue
        if (not article or article.get('dup_of') or not safe_url(article.get('source_url'))
                or not isinstance(record,dict) or proof not in record.get('pending_promotion_hashes',[])
                or record.get('article_fingerprint')!=fingerprint):
            raise ValueError('candidate no longer matches the held article revision')
        snapshot = load(source_dir/(aid+'.json'), {})
        body = snapshot.get('body','')
        original_hash = hashlib.sha256(body.encode()).hexdigest()
        if (not body or snapshot.get('source_url')!=article['source_url']
                or original_hash!=record.get('original_body_sha256')
                or decision.get('original_body_sha256', original_hash)!=original_hash
                or decision.get('article_fingerprint', fingerprint)!=fingerprint):
            raise ValueError('review source does not match the previously checked original')
        quotes_by_hash = {digest(match.group(1) or match.group(2)):match.group(1) or match.group(2)
                          for match in report_quotes(body)}
        literal = quotes_by_hash.get(proof)
        if not literal:
            raise ValueError('literal reporting clause not found in source')
        action = decision.get('action')
        reason = (decision.get('reason') or '').strip()
        if action not in ('approve','archive_only') or not reason or len(reason)>250:
            raise ValueError('review decision and short reason required')
        if action=='approve':
            if not publication_budget(literal,aid,quotes):
                raise ValueError('source excerpt quota exceeded')
            context = (decision.get('context_summary') or '').strip()
            topic = (decision.get('topic') or '').strip()
            if not topic or len(topic)>60 or len(context)>160:
                raise ValueError('invalid context summary or topic')
            reviewed = {
                'speaker_name':decision.get('speaker_name'),'speaker_role':decision.get('speaker_role'),
                'channel_id':decision.get('channel_id'),'speaker_evidence':decision.get('evidence_excerpt',''),
                'venue_evidence':decision.get('venue_evidence',''),'related':True,'direct':True,
                'context_summary':context,'topic':topic,
            }
            case={'quote_text':literal}
            if not validate_decision(case,reviewed,body,master):
                raise ValueError('literal attribution or venue proof is missing')
            if strict_mode:
                if (decision.get('medium')!='tracked_broadcast' or decision.get('direct') is not True
                        or decision.get('relay') is not False):
                    raise ValueError('explicit broadcast, direct-speech and no-relay review required')
                outcome=assess({**case,'context':body,'channels':master,'published_at':article['published']},{
                    **reviewed,'speaker_proof':reviewed['speaker_evidence'],'venue_proof':reviewed['venue_evidence'],
                    'medium':decision['medium'],'direct':True,'relay':False,'literal_exact':True,
                    'context_proof':decision.get('context_proof',''),
                })
                if not outcome['eligible']:
                    raise ValueError('speaker, broadcast venue or context was not independently established')
            date = anchored_date(decision,body,article)
            quote = quote_record(case,reviewed,article,original_hash,date)
            quote.update(reviewed_by=reviewer,reviewed_at=stamp,
                         review_protocol='explicit_after_cross_model_hold',
                         collection_lane='historical' if record.get('lane')=='historical' else 'daily')
            article['channel_ids']=sorted(set(article.get('channel_ids',[]))|{reviewed['channel_id']})
            if article.get('verification_status')!='verified':
                article.update(verification_status='verified',reviewed_by=reviewer,reviewed_at=stamp,
                               original_body_sha256=original_hash)
            if not verified(quote,by_id,channel_hosts):
                raise ValueError('quote failed the archive gate')
            if not any(q['quote_id']==quote['quote_id'] for q in quotes):
                quotes.append(quote)
                accepted += 1
        else:
            excluded += 1
        audit.append({'article_id':aid,'candidate_hash':proof,'source_url':article['source_url'],
                      'article_fingerprint':fingerprint,
                      'original_body_sha256':original_hash,'decision':action,'reason':reason,
                      'reviewed_by':reviewer,'reviewed_at':stamp})
        record['pending_promotion_hashes']=[key for key in record['pending_promotion_hashes'] if key!=proof]
        resolved += 1
    if resolved:
        for path,rows in ((article_path,articles),(quote_path,quotes),(cache_path,cache),(audit_path,audit)):
            save(path,rows)
    return accepted,excluded


def prepare(source_dir, limit=8):
    """Reconstruct short review candidates in the ignored local cache."""
    target=source_dir.resolve()
    if ROOT/'.cache' not in target.parents:
        raise ValueError('review source packets must remain under the ignored .cache directory')
    if not 1<=limit<=20:
        raise ValueError('prepare between one and twenty source articles')
    sources=load(DATA/'processed/ai_quote_cache.json',{})
    queue=[a for a in load(DATA/'raw/articles.json',[]) if not a.get('dup_of')
           and isinstance(sources.get(a['id']),dict)
           and sources[a['id']].get('pending_promotion_hashes')][:limit]
    ready=0
    for a in queue:
        try:
            snapshot=fetch_body(a)
        except Exception:
            snapshot=None
        entry=sources[a['id']]
        if not snapshot or snapshot['sha256']!=entry.get('original_body_sha256'):
            continue
        requested=set(entry['pending_promotion_hashes'])
        matches=[]
        for match in report_quotes(snapshot['body']):
            literal=match.group(1) or match.group(2)
            key=digest(literal)
            if key in requested:
                matches.append({'candidate_hash':key,'quote_text':literal,'offset':match.start()})
        if not matches:
            continue
        save(target/(a['id']+'.json'),{'source_url':a['source_url'],'body':snapshot['body'],
              'sha256':snapshot['sha256'],'candidates':matches})
        ready += 1
    return ready,len(queue)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('decisions',type=Path,nargs='?')
    parser.add_argument('--source-dir',type=Path,required=True)
    parser.add_argument('--reviewer')
    parser.add_argument('--prepare',type=int,metavar='LIMIT')
    args=parser.parse_args()
    if args.prepare is not None:
        if args.decisions or args.reviewer:
            parser.error('prepare and apply are separate operations')
        ready,attempted=prepare(args.source_dir,args.prepare)
        print(f'Private source review packets: {ready}/{attempted} ready.')
        return
    if not args.decisions or not args.reviewer:
        parser.error('decision file and reviewer are required to apply a review')
    accepted,excluded=apply(load(args.decisions,[]),args.source_dir,args.reviewer)
    print(f'Source review: {accepted} added; {excluded} retained without publication.')


if __name__=='__main__':
    main()
