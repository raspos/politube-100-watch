"""Extract short literal quotes as review candidates; never publish generated attribution."""
from __future__ import annotations
import re
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.common import DATA, digest, load, now, save, safe_url, status

def extract(article):
    candidates = []
    seen = set()
    # API titles can be truncated inside a quote. Never bridge title and summary.
    for field in ['title', 'summary']:
      for match in re.finditer(r'“([^”\n]{8,120})”|"([^"\n]{8,120})"', article.get(field, '')):
        quote = match.group(1) or match.group(2)
        if quote in seen:
            continue
        seen.add(quote)
        candidates.append({'quote_id': digest(article['id'] + '|' + quote), 'speaker_name': None, 'channel_id': None,
                           'quote_text': quote, 'context_summary': None, 'topic': None, 'spoken_at': None,
                           'published_at': article['published'], 'source_name': article['source_name'],
                           'source_url': article['source_url'], 'related_articles': [article['id']],
                           'extraction_confidence': None, 'verification_status': 'pending', 'source_type': 'news',
                           'evidence_article_id': article['id'], 'extracted_field': field, 'extracted_at': now()})
    return candidates

def verified(quote, articles, channel_hosts=None):
    article = articles.get(quote.get('evidence_article_id'))
    if not article or quote.get('verification_status') != 'verified' or not quote.get('reviewed_by') or not quote.get('reviewed_at'):
        return False
    def has_hash(key):
        return bool(re.fullmatch(r'[a-f0-9]{64}',quote.get(key) or ''))

    literal_proof = quote.get('verification_method') == 'two_model_consensus_literal_original'
    if channel_hosts is not None:
        role=quote.get('speaker_role')
        if role=='host' and quote.get('speaker_name') not in channel_hosts.get(quote.get('channel_id'), []):return False
        if role=='guest':
            venue = quote.get('venue_evidence') or ''
            has_venue = has_hash('venue_evidence_sha256') if literal_proof else bool(quote.get('speaker_name') and quote['speaker_name'] in venue)
            if not (quote.get('venue_verified') is True and has_venue):return False
        if role not in ['host','guest']:return False
    literal = quote.get('quote_text', '')
    # Review supplies a short source excerpt with attribution, never the full article.
    evidence = quote.get('evidence_excerpt', '')
    source_match = (has_hash('original_body_sha256') and has_hash('speaker_evidence_sha256')) if literal_proof else bool(
        literal in evidence and quote.get('speaker_name') and quote['speaker_name'] in evidence)
    return bool(quote.get('speaker_name') and 8 <= len(literal) <= 120 and source_match
                and quote.get('channel_id') in article.get('channel_ids', []) and article.get('verification_status') == 'verified'
                and safe_url(quote.get('source_url')) and quote['source_url'] == article['source_url']
                and quote.get('speaker_name') and quote.get('topic') and quote.get('attribution_verified') is True
                and (quote.get('spoken_at') is None or quote.get('spoken_date_verified') is True))

def consolidate(quotes,articles=None):
    grouped = {}
    for q in quotes:
        # Unknown spoken dates require an explicit reviewer-provided event ID to merge.
        event = q.get('speech_event_id') or q.get('spoken_at') or q['quote_id']
        key = (q['speaker_name'], q['channel_id'], re.sub(r'\s+', '', q['quote_text']), event)
        if key not in grouped:
            grouped[key] = dict(q)
            grouped[key]['related_articles'] = list(q['related_articles'])
        else:
            grouped[key]['related_articles'] = sorted(set(grouped[key]['related_articles']) | set(q['related_articles']))
    for q in grouped.values():
        sources=[articles[aid] for aid in q['related_articles'] if articles and aid in articles]
        q['reporting_sources']=[{'article_id':a['id'],'source_name':a['source_name'],'source_url':a['source_url'],'published_at':a['published']} for a in sources]
        q['outlet_count']=len({a.get('press_id',a['source_name']) for a in sources}) if sources else 1
        q['latest_published_at']=max((a['published'] for a in sources),default=q.get('published_at'))
    return list(grouped.values())

def run():
    articles = load(DATA / 'raw/articles.json', [])
    existing = {q['quote_id']: q for q in [*load(DATA / 'review/quote_candidates_private.json', []), *load(DATA / 'review/quotes.json', [])] if q.get('extracted_field') or q.get('verification_status') == 'verified'}
    cache = load(DATA / 'processed/quote_extraction_cache.json', {})
    for article in articles:
        fingerprint = digest(article['title'] + article.get('summary', ''))
        # Recreate private candidates in ephemeral CI workspaces from permitted API excerpts.
        # Public cache fingerprints must not make an absent private review queue look empty.
        for quote in extract(article):
            existing.setdefault(quote['quote_id'], quote)
        cache[article['id']] = fingerprint
    save(DATA / 'review/quotes.json', [q for q in existing.values() if q.get('verification_status') == 'verified'])
    save(DATA / 'review/quote_candidates_private.json', [q for q in existing.values() if q.get('verification_status') != 'verified'])
    save(DATA / 'processed/quote_review_counts.json', {'pending': sum(q.get('verification_status') == 'pending' for q in existing.values()), 'checked_at': now()})
    save(DATA / 'processed/quote_extraction_cache.json', cache)
    approved=sum(q.get('verification_status') == 'verified' for q in existing.values())
    pending=sum(q.get('verification_status') == 'pending' for q in existing.values())
    status('quotes','ok',f'검증 {approved}건 · 후보 {pending}건 비공개 검토 대기')

if __name__ == '__main__':
    run()
