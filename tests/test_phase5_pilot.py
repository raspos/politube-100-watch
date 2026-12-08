"""Selection boundaries and repeat-safe private model screening."""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from pipeline.ai_quotes import IncompleteModelResult, VERSION, article_fingerprint
from pipeline.common import digest
from tools.phase5_pilot import budget_remaining, pilot, shortlist
from test_phase5_queue import MASTER, STAMP, article, snapshot


def sample(root, name, literal, date='2026년 12월 4일', **fields):
    row = article(name, **fields)
    source = f'김진행은 {date} 유튜브 정치 현장 방송에서 “{literal}”라고 말했다.'
    sha = snapshot(root, row, source)
    return row, {
        'priority': 0, 'article_id': row['id'], 'source_url': row['source_url'],
        'article_fingerprint': article_fingerprint(row),
        'candidate_hash': digest(literal), 'original_body_sha256': sha,
        'original_available': True, 'exact_direct_report': True,
    }


class QueuePilotTests(unittest.TestCase):
    def test_distinct_source_episode_and_known_prior_cases_are_excluded(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            records = [
                sample(root, 'alpha', '오늘 이 문제의 공개 토론을 제안하겠습니다'),
                sample(root, 'episode', '그 결정의 책임도 자세하게 살피겠습니다'),
                sample(root, 'benchmark', '오늘은 그 현장에 출입한 일이 있었습니다'),
                sample(root, 'cache', '기사의 일부는 이미 원문 확인을 마쳤습니다'),
                sample(root, 'bravo', '이번에는 별개의 시점 자료를 사용합니다', '2026년 12월 3일'),
                sample(root, 'stale', '검색 제목이나 원문이 바뀐 경우입니다', '2026년 12월 2일'),
            ]
            rows, plans = zip(*records)
            prior = {rows[3]['id']: {
                'state': 'complete', 'extractor_version': VERSION,
                'article_fingerprint': article_fingerprint(rows[3]),
                'original_body_sha256': plans[3]['original_body_sha256'],
            }}
            plans[-1]['original_body_sha256'] = 'b' * 64
            for i, plan in enumerate(plans):
                plan['priority'] = i + 1
            selected = shortlist({'queue': plans}, rows, MASTER, prior, ({rows[2]['id']}, set()), root, 8)
        self.assertEqual([case['article_id'] for case in selected], [rows[0]['id'], rows[4]['id']])

    def test_retry_preserves_successful_rows_and_second_model_only_sees_referrals(self):
        def fixture(name, case_id, literal):
            prefix = '김진행은 2026년 12월 4일 유튜브 정치 현장 방송에서 '
            passage = prefix + f'“{literal}”라고 공개적으로 말했다.'
            entry = {
                'case_id': case_id, 'article_id': digest(name), 'press_id': name,
                'original_body_sha256': hashlib.sha256(passage.encode()).hexdigest(),
                'source_url': 'https://example.com/' + name, 'published_at': STAMP,
                'quote_text': literal, 'context': passage, 'channels': MASTER,
            }
            decision = {
                'case_id': case_id, 'speaker_name': '김진행', 'speaker_role': 'host', 'channel_id': 'channel',
                'medium': 'tracked_broadcast', 'direct': True, 'relay': False, 'literal_exact': True,
                'speaker_proof': passage, 'venue_proof': prefix,
                'spoken_date': '2026-12-04', 'date_proof': prefix, 'context_proof': passage, 'reason': '원문 대조',
            }
            return entry, decision

        a, positive = fixture('alpha', 'case-a', '이번 정책을 원문으로 확인했습니다')
        b, negative = fixture('bravo', 'case-b', '이 표현에는 다른 발언자의 발언이 포함되었습니다')
        negative['relay'] = True
        details = [a, b]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / 'private-model-cache.json'
            with patch('tools.phase5_pilot.call_model', side_effect=[
                IncompleteModelResult([positive]), [negative], [positive],
            ]) as mock:
                results, report = pilot(details, path, root / 'ledger.json')
            requested = [(call.args[0], [row['case_id'] for row in call.args[1]]) for call in mock.call_args_list]
            self.assertEqual(requested, [
                ('gemini', ['case-a', 'case-b']), ('gemini', ['case-b']), ('openai', ['case-a']),
            ])
            self.assertEqual(mock.call_args_list[-1].args[1][0], mock.call_args_list[0].args[1][0])
            self.assertEqual([row['status'] for row in results], ['editor_review_candidate', 'screen_not_referred'])
            self.assertFalse(any(value in json.dumps(report) for value in ('case-a', 'case-b', 'example.com')))
            self.assertEqual(report['released'], 0)
            with patch('tools.phase5_pilot.call_model') as mock:
                _, second_report = pilot(details, path, root / 'ledger.json')
                mock.assert_not_called()
            self.assertEqual(second_report['cache_hits'], {'screen': 2, 'confirm': 1})

    def test_pilot_balance_includes_failed_unknown_reservations_across_days(self):
        ledger = [
            {'at': STAMP, 'purpose': 'phase5_pilot_confirm', 'actual_usd': None, 'reserved_usd': .22},
            {'at': '2026-12-07T12:00:00+09:00', 'purpose': 'phase5_pilot_screen', 'actual_usd': .01},
            {'at': '2026-12-07T12:00:00+09:00', 'purpose': 'live', 'actual_usd': .5},
        ]
        self.assertAlmostEqual(budget_remaining(ledger, '2026-12-07T13:00:00+09:00'), .53)


if __name__ == '__main__':
    unittest.main()
