import copy
import re
import unittest
from pipeline.common import DATA, channels, load
from pipeline.metrics import news_summary, nmi
from pipeline.quotes import extract, verified
from pipeline.verify_news import original_body, literal_channel_ids
from test_pipeline import article, channel, CID

class SourcedMasterTests(unittest.TestCase):
    def test_selected_hundred_match_official_identity(self):
        master=channels()
        self.assertEqual(len(master),100)
        self.assertEqual(len({c['channel_id'] for c in master}),100)
        for c in master:
            proof=c['identity_verification']
            self.assertTrue(c['included'])
            self.assertTrue(proof['verified'])
            self.assertEqual(proof['source_url'],c['channel_url'])
            self.assertIn(re.sub(r'\s','',c['channel_name']),re.sub(r'\s','',proof['observed_title']))
            self.assertIsNotNone(c['selection_observation']['subscribers'])
            self.assertEqual(c['selection_observation']['source_date'],'2026-12-06')
    def test_conflicting_external_sources_remain_unclassified(self):
        c=channel(classification_sources=[{'title':g,'url':'https://example.com/'+g,'orientation':g} for g in ['progressive','conservative']],classification_date='2026-12-06',classification_reviewed_by='test',classification_verified=True)
        self.assertEqual(channels([c])[0]['political_orientation'],'unclassified')
    def test_unclassified_identity_enters_whole_market(self):
        self.assertTrue(channels([channel()])[0]['included'])
    def test_orientation_audit_matches_the_published_master_without_losing_deferred_channels(self):
        audit=load(DATA/'review/classification_audit_20261206.json')
        next_audit=load(DATA/'review/classification_audit_20261207.json')
        rechecked={r['channel_id']:r for r in next_audit['decisions']}
        master={c['channel_id']:c for c in channels()}
        decisions=audit['decisions']
        self.assertEqual(len(decisions),audit['reviewed'])
        self.assertEqual(len({r['channel_id'] for r in decisions}),audit['reviewed'])
        self.assertEqual(sum(r['decision']=='classified' for r in decisions),audit['classified'])
        self.assertEqual(sum(r['decision']=='deferred' for r in decisions),audit['deferred'])
        for decision in decisions:
            c=master[decision['channel_id']]
            reviewed=rechecked[decision['channel_id']]
            self.assertTrue(c['included'])
            self.assertEqual(decision['after'],reviewed['previous_orientation'])
            self.assertEqual(c['political_orientation'],reviewed['orientation'])
            self.assertTrue(decision['reason'])
            if decision['decision']=='classified' and reviewed['decision']=='retained':
                self.assertTrue(c['classification_verified'])
                self.assertEqual(c['classification_sources'],decision['sources'])
                for proof in decision['sources']:
                    self.assertEqual(proof['orientation'],decision['after'])
                    self.assertLessEqual(proof['published_at'],decision['checked_at'][:10])
            elif reviewed['decision']=='deferred':
                self.assertEqual(c['political_orientation'],'unclassified')
        self.assertFalse(audit['blocked_source']['applied'])
        self.assertEqual(next_audit['previously_unclassified_reviewed'],21)
        self.assertEqual(set(rechecked),set(master))
        for identity, review in rechecked.items():
            self.assertEqual(master[identity]['political_orientation'],review['orientation'])
            if review['decision']=='source_conflict':
                self.assertFalse(master[identity]['classification_verified'])
                self.assertTrue(master[identity]['classification_conflict'])
        cohort=next_audit['news_index_cohort_change']
        self.assertNotEqual(cohort['before'],cohort['after'])
        self.assertEqual(set(cohort['previous_complete_days_preserved']) - {
            row['date'] for row in load(DATA/'processed/news_volume_daily.json') if row['cohort_id']==cohort['before']
        },set())

class ObservedNewsTests(unittest.TestCase):
    def test_partial_search_counts_do_not_require_nmi_denominator(self):
        rows=[article(date='2026-12-06'),article(id='b',date='2026-12-01')]
        result=news_summary(rows,[],[CID],'2026-12-06',True)
        self.assertEqual((result['daily'],result['days7'],result['days30']),(1,2,2))
        self.assertIsNone(result['change30'])
        self.assertIsNone(nmi(rows,{},[CID],'2026-12-01','2026-12-06',None))
    def test_missing_and_observed_zero_are_different(self):
        self.assertIsNone(news_summary([],[],[CID],'2026-12-06',False)['days7'])
        self.assertEqual(news_summary([],[],[CID],'2026-12-06',True)['days7'],0)
    def test_duplicate_and_multi_channel_article_counted_once(self):
        a=article(date='2026-12-06',channel_ids=[CID,'other'])
        self.assertEqual(news_summary([a,a],[],[CID,'other'],'2026-12-06',True)['days30'],1)
    def test_pending_and_rejected_not_published_counts(self):
        rows=[article(date='2026-12-06',verification_status=s) for s in ['pending','rejected']]
        self.assertEqual(news_summary(rows,[],[CID],'2026-12-06',True)['days30'],0)
    def test_original_body_ignores_related_sidebar(self):
        html='<nav>가상방송</nav><article>'+('무관한 본문입니다. '*20)+'<aside>가상방송</aside></article>'
        body,method=original_body(html)
        self.assertTrue(method)
        self.assertNotIn('가상방송',body)
        self.assertEqual(literal_channel_ids(body,channels([channel()])),[])
    def test_unstructured_page_never_verifies_original(self):
        self.assertEqual(original_body('<div>'+('가상방송 '*100)+'</div>'),('',None))
    def test_jsonld_original_body(self):
        body,method=original_body('<script type="application/ld+json">{"@type":"NewsArticle","articleBody":"'+('기사 본문 '*30)+'"}</script>')
        self.assertEqual(method,'jsonld_article_body')
        self.assertIn('기사 본문',body)

class QuoteReviewTests(unittest.TestCase):
    def test_truncated_title_does_not_bridge_into_summary(self):
        a=article(title='인물 “잘린 제목...',summary='다른 인물은 “실제 인용문이 여기 있습니다”라고 했다.')
        self.assertEqual([q['quote_text'] for q in extract(a)],['실제 인용문이 여기 있습니다'])
    def test_host_gate_rejects_guest_attribution(self):
        q=load(DATA/'review/quotes.json')[0]
        a=next(a for a in load(DATA/'raw/articles.json') if a['id']==q['evidence_article_id'])
        self.assertFalse(verified(q,{a['id']:a},{q['channel_id']:['다른 진행자']}))
    def test_public_quotes_are_literal_and_hosts(self):
        articles={a['id']:a for a in load(DATA/'raw/articles.json')}
        hosts={c['channel_id']:c['host_names'] for c in channels()}
        for q in load(DATA/'review/quotes.json'):
            self.assertTrue(verified(q,articles,hosts))
            self.assertNotIn('article_body',q)

if __name__=='__main__':unittest.main()
