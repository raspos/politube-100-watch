"""Extract short literal quotes as review candidates; never publish generated attribution."""
from __future__ import annotations
import re
import sys
from collections import Counter
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.common import DATA, channels, digest, load, now, save, safe_url, status

INVENTORY_STATES = (
    'published_verified',
    'duplicate_noncanonical_source',
    'review_excluded',
    'source_unavailable',
    'original_direct_report_not_found',
    'model_checked_awaiting_verification',
    'original_awaiting_model',
    'original_unreviewed',
)

def extract(article):
    candidates = []
    seen = set()
    # API titles can be truncated inside a quote. Never bridge title and summary.
    for field in ['title', 'summary']:
      for match in re.finditer(r'“([^”\n]{8,120})”|"([^"\n]{8,120})"', article.get(field) or ''):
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

def inventory_exclusion(article):
    if article.get('dup_of'):
        return 'duplicate_source'
    if not safe_url(article.get('source_url')):
        return 'unusable_source_url'
    return None


def review_state(candidate, article, published, cached, decisions):
    from pipeline.ai_quotes import VERSION, article_fingerprint
    from pipeline.news_volume_scope import SELECTION_ID

    literal = digest(candidate['quote_text'])
    if inventory_exclusion(article):
        return 'duplicate_noncanonical_source'
    if (article['id'], literal) in published:
        return 'published_verified'
    cache = cached if isinstance(cached, dict) else {}
    fingerprint = cache.get('article_fingerprint')
    same_revision = fingerprint == article_fingerprint(article)
    extraction_current = cache.get('extractor_version') == VERSION
    body_hash = cache.get('original_body_sha256')
    decision = decisions.get((article['id'], literal))
    if (decision and same_revision and decision.get('article_fingerprint', fingerprint) == fingerprint
            and decision['source_url'] == article.get('source_url')
            and isinstance(body_hash, str) and re.fullmatch(r'[a-f0-9]{64}', body_hash)
            and decision['original_body_sha256'] == body_hash):
        return 'review_excluded'
    body_candidates = cache.get('body_candidate_hashes')
    has_original_comparison = (
        same_revision and extraction_current
        and isinstance(body_hash, str) and re.fullmatch(r'[a-f0-9]{64}', body_hash)
        and isinstance(body_candidates, list)
        and all(isinstance(key, str) and re.fullmatch(r'[a-f0-9]{24}', key) for key in body_candidates)
    )
    if has_original_comparison:
        if literal not in body_candidates:
            return 'original_direct_report_not_found'
        model_checks = cache.get('reviewed_candidate_hashes')
        if cache.get('state') in ('complete', 'partial_complete') and isinstance(model_checks, list) and literal in model_checks:
            return 'model_checked_awaiting_verification'
        return 'original_awaiting_model'
    # Legacy explicit failures show an access attempt, never a completed comparison.
    if cache.get('state') == 'source_unavailable' and (same_revision or not fingerprint):
        return 'source_unavailable'
    volume_review = article.get('volume_original_review') or {}
    if volume_review.get('method') == SELECTION_ID and volume_review.get('state') == 'unavailable':
        return 'source_unavailable'
    return 'original_unreviewed'


def candidate_inventory(candidates, articles, archive, channel_hosts, ai_cache, reviews=()):
    """Classify every current API excerpt without exporting candidate text or case IDs."""
    index = {article['id']: article for article in articles}
    publishable_articles = {
        aid: article for aid, article in index.items()
        if not article.get('dup_of') and article.get('verification_status') == 'verified'
        and article.get('reviewed_by') and article.get('reviewed_at') and safe_url(article.get('source_url'))
    }
    approved = [quote for quote in archive if verified(quote, publishable_articles, channel_hosts)
                and quote.get('channel_id') in channel_hosts]
    # Related coverage does not prove that every linked article printed the exact
    # same string. Match only the source article attached to the reviewed excerpt.
    published = {(q['evidence_article_id'], digest(q['quote_text'])) for q in approved}
    exclusions_by_candidate = {
        (row.get('article_id'), row.get('candidate_hash')): row for row in reviews
        if row.get('decision') == 'archive_only' and all(row.get(field) for field in (
            'reviewed_by', 'reviewed_at', 'source_url', 'original_body_sha256'))
    }
    assignments = {}
    exclusions = Counter()
    for candidate in candidates:
        aid = candidate['evidence_article_id']
        article = index[aid]
        state = review_state(candidate, article, published, ai_cache.get(aid), exclusions_by_candidate)
        assignments[candidate['quote_id']] = state
        if state == 'duplicate_noncanonical_source':
            exclusions[inventory_exclusion(article)] += 1
    counts = Counter(assignments.values())
    total = len(assignments)
    return assignments, {
        'schema_version': 3,
        'scope': 'naver_title_summary_candidates',
        'total_candidates': total,
        'article_count': len({q['evidence_article_id'] for q in candidates}),
        'archive_published': len(consolidate(approved, publishable_articles)),
        'pending': total - counts['published_verified'] - counts['duplicate_noncanonical_source'] - counts['review_excluded'],
        'states': {state: counts[state] for state in INVENTORY_STATES},
        'exclusions': {reason: exclusions[reason] for reason in ('duplicate_source', 'unusable_source_url')},
        'note': '검색 제목·요약 후보의 검토 상태 · 원문 직접 인용 후보 미확인은 현 규칙의 대조 결과',
    }


def run():
    articles = load(DATA / 'raw/articles.json', [])
    archive = load(DATA / 'review/quotes.json', [])
    private_path = DATA / 'review/quote_candidates_private.json'
    private = {
        q['quote_id']: q for q in load(private_path, [])
        if q.get('extracted_field') and q.get('verification_status') != 'verified'
    }
    # Recreate the full current queue in ephemeral CI and keep prior private
    # records locally, even when the revised search snapshot omits their excerpt.
    candidates = [q for article in articles for q in extract(article)]
    channel_hosts = {channel['channel_id']: channel['host_names'] for channel in channels()}
    ai_cache = load(DATA / 'processed/ai_quote_cache.json', {})
    reviews = load(DATA / 'review/quote_promotion_reviews.json', [])
    assignments, inventory = candidate_inventory(candidates, articles, archive, channel_hosts, ai_cache, reviews)
    checked_at = now()
    for candidate in candidates:
        qid = candidate['quote_id']
        state = assignments[qid]
        if state == 'published_verified':
            private.pop(qid, None)
            continue
        existing = private.get(qid, {})
        private[qid] = {**candidate, **existing, 'inventory_state': state}
    save(private_path, list(private.values()))
    save(DATA / 'processed/quote_review_counts.json', {**inventory, 'checked_at': checked_at})
    cache = {a['id']: digest(a['title'] + (a.get('summary') or '')) for a in articles}
    save(DATA / 'processed/quote_extraction_cache.json', cache)
    status('quotes', 'ok', f"공개 검증 {inventory['archive_published']}건 · 검색 발언 후보 {inventory['total_candidates']}건 · 검토 대기 {inventory['pending']}건")

if __name__ == '__main__':
    run()
