from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET

from pipeline.quote_pages import prepare_quote_pages, write_quote_pages


CID = 'UC' + 'b' * 22
SITE = 'https://politube.databrew.co.kr/'
FIRST = datetime.fromisoformat('2026-11-01T22:00:00+09:00')


def fixture():
    articles = {}
    for index, offset in enumerate([0, 24, 72, 168, 169]):
        name = '가상 언론 A' if index < 3 else '가상 언론 B'
        articles[str(index)] = {
            'id': str(index), 'verification_status': 'verified', 'source_name': name,
            'source_url': f'https://example.org/{index}', 'published': (FIRST + timedelta(hours=offset)).isoformat(),
            'channel_ids': [CID], 'title': '가상 기사',
            'reporting_type': 'syndicated', 'reporting_type_verified': index == 3,
        }
    quote = {
        'quote_id': 'literal-1', 'speaker_name': '가상 진행자', 'channel_id': CID,
        'topic': '가상 주제 & 비교', 'quote_text': '이 발언은 <가상 자료> 비교 인용입니다',
        'verification_status': 'verified', 'spoken_at': '2026-11-01', 'spoken_date_verified': True,
        'spoken_time_precision': 'date', 'published_at': FIRST.isoformat(),
        'source_name': '가상 언론 A', 'source_url': 'https://example.org/0', 'related_articles': list(articles),
        'evidence_excerpt': '이 필드는 공개 페이지에 포함하지 않는다.',
    }
    payload = {
        'built_at': (FIRST + timedelta(hours=200)).isoformat(), 'quotes': [quote],
        'channels': [{'channel_id': CID, 'included': True, 'channel_name': '가상 채널',
                      'channel_url': f'https://www.youtube.com/channel/{CID}', 'subscribers': 100}],
        'articles': list(articles.values()),
    }
    return payload, articles


class QuotePageTests(unittest.TestCase):
    def test_windows_use_inclusive_boundaries_and_distinct_outlets(self):
        payload, articles = fixture()
        prepare_quote_pages(payload, articles)
        quote = payload['quotes'][0]
        diff = quote['diffusion']
        self.assertEqual([row['articles'] for row in diff['windows']], [2, 3, 4])
        self.assertEqual(diff['first_published_at'], FIRST.isoformat())
        self.assertEqual(diff['articles'], 5)
        self.assertEqual(diff['outlets'], 2)
        self.assertEqual(diff['cumulative'][-1], {'hours': 169, 'articles': 5})
        self.assertEqual(diff['reporting_types'], {'syndicated': 1, 'independent': 0, 'unknown': 4})

    def test_unverified_and_duplicate_article_urls_do_not_increase_diffusion(self):
        payload, articles = fixture()
        articles['4']['verification_status'] = 'pending'
        articles['3']['source_url'] = 'https://example.org/2#copy'
        prepare_quote_pages(payload, articles)
        self.assertEqual(payload['quotes'][0]['diffusion']['articles'], 3)
        self.assertEqual(payload['quotes'][0]['diffusion']['outlets'], 1)

    def test_pending_quotes_and_same_source_duplicate_create_no_extra_pages(self):
        payload, articles = fixture()
        duplicate = deepcopy(payload['quotes'][0])
        duplicate['quote_id'] = 'literal-2'
        pending = dict(duplicate, quote_id='literal-3', verification_status='pending')
        payload['quotes'].extend([duplicate, pending])
        index = prepare_quote_pages(payload, articles)
        self.assertEqual(len(index['quotes']), 1)
        self.assertEqual(len(index['people']), 1)
        self.assertEqual(duplicate['page_path'], payload['quotes'][0]['page_path'])
        self.assertNotIn('page_path', pending)

    def test_pages_rss_sitemap_and_stale_removal(self):
        payload, articles = fixture()
        index = prepare_quote_pages(payload, articles)
        with TemporaryDirectory() as temporary:
            target = Path(temporary)
            counts = write_quote_pages(target, payload, index, SITE)
            quote = payload['quotes'][0]
            quote_file = target / quote['page_path'].strip('/') / 'index.html'
            markup = quote_file.read_text(encoding='utf-8')
            self.assertEqual(counts, {'channels': 1, 'people': 1, 'quotes': 1})
            self.assertIn('수집 범위 내 최초 보도', markup)
            self.assertIn('이 발언은 &lt;가상 자료&gt; 비교 인용입니다', markup)
            self.assertNotIn(quote['evidence_excerpt'], markup)
            self.assertIn('rel="canonical" href="' + SITE.rstrip('/') + quote['page_path'], markup)
            feed = ET.parse(target / 'rss.xml')
            self.assertEqual(feed.findtext('channel/item/link'), SITE.rstrip('/') + quote['page_path'])
            sitemap = ET.parse(target / 'sitemap.xml')
            urls = {entry.text for entry in sitemap.findall('.//{http://www.sitemaps.org/schemas/sitemap/0.9}loc')}
            self.assertEqual(len(urls), 4)
            self.assertTrue(all('?' not in link for link in urls))
            payload['quotes'] = []
            write_quote_pages(target, payload, prepare_quote_pages(payload, articles), SITE)
            self.assertFalse(quote_file.exists())
            self.assertEqual(ET.parse(target / 'rss.xml').findall('channel/item'), [])

    def test_missing_speech_date_never_substitutes_report_date(self):
        payload, articles = fixture()
        payload['quotes'][0]['spoken_date_verified'] = False
        index = prepare_quote_pages(payload, articles)
        self.assertIsNone(payload['quotes'][0]['spoken_day'])
        with TemporaryDirectory() as temporary:
            target = Path(temporary)
            write_quote_pages(target, payload, index, SITE)
            file = target / payload['quotes'][0]['person_path'].strip('/') / 'index.html'
            self.assertIn('확인된 발언일 없음', file.read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
