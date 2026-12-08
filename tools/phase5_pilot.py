"""Private pilot for comparing evidence on named, source-backed quote leads."""

from __future__ import annotations

import argparse
import json
from collections import Counter, deque
from pathlib import Path
import sys

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.ai_quotes import IncompleteModelResult, PROFILES, VERSION, article_fingerprint, call_model, report_quotes
from pipeline.common import DATA, ROOT, channels, day, digest, load, now, save
from pipeline.quote_evidence import PROMPT, SCHEMA, assess
from pipeline.verify_news import literal_channel_ids
from tools.phase5_compare import UPPER
from tools.phase5_queue import original_signals, private_path, read_snapshot

PILOT_VERSION = 'phase5-queue-pilot-v1'
PILOT_CAP = .25
MAX_CASES = 12
IDENTITY_FIELDS = ('speaker_name', 'speaker_role', 'channel_id')
STAGES = {
    'screen': ('gemini', PROFILES['gemini'], PROMPT),
    'confirm': ('openai', UPPER, PROMPT),
}
PURPOSES = {stage: 'phase5_pilot_' + stage for stage in STAGES}


def previously_reviewed(data):
    articles, literals = set(), set()
    for name, field in (
        ('ai_quote_gold_manifest.json', None),
        ('phase4_holdout_manifest.json', 'articles'),
        ('phase5_holdout.json', 'rows'),
        ('quote_promotion_reviews.json', None),
        ('phase5_published_quote_audit.json', 'quotes'),
    ):
        value = load(data / 'review' / name, [] if not field else {})
        for row in value if not field else value.get(field, []):
            if row.get('article_id'):
                articles.add(row['article_id'])
            literal = row.get('literal_digest') or row.get('literal_sha256') or row.get('candidate_hash')
            if isinstance(literal, str) and len(literal) >= 24:
                literals.add(literal[:24])
    for row in load(data / 'review/quotes.json', []):
        articles.update(row.get('related_articles', []))
        if row.get('evidence_article_id'):
            articles.add(row['evidence_article_id'])
        if row.get('quote_text'):
            literals.add(digest(row['quote_text']))
    return articles, literals


def eligible_case(row, article, master, originals, model_cache):
    if (article.get('dup_of') or row.get('source_url') != article['source_url']
            or row.get('article_fingerprint') != article_fingerprint(article)
            or not row.get('exact_direct_report') or not row.get('original_available')):
        return None
    snapshot = read_snapshot(originals, article)
    if not snapshot or snapshot['sha256'] != row.get('original_body_sha256'):
        return None
    literal_hash = row['candidate_hash']
    cached = model_cache.get(article['id'])
    if cached == VERSION:
        return None
    if (isinstance(cached, dict) and cached.get('article_fingerprint') == article_fingerprint(article)
            and cached.get('original_body_sha256') == snapshot['sha256']):
        if (cached.get('state') in ('complete', 'no_candidates')
                or literal_hash in cached.get('reviewed_candidate_hashes', ())
                or literal_hash in cached.get('pending_promotion_hashes', ())):
            return None
    body = snapshot['body']
    matches = [match for match in report_quotes(body) if digest(match.group(1) or match.group(2)) == literal_hash]
    if len(matches) != 1:
        return None
    match = matches[0]
    literal = match.group(1) or match.group(2)
    if len(literal.split()) > 25:
        return None
    context = body[max(0, match.start() - 410):min(len(body), match.end() + 160)]
    actual_names = set(literal_channel_ids(context, master))
    if not actual_names or len(actual_names) > 6:
        return None
    choices = [{key: channel[key] for key in ('channel_id', 'channel_name', 'aliases', 'host_names')}
               for channel in master if channel['channel_id'] in actual_names]
    published = day(article['published'])
    source_facts = original_signals(body, matches, master, published)
    episode = source_facts.get('broadcast')
    event_bucket = (episode[0], episode[2]) if episode else None
    # Coarsen unconfirmed dates for selection only. A nearby publication day
    # never becomes proof of when the speaker appeared on the program.
    diversity_key = event_bucket or (tuple(sorted(actual_names)), published)
    identity = digest('|'.join((article['id'], snapshot['sha256'], literal_hash, str(match.start()))))
    return {
        'case_id': identity, 'article_id': article['id'], 'original_body_sha256': snapshot['sha256'],
        'source_url': article['source_url'], 'press_id': article['press_id'],
        'published_at': article['published'], 'quote_text': literal, 'context': context, 'channels': choices,
        'priority': row['priority'], 'episode_proven_for_selection': episode is not None,
        'diversity_key': diversity_key,
    }


def shortlist(plan, articles, master, model_cache, excluded, originals, limit):
    sources = {article['id']: article for article in articles}
    excluded_articles, excluded_literals = excluded
    selected = []
    represented_articles, represented_outlets, represented_events, represented_literals = set(), set(), set(), set()
    for row in sorted(plan.get('queue', []), key=lambda item: item['priority']):
        aid = row['article_id']
        literal = row['candidate_hash']
        article = sources.get(aid)
        if (not article or aid in excluded_articles or literal in excluded_literals
                or aid in represented_articles or article['press_id'] in represented_outlets
                or literal in represented_literals or row.get('phase5_reaudit_status')):
            continue
        case = eligible_case(row, article, master, originals, model_cache)
        if not case or case['diversity_key'] in represented_events:
            continue
        represented_events.add(case.pop('diversity_key'))
        represented_articles.add(aid)
        represented_outlets.add(article['press_id'])
        represented_literals.add(literal)
        selected.append(case)
        if len(selected) == limit:
            break
    return selected


def cache_key(case, stage, payload):
    _, profile, instructions = STAGES[stage]
    material = [
        PILOT_VERSION, case['original_body_sha256'], case['case_id'], stage,
        profile['model'], instructions, SCHEMA, payload,
    ]
    return digest(json.dumps(material, ensure_ascii=False, sort_keys=True, separators=(',', ':')))


def committed_cost(records):
    return sum(row['actual_usd'] if row.get('actual_usd') is not None else row.get('reserved_usd', 0) for row in records)


def budget_remaining(ledger, stamp):
    current_day = committed_cost([row for row in ledger if row['at'][:10] == stamp[:10]])
    pilot = committed_cost([row for row in ledger if row.get('purpose') in PURPOSES.values()])
    return min(1, current_day + max(0, PILOT_CAP - pilot))


def run_stage(cases, stage, cache_path, ledger_path):
    by_key = {}
    pending = []
    cache = load(cache_path, {})
    responses = {}
    hits = 0
    for case in cases:
        cid = case['case_id']
        payload = {key: case[key] for key in ('case_id', 'quote_text', 'context', 'published_at', 'channels')}
        key = cache_key(case, stage, payload)
        by_key[cid] = key
        if cache.get(key, {}).get('case_id') == cid:
            responses[cid] = cache[key]
            hits += 1
        else:
            pending.append(payload)
    provider, profile, instructions = STAGES[stage]
    halted = False
    for start in range(0, len(pending), 4):
        batch = pending[start:start + 4]
        waiting = deque([batch])
        attempts = 0
        while waiting and attempts < 4:
            request = waiting.popleft()
            attempts += 1
            try:
                answer = call_model(
                    provider, request, ledger_path=ledger_path, profile=profile,
                    schema=SCHEMA, instructions=instructions, purpose=PURPOSES[stage],
                    budget=budget_remaining(load(ledger_path, []), now()),
                )
            except IncompleteModelResult as error:
                answer = error.accepted
                found = {row['case_id'] for row in answer}
                missing = [row for row in request if row['case_id'] not in found]
                # Retry only IDs not preserved by the structured parser.
                if len(request) > 1 and missing:
                    middle = max(1, len(missing) // 2)
                    waiting.append(missing[:middle])
                    if missing[middle:]:
                        waiting.append(missing[middle:])
            except (ValueError, requests.RequestException):
                halted = True
                break
            responses.update({row['case_id']: row for row in answer})
            cache.update({by_key[row['case_id']]: row for row in answer})
            if answer:
                save(cache_path, cache)
        if halted:
            break
    return responses, hits, halted


def route(case, answer):
    channels = {row['channel_id'] for row in case['channels']}
    return (
        answer.get('direct') is True and answer.get('relay') is False
        and answer.get('medium') == 'tracked_broadcast'
        and answer.get('speaker_role') in ('host', 'guest')
        and bool((answer.get('speaker_name') or '').strip())
        and answer.get('channel_id') in channels
    )


def pilot(cases, cache_path, ledger_path):
    screen, screen_hits, screen_halted = run_stage(cases, 'screen', cache_path, ledger_path)
    referral = [case for case in cases if route(case, screen.get(case['case_id'], {}))]
    confirm, confirm_hits, confirm_halted = run_stage(referral, 'confirm', cache_path, ledger_path)
    results = []
    for case in cases:
        cid = case['case_id']
        first = screen.get(cid)
        second = confirm.get(cid)
        evidence = assess(case, second) if second else None
        if not first:
            state = 'awaiting_screen'
        elif not route(case, first):
            state = 'screen_not_referred'
        elif not second:
            state = 'awaiting_confirmation'
        elif evidence['eligible'] and all(first.get(key) == second.get(key) for key in IDENTITY_FIELDS):
            state = 'editor_review_candidate'
        else:
            state = 'confirmation_not_established'
        results.append({
            'case_id': cid, 'article_id': case['article_id'], 'source_url': case['source_url'],
            'original_body_sha256': case['original_body_sha256'], 'status': state,
            'screen': first, 'confirmation': second, 'frozen_evidence_check': evidence,
        })
    ledger = [row for row in load(ledger_path, []) if row.get('purpose') in PURPOSES.values()]
    statuses = Counter(row['status'] for row in results)
    report = {
        'version': PILOT_VERSION, 'mode': 'private_review_pilot',
        'distinct_articles': len(cases), 'distinct_outlets': len({case['press_id'] for case in cases}),
        'screen_returned': len(screen), 'upper_model_referred': len(referral), 'upper_model_returned': len(confirm),
        'cache_hits': {'screen': screen_hits, 'confirm': confirm_hits},
        'stages_halted': {'screen': screen_halted, 'confirm': confirm_halted},
        'states': dict(statuses), 'released': 0, 'pilot_cap_usd': PILOT_CAP,
        'pilot_ledger_calls': len(ledger),
        'pilot_ledger_actual_usd': round(sum(row['actual_usd'] or 0 for row in ledger), 8),
        'pilot_ledger_unknown_cost_calls': sum(row.get('actual_usd') is None for row in ledger),
    }
    return results, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan', type=Path, default=ROOT / '.cache/phase5-queue/plan.json')
    parser.add_argument('--originals', type=Path, default=ROOT / '.cache/phase5-study/originals')
    parser.add_argument('--output-dir', type=Path, default=ROOT / '.cache/phase5-pilot')
    parser.add_argument('--limit', type=int, default=8)
    parser.add_argument('--execute', action='store_true', help='Use the existing capped model ledger.')
    args = parser.parse_args()
    if not 1 <= args.limit <= MAX_CASES:
        parser.error(f'Pilot limit must be between 1 and {MAX_CASES}.')
    originals, output = private_path(args.originals), private_path(args.output_dir)
    cases = shortlist(
        load(private_path(args.plan)), load(DATA / 'raw/articles.json', []), channels(),
        load(DATA / 'processed/ai_quote_cache.json', {}), previously_reviewed(DATA), originals, args.limit,
    )
    save(output / 'shortlist.json', cases)
    if args.execute and cases:
        results, summary = pilot(cases, output / 'model-cache.json', DATA / 'processed/ai_usage.json')
        save(output / 'results.json', results)
    else:
        summary = {'version': PILOT_VERSION, 'mode': 'dry_shortlist',
                   'distinct_articles': len(cases), 'distinct_outlets': len({case['press_id'] for case in cases}),
                   'released': 0}
    save(output / 'summary.json', summary)
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == '__main__':
    main()
