import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from pipeline.ai_quotes import agreement, call_model, ground_decision, publication_budget, quote_record, validate_decision
from pipeline.common import save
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


class ExtractorTest(unittest.TestCase):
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
