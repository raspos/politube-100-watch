"""Extract short literal quotes as review candidates; never publish generated attribution."""
from __future__ import annotations
import re
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.common import DATA, digest, load, now, save, safe_url

def extract(article):
    text = article.get('title', '') + ' ' + article.get('summary', '')
    candidates = []
    for match in re.finditer(r'[“\"]([^”\"\n]{8,120})[”\"]', text):
        quote = match.group(1)
        candidates.append({'quote_id': digest(article['id'] + '|' + quote), 'speaker_name': None, 'channel_id': None,
                           'quote_text': quote, 'context_summary': None, 'topic': None, 'spoken_at': None,
                           'published_at': article['published'], 'source_name': article['source_name'],
                           'source_url': article['source_url'], 'related_articles': [article['id']],
                           'extraction_confidence': None, 'verification_status': 'pending', 'source_type': 'news',
                           'evidence_article_id': article['id'], 'extracted_at': now()})
    return candidates

def verified(quote, articles):
    article = articles.get(quote.get('evidence_article_id'))
    if not article or quote.get('verification_status') != 'verified' or not quote.get('reviewed_by') or not quote.get('reviewed_at'):
        return False
    literal = quote.get('quote_text', '')
    # Review supplies a licensed short excerpt with attribution, retained privately.
    evidence = quote.get('evidence_excerpt', '')
    return bool(quote.get('speaker_name') and 8 <= len(literal) <= 120 and literal in evidence and quote['speaker_name'] in evidence
                and quote.get('channel_id') in article.get('channel_ids', []) and article.get('verification_status') == 'verified'
                and safe_url(quote.get('source_url')) and quote['source_url'] == article['source_url']
                and quote.get('speaker_name') and quote.get('topic') and quote.get('attribution_verified') is True
                and (quote.get('spoken_at') is None or quote.get('spoken_date_verified') is True))

def consolidate(quotes):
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
    return list(grouped.values())

def run():
    articles = load(DATA / 'raw/articles.json', [])
    existing = {q['quote_id']: q for q in load(DATA / 'review/quotes.json', [])}
    cache = load(DATA / 'processed/quote_extraction_cache.json', {})
    for article in articles:
        fingerprint = digest(article['title'] + article.get('summary', ''))
        if cache.get(article['id']) == fingerprint:
            continue
        for quote in extract(article):
            existing.setdefault(quote['quote_id'], quote)
        cache[article['id']] = fingerprint
    save(DATA / 'review/quotes.json', list(existing.values()))
    save(DATA / 'processed/quote_extraction_cache.json', cache)

if __name__ == '__main__':
    run()
