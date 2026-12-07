"""Test the ranking-only planner against backed, ambiguous, and resolved leads."""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from pipeline.ai_quotes import VERSION, article_fingerprint
from pipeline.common import digest, save
from pipeline.quotes import extract
from tools.phase5_queue import make_plan, private_path

LITERAL = '이번 정책을 공개 토론에 올리겠습니다'
STAMP = '2026-12-05T12:00:00+09:00'
MASTER = [{
    'channel_id': 'channel', 'channel_name': '정치 현장 방송',
    'aliases': ['정치현장'], 'host_names': ['김진행'], 'included': True,
}]


def article(name, **extra):
    return {
        'id': digest(name), 'title': f'“{LITERAL}”', 'published': STAMP,
        'source_url': 'https://example.com/' + name, 'source_name': name,
        'press_id': name, 'verification_status': 'pending', **extra,
    }


def snapshot(path, row, body, **extra):
    sha = hashlib.sha256(body.encode()).hexdigest()
    save(path / (row['id'] + '.json'), {
        'body': body, 'sha256': sha, 'source_url': row['source_url'], **extra,
    })
    return sha


class QueuePlanTests(unittest.TestCase):
    def test_distinct_backed_sources_group_but_equal_titles_alone_do_not(self):
        first, second, headline_only, unclear = map(article, ('first', 'second', 'headline', 'unclear'))
        original = f'이검토 의원은 2026년 12월 4일 유튜브 정치 현장 방송에 출연해 “{LITERAL}”라고 말했다.'
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot(root, first, original)
            snapshot(root, second, original.replace('말했다', '밝혔다'))
            snapshot(root, headline_only, f'“{LITERAL}”\n공개 일정이 이어졌다.')
            snapshot(root, unclear, original.replace('2026년 12월 4일', '이날'))
            plan = make_plan([first, second, headline_only, unclear], [], [], {}, MASTER, [], root, '2026-12-07')
        self.assertEqual(plan['states'], {'approve': 0, 'exclude': 0, 'needs_check': 4})
        self.assertEqual(plan['source_backed_candidates'], 3)
        self.assertEqual(plan['multisource_candidates'], 2)
        self.assertEqual({row['article_id'] for row in plan['queue'][:2]}, {first['id'], second['id']})
        self.assertEqual({row['corroboration_count'] for row in plan['queue'][2:]}, {0})
        self.assertNotIn(LITERAL, json.dumps(plan, ensure_ascii=False))

    def test_hold_and_finished_revision_and_exclusion_require_exact_proof(self):
        held, finished, excluded, changed, duplicated = map(article, ('held', 'finished', 'excluded', 'changed', 'duplicate'))
        duplicated['dup_of'] = held['id']
        withheld = [held, finished, excluded, changed, duplicated]
        body = f'김진행은 유튜브 정치 현장 방송에서 “{LITERAL}”라고 말했다.'
        literal = digest(LITERAL)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            hashes = {row['id']: snapshot(root, row, body) for row in withheld}
            cache = {
                row['id']: {
                    'state': 'complete', 'extractor_version': VERSION,
                    'article_fingerprint': article_fingerprint(row), 'original_body_sha256': hashes[row['id']],
                    'pending_promotion_hashes': [literal] if row is held else [],
                } for row in [held, finished]
            }
            audit = [{
                'article_id': row['id'], 'candidate_hash': literal, 'action': 'archive_only',
                'decision': 'archive_only', 'reason': '원문 맥락 대조',
                'source_url': row['source_url'], 'original_body_sha256': body_hash,
                'reviewed_by': 'editor', 'reviewed_at': STAMP,
            } for row, body_hash in [(excluded, hashes[excluded['id']]), (changed, 'c' * 64)]]
            plan = make_plan(withheld, [], audit, cache, MASTER, [], root, '2026-12-07')
        self.assertEqual(plan['states'], {'approve': 0, 'exclude': 1, 'needs_check': 2})
        self.assertEqual(plan['omissions'], {'completed_revision': 1, 'duplicate_or_noncanonical': 1})
        self.assertTrue(next(row for row in plan['queue'] if row['article_id'] == held['id'])['editorial_hold'])
        self.assertIn(changed['id'], {row['article_id'] for row in plan['queue']})

    def test_only_actual_verified_archive_is_counted_as_approved(self):
        row = article('verified', channel_ids=['channel'], reviewed_by='editor', reviewed_at=STAMP)
        row['verification_status'] = 'verified'
        approval = {
            **extract(row)[0], 'verification_status': 'verified', 'speaker_name': '김진행',
            'speaker_role': 'host', 'channel_id': 'channel', 'topic': '정책',
            'attribution_verified': True, 'evidence_excerpt': f'김진행은 “{LITERAL}”라고 말했다.',
            'reviewed_at': STAMP, 'reviewed_by': 'editor',
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            counts = make_plan([row], [approval], [], {}, MASTER, [], root, '2026-12-07')['states']
            self.assertEqual(counts, {'approve': 1, 'exclude': 0, 'needs_check': 0})
            bad = {**approval, 'attribution_verified': False}
            counts = make_plan([row], [bad], [], {}, MASTER, [], root, '2026-12-07')['states']
            self.assertEqual(counts, {'approve': 0, 'exclude': 0, 'needs_check': 1})
            self.assertRaises(ValueError, private_path, root / 'data/priority.json', root=root)

    def test_phase5_audit_precedes_old_completed_state_without_guessing_new_proof(self):
        excluded, unresolved, changed = map(article, ('wrong-venue', 'unresolved', 'changed'))
        checked = {
            row['id']: {
                'state': 'complete', 'extractor_version': VERSION,
                'article_fingerprint': article_fingerprint(row), 'original_body_sha256': 'a' * 64,
            } for row in [excluded, unresolved, changed]
        }
        literal_sha = hashlib.sha256(LITERAL.encode()).hexdigest()
        body = f'김진행은 유튜브 정치 현장 방송에서 “{LITERAL}”라고 말했다.'
        reaudit = [{
            'article_id': row['id'], 'source_url': row['source_url'], 'literal_sha256': literal_sha,
            'status': status, 'source_sha256': 'a' * 64,
        } for row, status in [
            (excluded, 'wrong_venue_or_requote'), (unresolved, 'unresolved'), (changed, 'wrong_venue_or_requote'),
        ]]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot(root, changed, body)
            plan = make_plan([excluded, unresolved, changed], [], [], checked, MASTER, [], root,
                             '2026-12-07', reaudit=reaudit)
        self.assertEqual(plan['states'], {'approve': 0, 'exclude': 1, 'needs_check': 2})
        self.assertEqual({row['article_id'] for row in plan['queue']}, {unresolved['id'], changed['id']})


if __name__ == '__main__':
    unittest.main()
