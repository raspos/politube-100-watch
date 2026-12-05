"""Synthetic fixtures live only in tests. No fixture is ever exported to the site."""
import copy
import datetime as dt
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.common import channels, complete_sum, pct, day
from pipeline.metrics import change, nmi, unique_articles, article_matches, money_total, channel_metrics
from pipeline.collect_youtube import parse_channel, merge_snapshots
from pipeline.collect_news import merge, normalise, upstream
from pipeline.quotes import extract, verified, consolidate
from pipeline.import_data import validate_money
from bokwatch.press import validate_config, PressIndex

CID='UC'+'x'*22
def channel(**kwargs):
    c={'channel_id':CID,'channel_name':'테스트용 가상 채널','channel_url':'https://www.youtube.com/channel/'+CID,
       'host_names':['테스트 인물'],'aliases':['가상방송'],'political_orientation':'progressive','classification_sources':[],
       'classification_date':None,'channel_type':'independent','search_keywords':[],'exclusion_keywords':['무관한 동명'],'active_status':'active'}
    return {**c,**kwargs}
def snap(date,subs=100,views=1000):
    return {'channel_id':CID,'date':date,'collected_at':date+'T09:00:00+09:00','subscribers':subs,'views':views,'source_url':'https://www.youtube.com/channel/'+CID}
def article(id='a',date='2025-01-01',**kwargs):
    return {'id':id,'title':'가상방송 관련 테스트 기사','summary':'테스트 요약','published':date+'T12:00:00+09:00',
            'press_id':'yna','source_url':'https://www.yna.co.kr/view/'+id,'source_name':'연합뉴스','channel_ids':[CID],'verification_status':'verified',**kwargs}

class MasterTests(unittest.TestCase):
    def test_no_evidence_means_unclassified(self):
        self.assertEqual(channels([channel()])[0]['political_orientation'],'unclassified')
    def test_review_required(self):
        c=channel(classification_sources=[{'title':'검토 근거','url':'https://example.com/source'}],classification_date='2026-12-05')
        self.assertEqual(channels([c])[0]['political_orientation'],'unclassified')
        c.update(classification_verified=True,classification_reviewed_by='tester')
        self.assertEqual(channels([c])[0]['political_orientation'],'progressive')
    def test_official_channel_excluded(self):
        self.assertFalse(channels([channel(channel_type='party')])[0]['included'])
    def test_duplicate_master_rejected(self):
        with self.assertRaises(ValueError):channels([channel(),channel()])
    def test_mismatched_channel_url(self):
        with self.assertRaises(ValueError):channels([channel(channel_url='https://youtube.com/channel/UCwrong')])
    def test_registry_47(self):
        self.assertEqual(validate_config(),[])
    def test_portal_not_publisher(self):
        self.assertEqual(PressIndex().identify({'link':'https://n.news.naver.com/mnews/article/001/1'})['status'],'review')

class StatisticsTests(unittest.TestCase):
    def test_missing_is_not_zero(self):
        self.assertIsNone(complete_sum([]));self.assertIsNone(complete_sum([1,None]));self.assertEqual(complete_sum([0,1]),1)
    def test_zero_denominator(self):self.assertIsNone(pct(1,0))
    def test_exact_date_required(self):
        self.assertIsNone(change([snap('2026-12-04'),snap('2026-11-03')],CID,'2026-12-04',30,'subscribers'))
    def test_counter_fall_not_negative_views(self):
        rows=[snap('2026-12-04',views=100),snap('2026-11-04',views=200)]
        self.assertIsNone(change(rows,CID,'2026-12-04',30,'views'))
    def test_subscriber_fall_allowed(self):
        rows=[snap('2026-12-04',subs=90),snap('2026-11-04',subs=100)]
        self.assertEqual(change(rows,CID,'2026-12-04',30,'subscribers'),-10)
    def test_hidden_subscribers(self):
        s=parse_channel({'id':CID,'statistics':{'hiddenSubscriberCount':True,'subscriberCount':'999'}},'2026-12-05T09:00:00+09:00')
        self.assertIsNone(s['subscribers']);self.assertIsNone(s['views'])
    def test_idempotent_snapshot_merge(self):self.assertEqual(len(merge_snapshots([snap('2026-12-05')],[snap('2026-12-05')])),1)
    def test_kst_boundary(self):self.assertEqual(day('2026-12-04T17:00:00Z'),'2026-12-05')
    def test_observed_peak_not_all_time(self):
        c=channels([channel()])[0];r=channel_metrics(c,[snap('2026-12-05')],[],[],[],{},None,'2026-12-05',False)
        self.assertIsNone(r['peak']);self.assertEqual(r['observed_peak'],100)

class NewsTests(unittest.TestCase):
    def test_merge_preserves_reviews_on_recollection(self):
        old=article(reviewed_by='tester');new=article(verification_status='pending')
        self.assertEqual(merge([old],[new])[0]['verification_status'],'verified')
    def test_failed_collection_merge_keeps_previous(self):self.assertEqual(len(merge([article()],[])),1)
    def test_wire_duplicate_identified(self):
        a=article();b=article(id='b',press_id='newsis',published='2025-01-01T13:00:00+09:00')
        rows=merge([],[a,b]);self.assertEqual(len(unique_articles(rows,[CID])),1)
    def test_overlap_group_counted_once(self):
        a=article(channel_ids=[CID,'other']);self.assertEqual(len(unique_articles([a,a],[CID,'other'])),1)
    def test_host_alone_not_auto_match(self):self.assertFalse(article_matches({'title':'테스트 인물 등장','summary':''},channel()))
    def test_exclusion_keywords(self):self.assertFalse(article_matches({'title':'가상방송 무관한 동명','summary':''},channel()))
    def test_no_fake_publisher_from_label(self):
        mod=upstream();m=mod.PressMatcher()
        self.assertIsNone(normalise({'originallink':'https://example.com/news','title':'test','pubDate':'2026-12-05T09:00:00+09:00','press_hint':'연합뉴스'},m,mod.clean_html))
    def test_missing_publication_date_rejected(self):
        mod=upstream();self.assertIsNone(normalise({'originallink':'https://www.yna.co.kr/view/test','title':'test'},mod.PressMatcher(),mod.clean_html))

class NMITests(unittest.TestCase):
    def setUp(self):
        self.articles=[article(id='b',date='2025-01-01'),article(id='c',date='2026-12-05')]
        self.baseline={'start':'2025-01-01','end':'2025-01-01','verified':True,'registry_sha256':'abc','method_id':'v1'}
        self.corpus={'continuity_verified':True,'registry_sha256':'abc','current_registry_sha256':'abc','method_id':'v1','daily':[
            {'date':'2025-01-01','complete':True,'outlets_count':47,'total_unique_articles':2,'article_ids':['b','z']},
            {'date':'2026-12-05','complete':True,'outlets_count':47,'total_unique_articles':4,'article_ids':['c','x','y','z2']}]}
    def calc(self):return nmi(self.articles,self.corpus,[CID],'2026-12-05','2026-12-05',self.baseline)
    def test_weighted_share(self):self.assertEqual(self.calc(),50)
    def test_missing_denominator(self):self.corpus['daily']=[];self.assertIsNone(self.calc())
    def test_zero_baseline(self):self.articles=self.articles[1:];self.assertIsNone(self.calc())
    def test_changed_registry(self):self.corpus['current_registry_sha256']='new';self.assertIsNone(self.calc())
    def test_incomplete_day(self):self.corpus['daily'][1]['complete']=False;self.assertIsNone(self.calc())
    def test_denominator_id_mismatch(self):self.corpus['daily'][1]['article_ids']=[];self.assertIsNone(self.calc())

class QuoteTests(unittest.TestCase):
    def test_extract_only_literal_candidates(self):
        a=article(title='인물 “실제로 기사에 존재하는 테스트 발언입니다”',summary='')
        q=extract(a)[0];self.assertEqual(q['verification_status'],'pending');self.assertIsNone(q['speaker_name']);self.assertIsNone(q['spoken_at'])
    def test_unverified_quote_hidden(self):self.assertFalse(verified(extract(article(title='“실제로 기사에 존재하는 테스트 발언입니다”'))[0],{'a':article()}))
    def test_verified_literal_with_attribution(self):
        a=article();q=extract(article(title='테스트 인물 “실제로 기사에 존재하는 테스트 발언입니다”'))[0]
        q.update(speaker_name='테스트 인물',channel_id=CID,topic='테스트',evidence_excerpt='테스트 인물은 “실제로 기사에 존재하는 테스트 발언입니다”라고 말했다.',reviewed_by='tester',reviewed_at='2026-12-05',attribution_verified=True,verification_status='verified')
        self.assertTrue(verified(q,{'a':a}));q['quote_text']='기사가 말하지 않은 임의로 만든 발언입니다';self.assertFalse(verified(q,{'a':a}))
    def test_ambiguous_dates_not_merged(self):
        a={'quote_id':'a','speaker_name':'인물','channel_id':CID,'quote_text':'같은 발언','spoken_at':None,'related_articles':['a']}
        b={**a,'quote_id':'b','related_articles':['b']};self.assertEqual(len(consolidate([a,b])),2)
        a['speech_event_id']=b['speech_event_id']='event';self.assertEqual(len(consolidate([a,b])),1)

class MoneyTests(unittest.TestCase):
    def test_no_implicit_currency_conversion(self):
        with self.assertRaises(ValueError):validate_money([{'channel_id':CID,'date':'2026-12-05','amount':1,'permission_reference':'license','source_url':'https://example.com','verified':True,'currency':'USD','period_timezone':'UTC'}])
    def test_missing_day_not_zero(self):self.assertIsNone(money_total([],CID,'2026-12-01','2026-12-05'))

if __name__=='__main__':unittest.main()
