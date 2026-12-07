"""Replace the published archive with only the citations retained on re-audit."""
from collections import Counter
import hashlib
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import DATA, load, save

KEEP='direct_broadcast_proven'
STATES={KEEP,'wrong_venue_or_requote','unresolved'}


def apply(audit, data=DATA):
    quote_file=data/'review/quotes.json'
    proof_file=data/'review/phase5_published_quote_audit.json'
    if proof_file.exists():
        raise ValueError('Phase 5 re-audit already applied')
    quotes=load(quote_file,[])
    articles={row['id']:row for row in load(data/'raw/articles.json',[])}
    rows=audit['quotes']
    indexed={r['quote_id']:r for r in rows}
    if len(indexed)!=len(rows) or set(indexed)!={q['quote_id'] for q in quotes}:
        raise ValueError('re-audit must cover each previously published quote exactly once')
    saved=[]
    for q in quotes:
        reviewed=indexed[q['quote_id']]
        identity=hashlib.sha256(q['quote_text'].encode()).hexdigest()
        if (reviewed['status'] not in STATES or reviewed['literal_sha256']!=identity
                or reviewed['article_id']!=q['evidence_article_id']):
            raise ValueError('stale quote evidence or invalid outcome')
        reviewed['publication_decision']='keep' if reviewed['status']==KEEP else 'withdraw'
        if reviewed['status']==KEEP:
            q['phase5_original_source_checked']=True
            for corroboration in reviewed.get('corroborating_sources',[]):
                article=articles.get(corroboration['article_id'],{})
                if (corroboration.get('literal_is_contiguous') and corroboration.get('venue_explicit')
                        and article.get('verification_status')=='verified' and not article.get('dup_of')
                        and q['channel_id'] in article.get('channel_ids',[])
                        and corroboration.get('source_url')==article.get('source_url')
                        and article['id'] not in q['related_articles']):
                    q['related_articles'].append(article['id'])
            saved.append(q)
    audit['review_kind']='AI original-source review; no human review'
    audit['publication_counts']=dict(Counter(r['publication_decision'] for r in rows))
    save(proof_file,audit)
    save(quote_file,saved)
    return len(saved),len(quotes)-len(saved)


if __name__=='__main__':
    kept,withdrawn=apply(load(Path(sys.argv[1])))
    print('Retained after source review',kept,'withdrawn',withdrawn)
