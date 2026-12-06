import datetime as dt
import unittest
from unittest.mock import patch
from pipeline.youtube_policy import recent, publication, retention
from pipeline.metrics import channel_metrics, overview
from test_pipeline import CID,channel,snap

class RetentionTests(unittest.TestCase):
    def test_older_observations_expire_without_refreshing_historical_values(self):
        stamp='2026-12-06T12:00:00+09:00'
        rows=[{'collected_at':d,'subscribers':n} for d,n in [('2026-11-15T12:00:00+09:00',1),('2026-11-16T12:00:00+09:00',2),('2026-12-06T12:00:01+09:00',3)]]
        self.assertEqual(recent(rows,stamp,auth={}),[rows[1]])
    def test_missing_or_naive_timestamp_cannot_extend_retention(self):
        self.assertEqual(recent([{}, {'collected_at':'2026-12-06T00:00:00'}],'2026-12-06T12:00:00+09:00',auth={}),[])
    def test_api_statistics_do_not_generate_growth_or_cross_owner_totals(self):
        rows=[{**snap(d,n),'source':'youtube_data_api_v3'} for d,n in [('2026-11-29',100),('2026-12-06',120)]]
        c=channel(included=True)
        with patch('pipeline.metrics.derived_enabled',return_value=False):
            row=channel_metrics(c,rows,[],[],[],{},None,'2026-12-06',False)
        self.assertEqual(row['subscribers'],120)
        self.assertIsNone(row['delta7']);self.assertIsNone(row['observed_peak'])
        with patch('pipeline.metrics.aggregation_enabled',return_value=False):
            o=overview([row],rows,[],[],{},None,'2026-12-06',False)
        self.assertIsNone(o['subscribers'])
        self.assertEqual(o['coverage']['subscribers'],1)
    def test_publication_gate_keeps_raw_fields_and_news(self):
        data={'channels':[{'subscribers':100,'total_views':200,'video_count':3,'delta7':5}],
              'overview':{'channels':1,'subscribers':100,'quotes7':2},'groups':{'progressive':{'subscribers':100,'total_views_top5_share':100}},'series':[{'date':'2026-12-06','subscribers':100,'news':4}]}
        publication(data,auth={})
        self.assertEqual(data['channels'][0]['subscribers'],100)
        self.assertIsNone(data['channels'][0]['delta7'])
        self.assertIsNone(data['overview']['subscribers'])
        self.assertIsNone(data['groups']['progressive']['subscribers'])
        self.assertIsNone(data['groups']['progressive']['total_views_top5_share'])
        self.assertEqual(data['series'][0]['news'],4)

class ExceptionApprovalTests(unittest.TestCase):
    def test_confirmed_approval_enables_arithmetic_without_filling_missing_periods(self):
        snapshots=[{**snap(d,n,v),'source':'youtube_data_api_v3'} for d,n,v in [('2026-11-29',100,1000),('2026-12-06',120,1500)]]
        c=channel(included=True)
        with patch('pipeline.metrics.derived_enabled',return_value=True),patch('pipeline.metrics.aggregation_enabled',return_value=True):
            row=channel_metrics(c,snapshots,[],[],[],{},None,'2026-12-06',False)
            row.update(total_views=1500,video_count=12)
            o=overview([row],snapshots,[],[],{},None,'2026-12-06',False)
        self.assertEqual(row['delta7'],20)
        self.assertEqual(row['observed_peak'],120)
        self.assertIsNone(row['delta30']);self.assertIsNone(row['views30'])
        self.assertEqual(o['subscribers'],120);self.assertEqual(o['total_views'],1500)
        self.assertIsNone(o['growing']);self.assertIsNone(o['subscriber_change'])
    def test_365_day_limit_includes_the_seven_day_restore_copy(self):
        approval={'status':'user_confirmed','cross_owner_aggregation':True,'derived_metrics':True,'max_total_retention_days':365,'state_artifact_retention_days':7}
        window,backup,maximum=retention(approval)
        self.assertEqual((window,backup,maximum),(358,7,365))
        end=dt.datetime.fromisoformat('2026-12-06T12:00:00+09:00')
        rows=[{'collected_at':(end-dt.timedelta(days=n)).isoformat()} for n in [29,357,358]]
        self.assertEqual(recent(rows,end.isoformat(),auth=approval),rows[:2])
        payload={'channels':[{'delta7':5}],'overview':{'subscribers':120,'total_views':1500},'series':[{'subscribers':120}]}
        publication(payload,auth=approval)
        self.assertEqual(payload['channels'][0]['delta7'],5)
        self.assertEqual(payload['overview']['subscribers'],120)
        self.assertTrue(payload['youtube_policy']['long_term_authorization'])

if __name__=='__main__':unittest.main()
