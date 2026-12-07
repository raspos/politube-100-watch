from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from pipeline.ai_quotes import publication_mode_allows_automatic
from pipeline.common import save
from pipeline.quote_evidence import assess

CHANNEL={'channel_id':'channel','channel_name':'가상시사방송','aliases':[],'host_names':['김진행']}
LITERAL='예산안의 검토 기준을 설명하겠습니다'
VENUE='이출연은 2026년 12월 4일 유튜브 가상시사방송에 출연해'
REPORT=f'{VENUE} “{LITERAL}”라고 말했다.'


def example(text=REPORT):
    return {'quote_text':LITERAL,'context':text,'published_at':'2026-12-05T00:00:00+09:00',
            'channels':[CHANNEL]}


def answer(text=REPORT):
    return {'speaker_name':'이출연','speaker_role':'guest','channel_id':'channel',
            'medium':'tracked_broadcast','direct':True,'relay':False,'literal_exact':True,
            'speaker_proof':text,'venue_proof':VENUE,'context_proof':text,
            'spoken_date':'2026-12-04','date_proof':VENUE}


class QuoteEvidenceTests(unittest.TestCase):
    def test_independent_original_facets_and_date(self):
        result=assess(example(),answer())
        self.assertTrue(result['eligible'])
        self.assertEqual(result['spoken_date'],'2026-12-04')
        self.assertEqual(result['reported_at'],'2026-12-05T00:00:00+09:00')

    def test_later_statement_is_not_a_broadcast_even_with_exact_literal(self):
        text=VENUE+' 논의했다. 이후 입장문을 통해 '+f'“{LITERAL}”라고 말했다.'
        result=assess(example(text),answer(text))
        self.assertTrue(result['original'])
        self.assertTrue(result['speaker'])
        self.assertFalse(result['venue'])
        self.assertFalse(result['eligible'])

    def test_relay_or_role_disagreement_blocks_eligibility(self):
        for change in ({'relay':True},{'medium':'social'},{'speaker_role':'host'}):
            with self.subTest(change=change):
                self.assertFalse(assess(example(),{**answer(),**change})['eligible'])

    def test_missing_proof_does_not_assign_the_report_date(self):
        result=assess(example(),{**answer(),'spoken_date':'2026-12-05','date_proof':''})
        self.assertIsNone(result['spoken_date'])
        self.assertTrue(result['eligible'])

    def test_phase5_operator_mode_does_not_auto_release(self):
        with TemporaryDirectory() as temp:
            path=Path(temp)
            save(path/'config.json',{'quote_publication_mode':'operator_review'})
            self.assertFalse(publication_mode_allows_automatic(path))
