import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from pipeline import pilot_news as pilot
from pipeline.collect_news import upstream,verified_outlet
from pipeline.common import save,load

CID='UC'+'p'*22
def candidate(name='가상방송TV',hosts=None):
    return {'channel_id':CID,'channel_name':name,'host_names':hosts or ['김용민'],'aliases':[],
            'search_keywords':[name],'exclusion_keywords':[]}
def article(title='가상방송TV 방송 소식'):
    return {'id':'sample','title':title,'summary':'','published':'2026-12-05T09:00:00+09:00','source_url':'https://www.yna.co.kr/view/sample',
            'source_name':'연합뉴스','press_id':'yna','candidate_matches':{},'verification_status':'pending','retrieved_queries':['가상방송TV']}

class PilotMatchingTests(unittest.TestCase):
    def test_host_homonym_stays_host_only(self):
        self.assertEqual(pilot.match_reason(article('김용민 의원이 국회에서 말했다'),candidate())['kind'],'host_only')
    def test_specific_channel_takes_precedence(self):
        self.assertEqual(pilot.match_reason(article('가상방송TV에서 김용민 의원을 다뤘다'),candidate())['kind'],'channel_term')
    def test_short_name_never_strong(self):
        self.assertEqual(pilot.match_reason(article('새날이 밝았다'),candidate('[공식] 새날'))['kind'],'short_name_ambiguous')
    def test_plan_is_bounded(self):
        rows=[{**candidate(), 'channel_id':str(i),'host_names':['진행자'+str(i)]} for i in range(10)]
        self.assertEqual(len(pilot.query_plan(rows)),20)
    def test_publication_does_not_inherit_parent_name(self):
        matcher=upstream().PressMatcher()
        self.assertIsNone(verified_outlet('https://weekly.chosun.com/news/articleView.html?idxno=1',matcher))
        self.assertEqual(verified_outlet('https://www.chosun.com/politics/1',matcher)['name'],'조선일보')
    def test_explicitly_verified_subdomain_accepted(self):
        self.assertEqual(verified_outlet('https://news.tvchosun.com/site/data/1.html',upstream().PressMatcher())['name'],'TV조선')
    def test_explicit_review_preserved(self):
        old=article();old['pilot_review']={'relevant':False,'reviewer':'test'}
        incoming=article();incoming['retrieved_queries']=['김용민']
        merged=pilot.merge_samples([old],[incoming])
        self.assertFalse(merged[0]['pilot_review']['relevant'])
        self.assertEqual(set(merged[0]['retrieved_queries']),{'가상방송TV','김용민'})

class PilotCollectionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.data=self.root/'data';self.private=self.data/'review/news_pilot_private'
        save(self.data/'review/channel_candidates.json',[candidate()])
        self.mod=upstream()
        self.patches=[patch.object(pilot,'ROOT',self.root),patch.object(pilot,'DATA',self.data),patch.object(pilot,'PRIVATE',self.private),
                      patch.object(pilot,'upstream',return_value=self.mod),patch.dict('os.environ',{'NAVER_CLIENT_ID':'TEST_ONLY','NAVER_CLIENT_SECRET':'TEST_ONLY'})]
        for p in self.patches:p.start()
    def tearDown(self):
        for p in reversed(self.patches):p.stop()
        self.temp.cleanup()
    def test_cache_private_quotes_and_no_production_writes(self):
        marker='검토 전에는 공개할 수 없는 테스트 인용문입니다'
        item={'originallink':'https://www.yna.co.kr/view/sample','title':'가상방송TV “'+marker+'”','description':'','pubDate':'Sat, 05 Dec 2026 09:00:00 +0900'}
        save(self.data/'raw/articles.json',[{'do_not_change':True}])
        with patch.object(self.mod,'fetch_from_naver',return_value=([item],None)) as fetch:
            first=pilot.collect(2);second=pilot.collect(2)
        self.assertEqual(fetch.call_count,2)
        self.assertEqual(first['api_calls'],2);self.assertEqual(second['api_calls'],0);self.assertEqual(second['cache_hits'],2)
        self.assertEqual(first['stored_unique_urls'],1)
        self.assertEqual(load(self.data/'raw/articles.json'),[{'do_not_change':True}])
        self.assertNotIn(marker,json.dumps(first,ensure_ascii=False))
        quotes=load(self.private/'quotes.json');self.assertEqual(len(quotes),1)
        self.assertEqual(quotes[0]['verification_status'],'pending');self.assertIsNone(quotes[0]['speaker_name']);self.assertIsNone(quotes[0]['spoken_at'])
        self.assertEqual(first['verified_quotes'],0);self.assertIsNone(first['nmi'])
    def test_failure_retains_previous_material_and_timestamp(self):
        old=article();old['pilot_review']={'relevant':True}
        save(self.private/'articles.json',[old]);save(self.data/'review/news_pilot_summary.json',{'last_success_at':'2026-12-04T09:00:00+09:00'})
        with patch.object(self.mod,'fetch_from_naver',return_value=([],'SECRET_MUST_NOT_BE_LOGGED')):
            result=pilot.collect(2)
        self.assertEqual(result['state'],'partial');self.assertEqual(result['stored_unique_urls'],1)
        self.assertEqual(result['last_success_at'],'2026-12-04T09:00:00+09:00')
        self.assertNotIn('SECRET_MUST_NOT_BE_LOGGED',(self.private/'errors.json').read_text(encoding='utf-8'))
        self.assertTrue(load(self.private/'articles.json')[0]['pilot_review']['relevant'])
    def test_invalid_request_bound(self):
        with self.assertRaises(ValueError):pilot.collect(21)

if __name__=='__main__':unittest.main()
