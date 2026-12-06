import unittest

from pipeline.metrics import channel_metrics, change, headline_observation_date, overview
from pipeline.phase3_metrics import enrich_rows


def sample(cid, date, subs=100, views=1000):
    return {
        'channel_id': cid,
        'date': date,
        'collected_at': date + 'T09:00:00+09:00',
        'source_url': 'https://www.youtube.com/channel/' + cid,
        'subscribers': subs,
        'views': views,
        'videos': 10,
    }


class ObservationRolloverTests(unittest.TestCase):
    def test_partial_rollover_keeps_last_common_observation(self):
        rows = [
            sample('a', '2026-12-06'), sample('b', '2026-12-06'),
            sample('a', '2026-12-07'), sample('a', '2026-12-08'), sample('b', '2026-12-08'),
        ]
        self.assertEqual(headline_observation_date(rows, ['a', 'b'], '2026-12-07'), '2026-12-06')
        self.assertEqual(headline_observation_date(rows, ['a', 'b'], '2026-12-08'), '2026-12-08')

    def test_initial_partial_observation_and_hidden_subscribers(self):
        rows = [sample('a', '2026-12-07', subs=None)]
        self.assertEqual(headline_observation_date(rows, ['a', 'b'], '2026-12-07'), '2026-12-07')
        self.assertIsNone(headline_observation_date(rows, ['a', 'b'], '2026-12-06'))
        missing = {**rows[0], 'views': None, 'videos': None}
        self.assertIsNone(headline_observation_date([missing], ['a'], '2026-12-07'))

    def test_headline_periods_keep_source_date_and_news_keeps_today(self):
        today, observed = '2026-12-07', '2026-12-06'
        rows = [
            sample('a', '2026-11-06', 80, 500), sample('a', '2026-11-29', 90, 800),
            sample('a', '2026-12-05', 95, 980), sample('a', observed, 100, 1000),
        ]
        article = {
            'id': 'today', 'published': today + 'T00:02:00+09:00', 'press_id': 'yna',
            'channel_ids': ['a'], 'verification_status': 'verified',
        }
        end = headline_observation_date(rows, ['a'], today)
        channel = channel_metrics({'channel_id': 'a', 'included': True}, rows, [article], [],
                                  [], {}, None, today, True, youtube_date=end)
        channel.update(total_views=1000, video_count=10, news={'days7': 1, 'outlets30': 1})
        enrich_rows([channel], rows, [article], [], today, youtube_date=end)
        summary = overview([channel], rows, [article], [], {}, None, today, True, youtube_date=end)
        self.assertEqual(channel['subscribers'], 100)
        self.assertEqual(channel['collected_at'][:10], observed)
        self.assertEqual(channel['delta7'], 10)
        self.assertEqual(channel['views7'], 200)
        self.assertEqual(channel['views24h'], 20)
        self.assertEqual(channel['news30'], 1)
        self.assertEqual(summary['subscriber_change'], 25)
        self.assertEqual(summary['views30'], 500)
        self.assertIsNone(change(rows, 'a', today, 1, 'views'))
        self.assertIsNone(channel['momentum_history'][-1]['views24h'])
