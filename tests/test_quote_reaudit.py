import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from pipeline.common import load,save
from tools.apply_quote_reaudit import apply


class QuoteReauditTests(unittest.TestCase):
    def test_retraction_keeps_audit_metadata_without_active_quote_text(self):
        with TemporaryDirectory() as temp:
            data=Path(temp)
            quote_file=data/'review/quotes.json'
            quote={'quote_id':'a','evidence_article_id':'article','quote_text':'별도 형식으로 발표된 문구'}
            save(quote_file,[quote])
            digest=hashlib.sha256(quote['quote_text'].encode()).hexdigest()
            audit={'quotes':[{'quote_id':'a','article_id':'article','literal_sha256':digest,
                              'status':'wrong_venue_or_requote'}]}
            self.assertEqual(apply(audit,data),(0,1))
            self.assertEqual(load(quote_file),[])
            [row]=load(data/'review/phase5_published_quote_audit.json')['quotes']
            self.assertEqual(row['publication_decision'],'withdraw')
            self.assertNotIn('quote_text',row)

    def test_partial_audit_does_not_change_publication(self):
        with TemporaryDirectory() as temp:
            data=Path(temp)
            quote_file=data/'review/quotes.json'
            quote={'quote_id':'one','evidence_article_id':'article','quote_text':'원문 문구'}
            save(quote_file,[quote])
            with self.assertRaisesRegex(ValueError,'cover each'):
                apply({'quotes':[]},data)
            self.assertEqual(load(quote_file),[quote])
