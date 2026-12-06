"""Test failed collection, coherent time windows, and strict market arithmetic."""

import unittest

from pipeline.common import channels
from pipeline.metrics import offset
from pipeline.phase3_metrics import (
    cohort_id, enrich_rows, hhi, interval_change, issues, market, news_volume,
    pearson, record_news_day, relations,
)
from test_pipeline import CID, article, snap

END = '2026-12-06'
COLLECTION_DAY = offset(END, -1)
STAMP = END + 'T14:00:00+09:00'
COVERAGE = {
    'observed_at': STAMP, 'query_count': 112, 'channel_count': 100, 'outlet_count': 47,
    'failed_queries': 0, 'query_plan_sha256': 'plan-v1', 'query_limit': 100,
    'verification_method': 'verified-source-v2',
}


class NewsVolumeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.master = channels()
        cls.members = [r['channel_id'] for r in cls.master if r['included']]
        cls.scope = cohort_id(cls.master, 'registry', COVERAGE)

    def test_scope_changes_when_verification_or_search_changes(self):
        for change in ({'query_limit': 50}, {'query_plan_sha256': 'different'}, {'verification_method': 'different'}):
            self.assertNotEqual(self.scope, cohort_id(self.master, 'registry', {**COVERAGE, **change}))

    def test_current_success_empty_and_stale_coverage_are_distinct(self):
        stale = record_news_day([], COVERAGE, self.master, 'registry', [], STAMP, None)[0]
        failure = record_news_day([], {**COVERAGE, 'failed_queries': 1}, self.master, 'registry', [], STAMP, set())[0]
        empty = record_news_day([], COVERAGE, self.master, 'registry', [], STAMP, set())[0]
        self.assertFalse(stale['collection_ok'])
        self.assertFalse(failure['collection_ok'])
        self.assertTrue(empty['collection_ok'])
        self.assertTrue(empty['review_complete'])
        self.assertEqual(empty['channel_article_ids'], {})
        self.assertEqual(record_news_day([empty], COVERAGE, self.master, 'registry', [], STAMP, None), [empty])

    def test_pending_day_can_be_closed_on_a_later_run_without_adding_out_of_scope_articles(self):
        cid = self.members[0]
        source = article('recorded', COLLECTION_DAY, channel_ids=[cid], verification_status='pending')
        unrelated = article('old-scope', COLLECTION_DAY, channel_ids=[cid], reviewed_by='test', reviewed_at=STAMP)
        records = [source, unrelated]
        ledger = record_news_day([], COVERAGE, self.master, 'registry', records, STAMP, {'recorded'})
        self.assertFalse(ledger[0]['review_complete'])
        source.update(verification_status='verified', reviewed_at=STAMP, reviewed_by='test')
        future = offset(END, 1) + 'T14:00:00+09:00'
        ledger = record_news_day(ledger, {**COVERAGE, 'observed_at': future}, self.master, 'registry', records, future, set())
        self.assertTrue(ledger[0]['review_complete'])
        self.assertEqual(ledger[0]['channel_article_ids'], {cid: ['recorded']})

    def test_first_thirty_successful_days_exclude_failed_days_and_future_dates(self):
        cid1, cid2 = self.members[:2]
        ledger = []
        for i in range(37, 0, -1):
            ledger.append({
                'date': offset(END, -i), 'cohort_id': self.scope,
                'collection_ok': i != 33, 'review_complete': True,
                'channel_article_ids': {cid1: [f'a{i}'], cid2: [f'a{i}']},
            })
        ledger.append({**ledger[-1], 'date': END})
        result = news_volume(ledger, self.scope, self.master, END)
        self.assertEqual(result['normal_days'], 36)
        self.assertEqual(result['baseline_days'], 30)
        self.assertNotIn(offset(END, -33), result['baseline']['dates'])
        self.assertNotIn(END, result['baseline']['dates'])
        self.assertEqual(result['groups']['all']['days7'], 7)
        self.assertEqual(result['groups']['all']['index7'], 100)
        self.assertEqual(result['channels'][cid1]['index7'], 100)
        self.assertIsNone(result['channels'][self.members[2]]['index7'])
        ledger[-2]['review_complete'] = False
        result = news_volume(ledger, self.scope, self.master, END)
        self.assertIsNone(result['groups']['all']['days7'])
        self.assertFalse(result['complete_recent30'])
        self.assertIsNotNone(result['baseline'])


class MarketAndIssueTests(unittest.TestCase):
    def test_timestamp_delta_excludes_unavailable_or_decreasing_observations(self):
        older = snap(COLLECTION_DAY, views=100)
        current = snap(END, views=128)
        future = snap(offset(END, 1), views=200)
        self.assertEqual(interval_change([older, current, future], CID, END), 28)
        self.assertIsNone(interval_change([{**older, 'collected_at': COLLECTION_DAY + 'T05:00:00+09:00'}, current], CID, END))
        self.assertEqual(interval_change([older, {**current, 'views': 100}], CID, END), 0)
        self.assertIsNone(interval_change([older, {**current, 'views': 99}], CID, END))
        self.assertIsNone(interval_change([older, {**current, 'views': None}], CID, END))

    def test_hhi_equal_market_monopoly_and_missing_observation(self):
        self.assertEqual(hhi([1] * 100), 100)
        self.assertEqual(hhi([100, 0, 0]), 10000)
        self.assertIsNone(hhi([0, 0]))
        self.assertIsNone(hhi([100, None]))
        rows = [
            {'included': True, 'channel_id': str(i), 'political_orientation': 'unclassified',
             'total_views': 100, 'views7': 0, 'views24h': 20, 'views30': None}
            for i in range(100)
        ]
        result = market(rows, [])
        self.assertEqual(result['views24h'], 2000)
        self.assertEqual(result['views7'], 0)
        self.assertIsNone(result['views30'])
        self.assertEqual(result['group_shares']['unclassified']['total_views'], 100)
        self.assertIsNone(market(rows[:-1], [])['views24h'])

    def test_momentum_preserves_missing_news_and_observes_peak_only_to_date(self):
        rows = [{
            'channel_id': CID, 'subscribers': 200, 'total_views': 200, 'video_count': 4,
            'news': {'days7': 1, 'outlets30': 1},
        }]
        old = offset(END, -8)
        articles = [article(date=END)]
        enrich_rows(rows, [snap(old, subs=100), snap(END, subs=200)], articles, [], END)
        first, latest = rows[0]['momentum_history']
        self.assertIsNone(first['news7'])
        self.assertEqual(first['observed_peak'], 100)
        self.assertEqual(latest['observed_peak'], 200)
        self.assertEqual(latest['news30'], 1)
        self.assertEqual(rows[0]['average_video_views'], 50)

    def test_relation_matches_closed_calendar_articles_in_cohort(self):
        source = article('recorded', COLLECTION_DAY, channel_ids=['0'], title='비상계엄과 탄핵')
        unrelated = article('not-in-scope', COLLECTION_DAY, channel_ids=['0'])
        rows = [
            {'included': True, 'channel_id': str(i), 'channel_name': str(i),
             'political_orientation': 'unclassified', 'views30': 5 * i, 'subscribers': i + 100}
            for i in range(100)
        ]
        comparable = {str(i): ['recorded'] if i == 0 else [] for i in range(100)}
        volume = {'complete_recent30': False, 'comparison_article_ids': comparable}
        self.assertFalse(relations(rows, volume, [], [], END)['enabled'])
        volume['complete_recent30'] = True
        result = relations(rows, volume, [source, unrelated], [], END)
        self.assertTrue(result['enabled'])
        self.assertEqual(result['period']['end'], COLLECTION_DAY)
        point = result['points'][0]
        self.assertEqual(point['y'], 1)
        self.assertEqual(result['details'][0]['topics'], ['비상계엄', '탄핵'])
        self.assertIsNone(result['details'][0]['citations_per_million_views30'])
        self.assertIsNone(pearson([(1, 3), (1, 8), (1, 10)]))

    def test_surge_uses_only_closed_windows_and_matching_collection_scope(self):
        prior = [
            article(f'prior{i}', offset(END, -8 - i), title='사법 개혁', press_id=f'outlet{i}')
            for i in range(3)
        ]
        current = [
            article(f'current{i}', COLLECTION_DAY, title='사법개혁', press_id=f'outlet{i % 3}',
                    channel_ids=[CID, 'other'])
            for i in range(6)
        ]
        today = [article('today', END, title='사법개혁')]
        rows = prior + current + today
        volume = {'complete_recent14': True, 'comparison_14_article_ids': [a['id'] for a in prior + current]}
        hit = next(r for r in issues(rows, [], END, volume) if r['keyword'] == '사법개혁')
        self.assertEqual(hit['today_articles'], 1)
        self.assertEqual(hit['closed_articles7'], 6)
        self.assertEqual(hit['prior7'], 3)
        self.assertTrue(hit['surge'])
        volume['comparison_14_article_ids'].remove(current[0]['id'])
        self.assertFalse(issues(rows, [], END, volume)[0]['surge'])


if __name__ == '__main__':
    unittest.main()
