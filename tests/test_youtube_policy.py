import datetime as dt
import unittest
from pipeline.youtube_policy import recent, publication
from pipeline.metrics import channel_metrics, overview
from test_pipeline import CID,channel,snap

class RetentionTests(unittest.TestCase):
    def test_older_observations_expire_without_refreshing_historical_values(self):
        stamp='2026-12-06T12:00:00+09:00'
        rows=[{'collected_at':d,'subscribers':n} for d,n in [('2026-11-15T12:00:00+09:00',1),('2026-11-16T12:00:00+09:00',2),('2026-12-06T12:00:01+09:00',3)]]
        self.assertEqual(recent(rows,stamp),[rows[1]])
    def test_missing_or_naive_timestamp_cannot_extend_retention(self):
        self.assertEqual(recent([{}, {'collected_at':'2026-12-06T00:00:00'}],'2026-12-06T12:00:00+09:00'),[])
    def test_api_statistics_do_not_generate_growth_or_cross_owner_totals(self):
        rows=[{**snap(d,n),'source':'youtube_data_api_v3'} for d,n in [('2026-11-29',100),('2026-12-06',120)]]
        c=channel(included=True)
        row=channel_metrics(c,rows,[],[],[],{},None,'2026-12-06',False)
        self.assertEqual(row['subscribers'],120)
        self.assertIsNone(row['delta7']);self.assertIsNone(row['observed_peak'])
        o=overview([row],rows,[],[],{},None,'2026-12-06',False)
        self.assertIsNone(o['subscribers'])
        self.assertEqual(o['coverage']['subscribers'],1)
    def test_publication_gate_keeps_raw_fields_and_news(self):
        data={'channels':[{'subscribers':100,'total_views':200,'video_count':3,'delta7':5}],
              'overview':{'channels':1,'subscribers':100,'quotes7':2},'series':[{'date':'2026-12-06','subscribers':100,'news':4}]}
        publication(data)
        self.assertEqual(data['channels'][0]['subscribers'],100)
        self.assertIsNone(data['channels'][0]['delta7'])
        self.assertIsNone(data['overview']['subscribers'])
        self.assertEqual(data['series'][0]['news'],4)

if __name__=='__main__':unittest.main()
