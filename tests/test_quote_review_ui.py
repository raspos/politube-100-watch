import hashlib
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from pipeline.ai_quotes import article_fingerprint
from pipeline.common import digest, load, save
from pipeline.review_promotions import apply
from tools.quote_review_ui import DECISION_FILE, DRAFT_FILE, Workbench, checked_source_dir, handler_for


AID = 'a' * 24
CID = 'UC' + 'b' * 22
QUOTE = '예산 협의가 끝나면 구체적인 합의안을 발표하겠습니다'
BODY = f'김진행은 시험방송에서 “{QUOTE}”라고 말했다.'
MASTER = [{'channel_id': CID, 'channel_name': '시험방송', 'aliases': ['시험방송'], 'host_names': ['김진행']}]


class QuoteReviewAppTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.source = self.root / '.cache' / 'review'
        self.data = self.root / 'data'
        self.key = f'{AID}/{digest(QUOTE)}'
        self.article = {'id': AID, 'title': '가상 취재', 'source_name': '가상 매체', 'source_url': 'https://example.org/a',
                        'published': '2026-12-07T10:00:00+09:00', 'summary': '', 'channel_ids': [],
                        'candidate_channel_ids': [CID], 'verification_status': 'pending'}
        save(self.data / 'raw/articles.json', [self.article])
        save(self.data / 'config.json', {'quote_publication_mode': 'operator_review'})
        save(self.data / 'processed/ai_quote_cache.json', {AID: {
            'article_fingerprint': article_fingerprint(self.article), 'pending_promotion_hashes': [digest(QUOTE)],
            'original_body_sha256': hashlib.sha256(BODY.encode()).hexdigest(),
        }})
        self.packet = self.source / (AID + '.json')
        save(self.packet, {'body': BODY, 'source_url': self.article['source_url']})
        self.workbench = Workbench(self.source, '가상 검토자', data=self.data, master=MASTER)
        self.approval = {'action': 'approve', 'speaker_name': '김진행', 'speaker_role': 'host', 'channel_id': CID,
                         'reason': '원문 발언자 확인', 'topic': '예산 협의', 'evidence_excerpt': BODY,
                         'venue_evidence': BODY, 'context_proof': BODY,
                         'confirm_broadcast': True, 'confirm_direct_original': True}

    def export(self):
        with patch('tools.quote_review_ui.ROOT', self.root):
            return self.workbench.export_decisions()

    def test_approval_stays_private_until_explicit_promotion(self):
        record = self.workbench.item_view(self.key)
        self.assertEqual(record['literal'], QUOTE)
        self.assertEqual(record['contexts'], [BODY])
        self.workbench.save_decision(self.key, self.approval)
        self.assertTrue((self.source / DRAFT_FILE).is_file())
        self.assertFalse((self.source / DECISION_FILE).exists())
        exported = self.export()
        self.assertEqual(exported['approve'], 1)
        self.assertFalse((self.data / 'review/quotes.json').exists())
        self.assertEqual(load(self.data / 'raw/articles.json'), [self.article])
        decisions = load(self.source / DECISION_FILE)
        self.assertEqual((decisions[0]['medium'], decisions[0]['direct'], decisions[0]['relay']), ('tracked_broadcast', True, False))
        applied = apply(decisions, self.source, self.workbench.reviewer, self.data, MASTER)
        self.assertEqual(applied, (1, 0))
        self.assertEqual(self.workbench.list_view()['queue'], [])
        [quote] = load(self.data / 'review/quotes.json')
        self.assertEqual(quote['quote_text'], QUOTE)
        self.assertNotIn('evidence_excerpt', quote)

    def test_hold_invalidates_export_and_remains_in_queue(self):
        self.workbench.save_decision(self.key, {'action': 'archive_only', 'reason': '관련 방송 확인이 필요함'})
        self.assertEqual(self.export()['exclude'], 1)
        self.workbench.save_decision(self.key, {'action': 'hold'})
        self.assertEqual(self.workbench.list_view()['queue'][0]['action'], 'hold')
        self.assertFalse((self.source / DECISION_FILE).exists())
        with self.assertRaisesRegex(ValueError, '적용할'):
            self.export()

    def test_changed_original_blocks_terminal_decision_and_export(self):
        with self.assertRaisesRegex(ValueError, '원문'):
            self.workbench.save_decision(self.key, {**self.approval, 'evidence_excerpt': '임의로 고친 근거'})
        self.workbench.save_decision(self.key, self.approval)
        save(self.packet, {'body': BODY + ' 추가', 'source_url': self.article['source_url']})
        self.assertFalse(self.workbench.item_view(self.key)['ready'])
        with self.assertRaisesRegex(ValueError, '같은 기사 원문 해시'):
            self.export()

    def test_approval_requires_explicit_confirmation_with_source_context(self):
        with self.assertRaisesRegex(ValueError, '직접 발언 여부'):
            self.workbench.save_decision(self.key, {**self.approval, 'confirm_direct_original': False})
        with self.assertRaisesRegex(ValueError, '발언 맥락'):
            self.workbench.save_decision(self.key, {**self.approval, 'context_proof': '원문에 없는 주장'})
        self.assertFalse((self.source / DRAFT_FILE).exists())

    def test_packets_and_decisions_are_restricted_to_private_directory(self):
        self.assertEqual(checked_source_dir(self.source, self.root), self.source)
        for outside in [self.root / 'data', self.root / '.cache', self.root.parent]:
            with self.assertRaises(ValueError):
                checked_source_dir(outside, self.root)

    def test_priority_plan_does_not_add_unapproved_keys_to_queue(self):
        save(self.source / 'priority.json', {'queue': [
            {'key': 'x/y', 'priority': 1}, {'key': self.key, 'priority': 2, 'editorial_hold': True},
        ]})
        [row] = self.workbench.list_view()['queue']
        self.assertEqual((row['key'], row['priority'], row['editorial_hold']), (self.key, 2, True))

    def test_loopback_requires_path_token_and_same_origin_writes(self):
        server = SimpleNamespace(server_port=49152)
        handler = handler_for(self.workbench, 'fixture-token')
        origin = f'http://127.0.0.1:{server.server_port}'
        prefix = '/review/fixture-token/'

        def request(method, path, payload=None, headers=None):
            body = json.dumps(payload).encode('utf-8') if payload else b''
            headers = {'Host': f'127.0.0.1:{server.server_port}', 'Content-Length': len(body), **(headers or {})}
            lines = [f'{method} {path} HTTP/1.0', *(f'{key}: {value}' for key, value in headers.items()), '', '']
            reader = BytesIO('\r\n'.join(lines).encode('ascii') + body)
            writer = BytesIO()
            socket = SimpleNamespace(makefile=lambda *_: reader, sendall=writer.write)
            handler(socket, ('127.0.0.1', 57315), server)
            head, _, content = writer.getvalue().partition(b'\r\n\r\n')
            status, *header_lines = head.decode('latin-1').split('\r\n')
            return int(status.split()[1]), dict(line.split(': ', 1) for line in header_lines), content

        self.assertEqual(request('GET', '/review/wrong/api/queue')[0], 404)
        self.assertEqual(request('GET', prefix+'api/queue', headers={'Host': 'untrusted.example'})[0], 404)
        _, headers, result = request('GET', prefix+'api/queue')
        self.assertEqual(headers['Cache-Control'], 'no-store')
        self.assertEqual(headers['Referrer-Policy'], 'no-referrer')
        self.assertNotIn(QUOTE, result.decode('utf-8'))
        payload = {'key': self.key, 'action': 'hold'}
        blocked = request('POST', prefix+'api/decision', payload, {'Content-Type':'application/json', 'Origin':'https://untrusted.example'})
        self.assertEqual(blocked[0], 403)
        good = request('POST', prefix+'api/decision', payload, {'Content-Type':'application/json', 'Origin':origin})
        self.assertEqual(good[0], 200)
        self.assertEqual(self.workbench.review_state()[self.key]['action'], 'hold')


if __name__ == '__main__':
    unittest.main()
