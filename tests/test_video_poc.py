import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import video_poc as poc


class VideoPocTests(unittest.TestCase):
    def test_balanced_plan_keeps_ten_channels_and_one_long_input(self):
        records = poc.samples('balanced')
        self.assertEqual(len(records), 10)
        self.assertEqual(len({row['channel_id'] for row in records}), 10)
        self.assertEqual(sum(row['sample_end']-row['sample_start'] >= 1200 for row in records), 1)
        self.assertTrue(all(poc.build_request(row)['store'] is False for row in records))
        self.assertTrue(all(not row['reference_quote_ids'] for row in records if row.get('balanced_end')))

    def test_ledger_incomplete_requests_count_toward_shared_daily_and_monthly_caps(self):
        rows = [{'at':'2026-12-07T01:00:00+09:00','reserved_usd':0.91,'actual_usd':None}]
        with self.assertRaises(ValueError):
            poc.check_budget(rows,'2026-12-07T02:00:00+09:00',0.1)
        poc.check_budget(rows,'2026-12-08T02:00:00+09:00',0.1)
        rows.append({'at':'2026-12-01T01:00:00+09:00','reserved_usd':9.04,'actual_usd':9.03})
        with self.assertRaises(ValueError):
            poc.check_budget(rows,'2026-12-08T02:00:00+09:00',0.1)

    def test_quote_comparison_requires_same_named_speaker_and_documented_reference(self):
        quotes = {'a':{'speaker_name':'진행자','quote_text':'확인된 발언입니다.'}}
        candidates = [{'speaker':'출연자','text':'확인된 발언입니다.'}]
        self.assertEqual(poc.press_match(candidates,['a'],quotes),[])
        candidates[0]['speaker'] = '진행자'
        self.assertEqual(poc.press_match(candidates,[],quotes),[])
        self.assertEqual(poc.press_match(candidates,['a'],quotes),['a'])

    def test_calls_keep_model_text_out_of_result_and_ledger(self):
        video = poc.samples('pilot')[0]
        segments = [
            {'speaker':'진행자','start':10,'end':13,'text':'비공개 영상 발언'},
            {'speaker':None,'start':20,'end':100000,'text':'범위 밖'},
        ]
        result = {'status':'completed','usage':{'total_input_tokens':4100,'total_output_tokens':120},
                  'steps':[{'type':'model_output','content':[{'type':'text','text':json.dumps({
                      'speech_detected':True,'segments':segments
                  })}]}]}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            with patch.object(poc.requests,'post') as post:
                post.return_value.status_code = 200
                post.return_value.json.return_value = result
                summary = poc.call_one(video,'not-a-secret',{},path/'ledger.json',path/'private')
                post.assert_called_once()
            self.assertEqual(summary['retained_candidate_count'],1)
            self.assertNotIn('비공개',json.dumps(summary,ensure_ascii=False))
            self.assertNotIn('비공개',(path/'ledger.json').read_text(encoding='utf8'))
            self.assertEqual(poc.load(path/'private'/(video['video_id']+'.json'))['segments'],segments[:1])
