import hashlib
import json
import time
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from pipeline.ai_quotes import (
    VERSION, IncompleteModelResult, agreement, automatic_publication_allowed, broadcast_date, call_model, candidate_articles, candidates,
    article_fingerprint, recover_model_results, reviewed_literals,
    ground_decision, publication_budget, quote_record, run, validate_decision,
)
from pipeline.common import digest, load, save
from pipeline.quotes import consolidate, verified
from pipeline.verify_news import literal_channel_ids, original_body


CHANNEL = {'channel_id': 'channel', 'channel_name': '정치 현장 방송',
           'aliases': ['현장 방송'], 'host_names': ['김진행'], 'included': True}
TEXT = '정책에 관해 공개 토론을 제안합니다'
CASE = {'case_id': 'example', 'quote_text': TEXT}
GUEST = {'related': True, 'direct': True, 'speaker_name': '이출연',
         'speaker_role': 'guest', 'channel_id': 'channel', 'speaker_evidence': '',
         'venue_evidence': '', 'context_summary': '공개 토론을 제안했다.', 'topic': '정책 토론',
         'speech_event': ''}
BODY = f'이출연은 유튜브 정치 현장 방송에 출연해 “{TEXT}”라고 말했다.'


def article(article_id, title, date='2026-12-06', **fields):
    return {'id': article_id, 'title': title, 'published': date+'T08:00:00+09:00',
            'verification_status': 'pending', 'channel_ids': [], 'source_name': '매체',
            'source_url': 'https://example.com/'+article_id, **fields}


class ExtractorTest(unittest.TestCase):
    def test_failed_independent_quality_gate_holds_publication(self):
        measured={'publication_precision':{'rate':.5},'publication_recall':{'rate':1/6},
                  'speaker_accuracy':{'rate':1/6},'published_original_exact':{'rate':1}}
        self.assertFalse(automatic_publication_allowed({'reviewable_articles':79,'results':{'consensus':measured}}))
        self.assertFalse(automatic_publication_allowed({'reviewable_articles':100,'results':{'consensus':measured}}))
        perfect={k:{'rate':1} for k in measured}
        self.assertTrue(automatic_publication_allowed({'reviewable_articles':100,'results':{'consensus':perfect}}))

    def test_explicit_program_date_requires_two_original_evidence_windows(self):
        first = '2026년 12월 4일 유튜브 정치 현장 방송에 출연'
        second = '2026-12-04 정치 현장 방송 인터뷰'
        decisions = [{**GUEST, 'speech_event': event, 'venue_evidence': event} for event in (first, second)]
        row = article('news', '유튜브 정치 현장 방송')
        self.assertEqual(broadcast_date(*decisions, row, CHANNEL), '2026-12-04')
        self.assertIsNone(broadcast_date(*decisions, {**row,'published':'2026-12-03T00:00:00+09:00'}, CHANNEL))
        self.assertIsNone(broadcast_date(decisions[0], {**decisions[1],'venue_evidence':''}, row, CHANNEL))
        changed = second.replace('12-04','12-03')
        self.assertIsNone(broadcast_date(decisions[0], {**GUEST,'speech_event':changed,'venue_evidence':changed}, row, CHANNEL))

    def test_high_signal_recent_articles_precede_name_only_matches(self):
        exact = article('exact', '이출연, 유튜브 정치 현장 방송 출연', '2026-12-05')
        press = article('host', f'김진행, “{TEXT}”')
        ambiguous = article('unrelated', '김진행 인사 발령')
        old = article('old', '유튜브 정치 현장 방송 인터뷰', '2026-11-29')
        failed = article('failed', '유튜브 정치 현장 방송 인터뷰')
        retry = article('retry', '유튜브 정치 현장 방송 인터뷰', '2026-12-04')
        cache = {failed['id']: {'day':'2026-12-05'}, retry['id']: {'day':'2026-12-04'}}
        plan = candidate_articles([press, ambiguous, old, failed, exact, retry], [CHANNEL], cache, '2026-12-06')
        self.assertEqual([a['id'] for a in plan], ['exact', 'retry', 'host'])

    def test_headline_does_not_consume_model_candidate_slots(self):
        source = f'“발언의 요약 헤드라인”\n{BODY}'
        row = article('news', '유튜브 정치 현장 방송')
        self.assertEqual([case['quote_text'] for case in candidates(row, source, [CHANNEL])], [TEXT])

    def test_failed_source_does_not_consume_model_pair_budget(self):
        first = article('b', '유튜브 정치 현장 방송')
        second = article('a', '유튜브 정치 현장 방송')
        source = {'body': BODY, 'sha256': hashlib.sha256(BODY.encode()).hexdigest()}

        def answer(_, cases, **options):
            return [{**GUEST, 'case_id': case['case_id']} for case in cases]

        with TemporaryDirectory() as home, patch.dict('os.environ', {
            'OPENAI_API_KEY': 'test', 'GEMINI_API_KEY': 'test', 'POLITUBE_AI_LIVE_ENABLED': 'true',
        }), patch('pipeline.ai_quotes.DATA', Path(home)), patch('pipeline.ai_quotes.channels', return_value=[CHANNEL]), \
                patch('pipeline.ai_quotes.now', return_value='2026-12-06T10:00:00+09:00'), \
                patch('pipeline.ai_quotes.fetch_body', side_effect=[None, source]), \
                patch('pipeline.ai_quotes.call_model', side_effect=answer) as models, \
                patch('pipeline.ai_quotes.status') as status:
            root = Path(home)
            save(root/'raw/articles.json', [first, second])
            save(root/'review/ai_quote_evaluation.json', {'extractor_version': VERSION, 'automatic_publication_enabled': True})
            run(limit=1, source_limit=2)
            self.assertEqual(models.call_count, 2)
            [created] = load(root/'review/quotes.json')
            self.assertEqual(created['evidence_article_id'], second['id'])
            self.assertEqual(load(root/'processed/ai_quote_cache.json')[first['id']]['state'], 'source_unavailable')
            self.assertEqual(status.call_args.args[1], 'partial')

    def test_daily_and_monthly_budgets_stop_requests(self):
        with TemporaryDirectory() as home, patch.dict('os.environ', {'OPENAI_API_KEY': 'test'}), \
                patch('pipeline.ai_quotes.now', return_value='2026-12-06T10:00:00+09:00'), \
                patch('pipeline.ai_quotes.requests.post') as post:
            path = Path(home) / 'ledger.json'
            for date, cost, expected in [('2026-12-06', 1, 'daily'), ('2026-12-05', 10, 'monthly')]:
                save(path, [{'at': date + 'T00:00:00+09:00', 'actual_usd': cost}])
                with self.assertRaisesRegex(ValueError, expected):
                    call_model('openai', [CASE], path)
            post.assert_not_called()

    def test_only_signed_exclusions_of_this_source_revision_match(self):
        row = article('source', '유튜브 정치 현장 방송')
        fingerprint, sha, literal = article_fingerprint(row), hashlib.sha256(BODY.encode()).hexdigest(), digest(TEXT)
        exclusion = {'decision':'archive_only', 'source_url':row['source_url'], 'article_id':row['id'],
                     'original_body_sha256':sha, 'candidate_hash':literal, 'reviewed_by':'editor', 'reviewed_at':'2026-12-06'}
        self.assertEqual(reviewed_literals([exclusion], row, sha, fingerprint), {literal})
        for stale in ({'article_id':'other'}, {'article_fingerprint':'old'}, {'source_url':'https://example.com/other'},
                      {'original_body_sha256':'0'*64}, {'reviewed_by':''}, {'reviewed_at':''}, {'decision':'hold'}):
            with self.subTest(stale=stale):
                self.assertEqual(reviewed_literals([{**exclusion, **stale}], row, sha, fingerprint), set())

    def test_excluded_literals_skip_both_models_and_return_after_revision(self):
        row = article('edition', '이출연 유튜브 정치 현장 방송 출연')
        extra = '청년 정책을 공개적으로 설명하겠습니다'
        body = BODY + f' 이출연은 “{extra}”라고 말했다.'
        sha = hashlib.sha256(body.encode()).hexdigest()
        sent = []

        def answer(provider, cases, **options):
            sent.append((provider, [c['quote_text'] for c in cases]))
            return [{**GUEST, 'case_id': c['case_id']} for c in cases]

        with TemporaryDirectory() as tmp, patch.dict('os.environ', {
            'OPENAI_API_KEY':'test', 'GEMINI_API_KEY':'test', 'POLITUBE_AI_LIVE_ENABLED':'true',
        }), patch('pipeline.ai_quotes.DATA', Path(tmp)), patch('pipeline.ai_quotes.channels', return_value=[CHANNEL]), \
                patch('pipeline.ai_quotes.now', return_value='2026-12-06T12:00:00+09:00') as clock, \
                patch('pipeline.ai_quotes.fetch_body', return_value={'body':body, 'sha256':sha}), \
                patch('pipeline.ai_quotes.call_model', side_effect=answer), patch('pipeline.ai_quotes.status'):
            root = Path(tmp)
            article_path, cache_path = root / 'raw/articles.json', root / 'processed/ai_quote_cache.json'
            save(article_path, [row])
            save(root / 'config.json', {'quote_publication_mode':'operator_review'})
            save(root / 'review/ai_quote_evaluation.json', {'extractor_version':VERSION, 'automatic_publication_enabled':True})
            save(root / 'review/quote_promotion_reviews.json', [{
                'article_id':row['id'], 'candidate_hash':digest(TEXT), 'source_url':row['source_url'],
                'article_fingerprint':article_fingerprint(row), 'original_body_sha256':sha, 'decision':'archive_only',
                'reviewed_by':'editor', 'reviewed_at':'2026-12-06',
            }])
            run(limit=1, source_limit=1, archive_limit=0)
            current = load(cache_path)[row['id']]
            self.assertEqual(current['state'], 'complete')
            self.assertEqual(set(current['body_candidate_hashes']), {digest(TEXT),digest(extra)})
            self.assertEqual(current['reviewed_candidate_hashes'], [digest(extra)])
            self.assertEqual(current['pending_promotion_hashes'], [digest(extra)])
            self.assertEqual(sent, [('gemini',[extra]), ('openai',[extra])])
            save(article_path, [{**row, 'summary':'수정한 검색 요약'}])
            clock.return_value='2026-12-08T12:00:00+09:00'
            run(limit=1, source_limit=1, archive_limit=0)
            self.assertEqual(sent[2:], [('gemini',[TEXT]), ('openai',[TEXT])])
            self.assertEqual(set(load(cache_path)[row['id']]['pending_promotion_hashes']), {digest(TEXT),digest(extra)})

    def test_malformed_http_success_is_billed_and_only_the_missing_case_retries(self):
        def response(rows):
            return Mock(status_code=200, json=Mock(return_value={
                'usage': {'input_tokens': 500, 'output_tokens': 100},
                'output': [{'content': [{'type': 'output_text', 'text': json.dumps({'results': rows})}]}],
            }))

        second = {**CASE, 'case_id': 'second'}
        first_decision = {**GUEST, 'case_id': CASE['case_id']}
        malformed = {**GUEST, 'case_id': second['case_id'], 'related': 'true'}
        second_decision = {**GUEST, 'case_id': second['case_id']}
        with TemporaryDirectory() as home, patch.dict('os.environ', {'OPENAI_API_KEY': 'test'}), \
                patch('pipeline.ai_quotes.DATA', Path(home)), patch('pipeline.ai_quotes.requests.post',
                    side_effect=[response([first_decision, malformed]), response([second_decision])]) as post:
            found = recover_model_results('openai', [CASE, second], time.monotonic() + 30)
            self.assertEqual(found, {d['case_id']: d for d in (first_decision, second_decision)})
            sent = [json.loads(call.kwargs['json']['input']) for call in post.call_args_list]
            self.assertEqual(sent, [[CASE, second], [second]])
            ledger = load(Path(home) / 'processed/ai_usage.json')
            self.assertEqual([entry['state'] for entry in ledger], ['invalid_result', 'completed'])
            self.assertEqual([entry['http_status'] for entry in ledger], [200, 200])
            self.assertTrue(all(entry['actual_usd'] > 0 for entry in ledger))
            self.assertNotIn(TEXT, json.dumps(ledger, ensure_ascii=False))

    def test_budget_or_http_error_does_not_retry_and_bad_results_are_bounded(self):
        with patch('pipeline.ai_quotes.call_model', side_effect=ValueError('openai HTTP 429')) as model:
            self.assertEqual(recover_model_results('openai', [CASE], time.monotonic() + 30), {})
            self.assertEqual(model.call_count, 1)
        with patch('pipeline.ai_quotes.call_model', side_effect=IncompleteModelResult()) as model:
            self.assertEqual(recover_model_results('openai', [CASE], time.monotonic() + 30), {})
            self.assertEqual(model.call_count, 2)

    def test_partial_pairs_preserve_pending_proofs_and_skip_completed_occurrences(self):
        row = article('weekly', '이출연 유튜브 정치 현장 방송 출연')
        extra = '청년 정책에 관한 공개 설명도 이번에 마련합니다'
        body = BODY + f' 이출연은 “{extra}”라고 밝혔다.'
        source = {'body': body, 'sha256': hashlib.sha256(body.encode()).hexdigest()}
        attempted = []

        def answer(provider, cases, **options):
            requested = [case['quote_text'] for case in cases]
            attempted.append((provider, requested))
            rows = [{**GUEST, 'case_id': case['case_id']} for case in cases]
            if len(attempted) == 2:
                raise IncompleteModelResult(rows[:1])
            if len(attempted) == 3:
                raise ValueError('openai HTTP 503')
            return rows

        with TemporaryDirectory() as home, patch.dict('os.environ', {
            'OPENAI_API_KEY': 'test', 'GEMINI_API_KEY': 'test', 'POLITUBE_AI_LIVE_ENABLED': 'true',
        }), patch('pipeline.ai_quotes.DATA', Path(home)), patch('pipeline.ai_quotes.channels', return_value=[CHANNEL]), \
                patch('pipeline.ai_quotes.now', return_value='2026-12-06T10:00:00+09:00') as now, \
                patch('pipeline.ai_quotes.fetch_body', return_value=source), \
                patch('pipeline.ai_quotes.call_model', side_effect=answer), patch('pipeline.ai_quotes.status'):
            root = Path(home)
            cache_path = root / 'processed/ai_quote_cache.json'
            save(root / 'raw/articles.json', [row])
            save(root / 'review/ai_quote_evaluation.json', {'extractor_version': VERSION, 'automatic_publication_enabled': True})
            save(root / 'review/phase4_holdout_results.json', {'reviewable_articles': 80})
            run(limit=1, source_limit=1, archive_limit=0)
            partial = load(cache_path)[row['id']]
            self.assertEqual(partial['state'], 'partial_complete')
            self.assertEqual(len(partial['pending_promotion_hashes']), 1)
            self.assertEqual(len(partial['reviewed_case_ids']), 1)
            self.assertEqual(load(root / 'review/quotes.json'), [])
            # An editor resolved the earlier hold. Reviewing a later quote must
            # preserve the earlier comparison without recreating its pending item.
            first_hash = partial['pending_promotion_hashes'][0]
            partial['pending_promotion_hashes'] = []
            save(cache_path, {row['id']: partial})
            now.return_value = '2026-12-08T10:00:00+09:00'
            run(limit=1, source_limit=1, archive_limit=0)
            finished = load(cache_path)[row['id']]
            self.assertEqual(finished['state'], 'complete')
            self.assertEqual(len(finished['reviewed_case_ids']), 2)
            self.assertIn(first_hash, finished['reviewed_candidate_hashes'])
            self.assertNotIn(first_hash, finished['pending_promotion_hashes'])
            self.assertEqual(attempted, [
                ('gemini', [TEXT, extra]), ('openai', [TEXT, extra]), ('openai', [extra]),
                ('gemini', [extra]), ('openai', [extra]),
            ])

    def test_source_offsets_supply_literal_evidence(self):
        decision = ground_decision(CASE, GUEST, BODY, [CHANNEL])
        self.assertTrue(validate_decision(CASE, decision, BODY, [CHANNEL]))
        self.assertIn(decision['speaker_evidence'], BODY)
        self.assertFalse(validate_decision({**CASE, 'quote_text': TEXT + '.'},
                                           decision, BODY, [CHANNEL]))

    def test_heading_and_other_broadcast_do_not_publish(self):
        title_only = f'“{TEXT}”\n이출연은 유튜브 정치 현장 방송에 출연했다.'
        other_program = BODY.replace('정치 현장 방송', '다른 방송')
        for source in (title_only, other_program):
            with self.subTest(source=source):
                result = ground_decision(CASE, GUEST, source, [CHANNEL])
                self.assertFalse(validate_decision(CASE, result, source, [CHANNEL]))

    def test_person_disagreement_is_rejected(self):
        self.assertFalse(agreement(GUEST, {**GUEST, 'speaker_name': '김진행'}))

    def test_public_quote_retains_hashes_and_evidence_gate(self):
        article = {'id': 'a', 'source_name': '매체', 'source_url': 'https://example.com/a',
                   'published': '2026-12-06T00:00:00+09:00', 'channel_ids': ['channel'],
                   'verification_status': 'verified'}
        d = ground_decision(CASE, GUEST, BODY, [CHANNEL])
        quote = quote_record(CASE, d, article, hashlib.sha256(BODY.encode()).hexdigest())
        self.assertNotIn('evidence_excerpt', quote)
        self.assertNotIn('venue_evidence', quote)
        self.assertTrue(verified(quote, {'a': article}, {'channel': ['김진행']}))
        self.assertFalse(verified({**quote, 'venue_evidence_sha256': None},
                                  {'a': article}, {'channel': ['김진행']}))

    def test_source_excerpt_budget_spans_quotes(self):
        prior = [{'evidence_article_id': 'a', 'quote_text': ' '.join(['말'] * 23)}]
        self.assertTrue(publication_budget('두 단어', 'a', prior))
        self.assertFalse(publication_budget('세 개 단어', 'a', prior))
        self.assertTrue(publication_budget('세 개 단어', 'b', prior))

    def test_shared_event_combines_independent_outlets(self):
        first = {'quote_id': 'q1', 'speaker_name': '이출연', 'channel_id': 'channel',
                 'quote_text': TEXT, 'speech_event_id': 'event', 'related_articles': ['a']}
        other = {**first, 'quote_id': 'q2', 'related_articles': ['b']}
        articles = {name: {'id': name, 'press_id': name, 'source_name': name,
                           'source_url': 'https://example.com/' + name,
                           'published': '2026-12-06T00:00:00+09:00'} for name in ('a', 'b')}
        [merged] = consolidate([first, other], articles)
        self.assertEqual(merged['outlet_count'], 2)
        self.assertEqual(set(merged['related_articles']), {'a', 'b'})

    def test_generic_backbrief_and_suggested_stories(self):
        backbrief = {**CHANNEL, 'channel_name': '백브리핑', 'aliases': []}
        self.assertFalse(literal_channel_ids('위원회 회의 뒤 백브리핑에서 말했다.', [backbrief]))
        self.assertEqual(literal_channel_ids('유튜브 채널 백브리핑에서 말했다.', [backbrief]), ['channel'])
        html = '<article><div class="article-body">' + '정책 관련 기사 본문. ' * 20 + '</div>'
        html += '<div class="related-stories">유튜브 채널 백브리핑</div></article>'
        body, _ = original_body(html)
        self.assertNotIn('백브리핑', body)

    def test_verified_publisher_body_containers(self):
        content = '정치 현장 방송 관련 기사 본문입니다. ' * 8
        for attr in ('class="article-end-body end-body"', 'id="CmAdContent" class="paragraph"', 'id="jose_news_view" class="viewpage_txt"'):
            body, method = original_body(f'<div {attr}>{content}</div><footer>다른 기사</footer>')
            self.assertEqual(method, 'explicit_article_body_v2')
            self.assertEqual(body, content.strip())
