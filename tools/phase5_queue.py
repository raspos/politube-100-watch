"""Rank source-backed review leads without publishing or calling any model."""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
from collections import Counter, defaultdict
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.ai_quotes import VERSION, article_fingerprint, report_quotes
from pipeline.common import DATA, ROOT, channels, day, digest, load, now, safe_url, save
from pipeline.quote_evidence import CONTEXT_CHANGE
from pipeline.quotes import extract, verified
from pipeline.verify_news import literal_channel_ids

IDENTIFIER = re.compile(r'[a-f0-9]{24}')
BODY_HASH = re.compile(r'[a-f0-9]{64}')
APPEARANCE = re.compile(r'출연(?:해|하여|하며|한|했다|했으며)|인터뷰(?:에서|해|하며)|방송에서')
NAMED_GUEST = re.compile(
    r'(?<![가-힣A-Za-z0-9])([가-힣]{2,4})\s+(?:전\s+|현\s+)?'
    r'(?:의원|대표|위원장|장관|총리|대통령|대변인|기자|교수|평론가|변호사|작가|소장|박사)'
    r'(?:은|는|이|가)\s+'
)
EXPLICIT_DATE = re.compile(r'(?<!\d)(20\d\d)\s*[-.년]\s*(\d{1,2})\s*[-.월]\s*(\d{1,2})(?!\d)')
EVENT_TERMS = {
    'martial-law': ('계엄',), 'impeachment-vote': ('탄핵',), 'impeachment-ruling': ('탄핵',),
    'presidential-election': ('대선', '대통령선거', '대통령 선거'),
    'local-election': ('지방선거', '지방 선거', '지선'),
}


def private_path(path, root=ROOT):
    cache = root.resolve() / '.cache'
    target = path.resolve()
    if cache.resolve() != cache or cache not in target.parents:
        raise ValueError('Review sources and plans must stay under the repository .cache directory.')
    return target


def read_snapshot(originals, article):
    source_file = originals / (article['id'] + '.json')
    if originals not in source_file.resolve().parents or source_file.is_symlink():
        return None
    try:
        packet = load(source_file, {})
    except (OSError, ValueError):
        return None
    if not isinstance(packet, dict):
        return None
    body = packet.get('body')
    proof = packet.get('sha256')
    if (not isinstance(body, str) or not body
            or packet.get('source_url', article['source_url']) != article['source_url']
            or not isinstance(proof, str) or hashlib.sha256(body.encode()).hexdigest() != proof):
        return None
    return packet


def original_signals(body, matches, master, reported):
    """Evidence for choosing what to read first, never a verification decision."""
    named_channels = set()
    named_appearance = False
    broadcast = None
    for match in matches:
        # Do not carry over a venue from a preceding paragraph or sentence.
        prefix = body[max(0, match.start() - 320):match.start()]
        clause = re.split(r'[\r\n]|(?<!\d)[.!?。]\s+', prefix)[-1]
        if CONTEXT_CHANGE.search(clause):
            continue
        venue = APPEARANCE.search(clause)
        if not venue:
            continue
        named = literal_channel_ids(clause[:venue.end()], master)
        if len(named) != 1:
            continue
        cid = named[0]
        named_channels.add(cid)
        channel = next(row for row in master if row['channel_id'] == cid)
        speakers = set(NAMED_GUEST.findall(clause[:venue.start()]))
        for name in channel['host_names']:
            if name and re.search(r'(?<![가-힣A-Za-z0-9])' + re.escape(name) + r'(?:은|는|이|가|\s)', clause[:venue.start()]):
                speakers.add(name)
        if len(speakers) != 1:
            continue
        named_appearance = True
        dates = list(EXPLICIT_DATE.finditer(clause[:venue.start()]))
        if len(dates) != 1 or len(matches) != 1:
            continue
        try:
            event_date = dt.date(*map(int, dates[0].groups())).isoformat()
        except ValueError:
            continue
        if event_date <= reported:
            broadcast = (cid, next(iter(speakers)), event_date)
    return {'channel_ids': sorted(named_channels), 'appearance': named_appearance, 'broadcast': broadcast}


def event_ids(article, reported, events):
    excerpt = article['title'] + ' ' + (article.get('summary') or '')
    published = dt.date.fromisoformat(reported)
    return [
        row['id'] for row in events if row.get('verified')
        and safe_url(row.get('source_url'))
        and abs((published - dt.date.fromisoformat(row['date'])).days) <= 7
        and any(term in excerpt for term in EVENT_TERMS.get(row['id'], ()))
    ]


def make_plan(articles, archive, audit, cache, master, events, originals, today, *, reaudit=()):
    master = [row for row in master if row['included']]
    hosts = {row['channel_id']: row['host_names'] for row in master}
    canonical = {row['id']: row for row in articles if IDENTIFIER.fullmatch(row['id'])
                 and not row.get('dup_of') and safe_url(row.get('source_url'))}
    publications = {
        aid: row for aid, row in canonical.items()
        if row.get('verification_status') == 'verified' and row.get('reviewed_by') and row.get('reviewed_at')
    }
    approved = {(quote['evidence_article_id'], digest(quote['quote_text'])) for quote in archive
                if quote.get('channel_id') in hosts and verified(quote, publications, hosts)}
    audited = defaultdict(dict)
    for row in audit:
        if (isinstance(row.get('candidate_hash'), str) and IDENTIFIER.fullmatch(row['candidate_hash'])
                and row.get('decision') == 'archive_only'
                and row.get('reviewed_by') and row.get('reviewed_at') and row.get('reason')):
            audited[row['article_id']][row['candidate_hash']] = row
    revised = defaultdict(dict)
    for row in reaudit:
        literal_sha = row.get('literal_sha256')
        if (isinstance(literal_sha, str) and BODY_HASH.fullmatch(literal_sha)
                and row.get('status') in ('wrong_venue_or_requote', 'unresolved')):
            revised[row['article_id']][literal_sha[:24]] = row

    omissions = Counter()
    states = Counter()
    corroboration = defaultdict(dict)
    backlog = []
    checked_originals = 0
    represented = 0
    latest = dt.date.fromisoformat(today)
    for article in articles:
        aid = article['id']
        snippets = {digest(candidate['quote_text']) for candidate in extract(article)}
        if aid not in canonical:
            omissions['duplicate_or_noncanonical'] += len(snippets)
            continue
        reported = day(article['published'])
        if reported > today:
            omissions['future_publication'] += len(snippets)
            continue
        previous = cache.get(aid)
        prior = previous if isinstance(previous, dict) else {}
        fingerprint = article_fingerprint(article)
        same_revision = prior.get('article_fingerprint') == fingerprint
        pending = {value for value in prior.get('pending_promotion_hashes', ())
                   if isinstance(value, str) and IDENTIFIER.fullmatch(value)} if same_revision else set()
        published = {literal for article_id, literal in approved if article_id == aid}
        reviewed_verdicts = {literal: row for literal, row in revised[aid].items()
                             if row.get('source_url') == article['source_url']}
        candidates = snippets | pending | published | audited[aid].keys() | reviewed_verdicts.keys()
        packet = read_snapshot(originals, article)
        if not candidates and not packet:
            continue
        if packet:
            checked_originals += 1
        proof = packet['sha256'] if packet else prior.get('original_body_sha256') if same_revision else None
        original = packet['body'] if packet else ''
        offsets = defaultdict(list)
        for match in report_quotes(original):
            offsets[digest(match.group(1) or match.group(2))].append(match)
        original_evidence = {}
        for literal, matched in offsets.items():
            evidence = original_signals(original, matched, master, reported)
            broadcast = evidence.pop('broadcast')
            event = digest('|'.join((*broadcast, literal))) if broadcast else None
            if event and literal not in reviewed_verdicts:
                corroboration[event][article['press_id']] = aid
            original_evidence[literal] = (evidence, event)
        finished = (same_revision and prior.get('extractor_version') == VERSION
                    and prior.get('state') in ('complete', 'no_candidates')
                    and isinstance(proof, str) and BODY_HASH.fullmatch(proof)
                    and prior.get('original_body_sha256') == proof)
        event_matches = event_ids(article, reported, events)
        recent = 0 <= (latest - dt.date.fromisoformat(reported)).days <= 7
        for literal in sorted(candidates):
            represented += 1
            prior_exclusion = audited[aid].get(literal, {})
            revision_review = reviewed_verdicts.get(literal, {})
            superseded = revision_review.get('status')
            superseded_sha = revision_review.get('source_sha256')
            if (superseded == 'wrong_venue_or_requote' and isinstance(superseded_sha, str)
                    and BODY_HASH.fullmatch(superseded_sha)
                    and (not packet or packet['sha256'] == superseded_sha)):
                states['exclude'] += 1
                continue
            matched = offsets[literal]
            evidence, event = original_evidence.get(literal, ({'channel_ids': [], 'appearance': False}, None))
            if literal in published and not superseded:
                states['approve'] += 1
                continue
            if (not superseded and isinstance(proof, str) and BODY_HASH.fullmatch(proof)
                    and prior_exclusion.get('original_body_sha256') == proof
                    and prior_exclusion.get('source_url') == article['source_url']):
                states['exclude'] += 1
                continue
            if finished and literal not in pending and not superseded:
                omissions['completed_revision'] += 1
                continue
            states['needs_check'] += 1
            backlog.append({
                'key': aid + '/' + literal, 'article_id': aid, 'candidate_hash': literal,
                'article_fingerprint': fingerprint, 'source_url': article['source_url'],
                'outlet': article['source_name'], 'published_at': article['published'],
                'editorial_hold': literal in pending, 'original_available': bool(packet),
                'exact_direct_report': bool(matched), 'original_body_sha256': proof if packet else None,
                'channel_ids': evidence['channel_ids'], 'explicit_named_appearance': evidence['appearance'],
                'verified_events_near_publication': event_matches, 'recent': recent,
                'phase5_reaudit_status': superseded,
                'corroboration_key': event,
            })
    for row in backlog:
        sources = corroboration.get(row.pop('corroboration_key'), {})
        row['corroboration_count'] = len(sources)
        row['corroborating_article_ids'] = sorted(sources.values()) if len(sources) >= 2 else []
        row['signals'] = [
            label for signal, label in (
                (len(sources) >= 2, 'same_dated_broadcast_multiple_outlets'),
                (bool(row['channel_ids']), 'named_channel_direct_report'),
                (row['explicit_named_appearance'], 'explicit_named_appearance'),
                (row['exact_direct_report'], 'literal_direct_report_in_original'),
                (row['recent'], 'recent_publication'),
                (bool(row['verified_events_near_publication']), 'near_verified_event'),
                (row['editorial_hold'], 'active_editorial_hold'),
            ) if signal
        ]
    backlog.sort(key=lambda row: (
        row['corroboration_count'] >= 2,
        bool(row['channel_ids']),
        row['explicit_named_appearance'],
        row['exact_direct_report'],
        row['recent'],
        bool(row['verified_events_near_publication']),
        row['editorial_hold'],
        row['published_at'],
        row['key'],
    ), reverse=True)
    for priority, row in enumerate(backlog, 1):
        row['priority'] = priority
    return {
        'schema_version': 1, 'scope': 'private_review_order_only', 'as_of': today,
        'canonical_candidates': represented, 'checked_originals': checked_originals,
        'states': {key: states[key] for key in ('approve', 'exclude', 'needs_check')},
        'omissions': dict(omissions),
        'source_backed_candidates': sum(row['exact_direct_report'] for row in backlog),
        'multisource_candidates': sum(row['corroboration_count'] >= 2 for row in backlog),
        'queue': backlog,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--originals', type=Path, default=ROOT / '.cache/phase5-study/originals')
    parser.add_argument('--output', type=Path, default=ROOT / '.cache/phase5-queue/plan.json')
    args = parser.parse_args()
    originals, output = private_path(args.originals), private_path(args.output)
    if not originals.is_dir() or output.suffix != '.json' or originals in output.parents:
        parser.error('Use a checked originals directory and a separate private JSON plan.')
    report = make_plan(
        load(DATA / 'raw/articles.json', []), load(DATA / 'review/quotes.json', []),
        load(DATA / 'review/quote_promotion_reviews.json', []),
        load(DATA / 'processed/ai_quote_cache.json', {}), channels(),
        load(DATA / 'events.json', []), originals, day(now()),
        reaudit=load(DATA / 'review/phase5_published_quote_audit.json', {}).get('quotes', []),
    )
    save(output, report)
    print({key: val for key, val in report.items() if key != 'queue'})


if __name__ == '__main__':
    main()
