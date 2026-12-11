import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from pipeline.ai_quotes import article_fingerprint
from pipeline.common import digest, load, save
from pipeline.review_promotions import apply


ARTICLE_ID='1'*24
CHANNEL={'channel_id':'channel','channel_name':'가상 현장방송','aliases':['가상 현장방송'],'host_names':['김진행']}
QUOTE='공개 토론에서 예산의 근거를 설명하겠습니다'
BODY=f'이출연은 가상 현장방송에 출연해 “{QUOTE}”라고 말했다.'


class PromotionReviewTest(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.source=self.root/'private'
        article={'id':ARTICLE_ID,'source_name':'가상 매체','source_url':'https://example.com/1',
                 'published':'2026-12-05T10:00:00+09:00','title':'인터뷰','summary':'',
                 'verification_status':'pending','channel_ids':[]}
        self.literal_hash=digest(QUOTE)
        self.cache_path=self.root/'processed/ai_quote_cache.json'
        save(self.root/'raw/articles.json',[article])
        save(self.cache_path,{ARTICLE_ID:{'article_fingerprint':article_fingerprint(article),
             'pending_promotion_hashes':[self.literal_hash],'reviewed_candidate_hashes':[self.literal_hash],
             'original_body_sha256':hashlib.sha256(BODY.encode()).hexdigest()}})
        save(self.source/(ARTICLE_ID+'.json'),{'source_url':article['source_url'],'body':BODY})
        self.decision={'article_id':ARTICLE_ID,'candidate_hash':self.literal_hash,'action':'approve',
             'speaker_name':'이출연','speaker_role':'guest','channel_id':'channel','reason':'본인의 방송 출연 인용',
             'evidence_excerpt':BODY,'venue_evidence':BODY,'topic':'예산 토론'}

    def review(self, row):
        return apply([row],self.source,'test/source-review',self.root,[CHANNEL])

    def test_promotion_persists_short_quote_without_review_context(self):
        self.assertEqual(self.review(self.decision),(1,0))
        [quote]=load(self.root/'review/quotes.json')
        self.assertEqual(quote['quote_text'],QUOTE)
        self.assertEqual(quote['speaker_role'],'guest')
        self.assertNotIn('evidence_excerpt',quote)
        cache=load(self.cache_path)[ARTICLE_ID]
        self.assertEqual(cache['pending_promotion_hashes'],[])
        self.assertEqual(cache['reviewed_candidate_hashes'],[self.literal_hash])
        self.assertEqual(self.review(self.decision),(0,0))

    def test_changed_body_cannot_release_a_previously_held_quote(self):
        path=self.source/(ARTICLE_ID+'.json')
        packet=load(path)
        packet['body']+=' 수정문'
        save(path,packet)
        with self.assertRaisesRegex(ValueError,'previously checked original'):
            self.review(self.decision)
        self.assertIsNone(load(self.root/'review/quotes.json'))
        self.assertEqual(load(self.cache_path)[ARTICLE_ID]['pending_promotion_hashes'],[self.literal_hash])

    def test_revised_source_can_receive_a_new_editorial_verdict(self):
        exclusion={**self.decision,'action':'archive_only'}
        self.assertEqual(self.review(exclusion),(0,1))
        self.assertEqual(self.review(exclusion),(0,0))
        path=self.source/(ARTICLE_ID+'.json')
        packet=load(path)
        packet['body']+=' 매체가 후속 설명을 보완했다.'
        save(path,packet)
        cache=load(self.cache_path)
        cache[ARTICLE_ID].update(original_body_sha256=hashlib.sha256(packet['body'].encode()).hexdigest(),
                                 pending_promotion_hashes=[self.literal_hash])
        save(self.cache_path,cache)
        with self.assertRaisesRegex(ValueError,'previously checked original'):
            self.review({**exclusion,'original_body_sha256':hashlib.sha256(BODY.encode()).hexdigest()})
        self.assertEqual(self.review(self.decision),(1,0))
        self.assertEqual(self.review(self.decision),(0,0))
        self.assertEqual([row['decision'] for row in load(self.root/'review/quote_promotion_reviews.json')],
                         ['archive_only','approve'])

    def test_additional_context_cannot_replace_original_evidence(self):
        with self.assertRaisesRegex(ValueError,'attribution or venue'):
            self.review({**self.decision,'venue_evidence':'이출연은 가상 현장방송에 출연했다.'})
        self.assertIsNone(load(self.root/'review/quotes.json'))

    def test_operator_mode_requires_explicit_broadcast_context_and_no_relay(self):
        save(self.root/'config.json',{'quote_publication_mode':'operator_review'})
        with self.assertRaisesRegex(ValueError,'explicit broadcast'):
            self.review(self.decision)
        qualified={**self.decision,'medium':'tracked_broadcast','direct':True,'relay':False,'context_proof':BODY}
        self.assertEqual(self.review(qualified),(1,0))
