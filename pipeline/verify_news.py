"""Conservative original-body relevance review. Never infer a speaker from a channel."""
from __future__ import annotations
import hashlib
import json
import re
from html.parser import HTMLParser
from .common import DATA, channels, load, now, day, save, safe_url, status
from .collect_news import upstream, verified_outlet

BODY = re.compile(r'(?:^|[\s_-])(?:article[-_]?(?:body|text|txt|content)|news[-_]?(?:body|text|content)|article-view-content-div|newsct_article)(?:$|[\s_-])', re.I)

class BodyParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack=[]; self.chunks=[]; self.json_chunks=[]; self.capture_json=False
    def handle_starttag(self, tag, attrs):
        attrs=dict(attrs)
        if tag in ['br','img','hr','meta','link','input','source','wbr']:return
        capture=tag=='article' or bool(BODY.search(attrs.get('id','')+' '+attrs.get('class','')))
        suppressed=tag in ['script','style','nav','aside','header','footer'] or bool(re.search(r'(?:^|[\s_-])(?:related|recommend\w*|popular|ranking|pick)(?:$|[\s_-])', attrs.get('id','')+' '+attrs.get('class',''), re.I))
        parent=self.stack[-1] if self.stack else (False,False,'')
        self.stack.append((capture or parent[0],suppressed or parent[1],tag))
        if tag=='script' and attrs.get('type')=='application/ld+json':self.capture_json=True
    def handle_endtag(self, tag):
        if tag=='script':self.capture_json=False
        for n in range(len(self.stack)-1,-1,-1):
            if self.stack[n][2]==tag:
                self.stack=self.stack[:n];break
    def handle_data(self, text):
        if self.capture_json:self.json_chunks.append(text)
        if self.stack and self.stack[-1][0] and not self.stack[-1][1]:self.chunks.append(text)

def original_body(html):
    parser=BodyParser();parser.feed(html)
    def bodies(value):
        if isinstance(value,dict):
            if isinstance(value.get('articleBody'),str):yield value['articleBody']
            for child in value.values():yield from bodies(child)
        elif isinstance(value,list):
            for child in value:yield from bodies(child)
    for chunk in parser.json_chunks:
        try:
            text=' '.join(bodies(json.loads(chunk)))
            if len(text)>=100:return text,'jsonld_article_body'
        except (ValueError,TypeError):pass
    text=' '.join(parser.chunks)
    return (text,'semantic_article_body') if len(text)>=100 else ('',None)

def literal_channel_ids(body, master):
    compact=re.sub(r'\s+','',body).casefold()
    return [c['channel_id'] for c in master if c.get('included') and any(len(term)>=4 and re.sub(r'\s+','',term).casefold() in compact for term in [c['channel_name'],*c['aliases']])]

def run(limit=20):
    import requests
    records=load(DATA/'raw/articles.json',[]); master=channels();matcher=upstream().PressMatcher()
    fetched=0;verified=0;failed=0
    for article in records:
        if fetched>=limit:break
        if article.get('verification_status')!='pending' or article.get('dup_of') or not safe_url(article.get('source_url')):continue
        if article.get('original_review',{}).get('checked_at') and day(article['original_review']['checked_at']) == day(now()):continue
        # Fetch only where a non-ambiguous channel term was already observed.
        source=verified_outlet(article['source_url'],matcher)
        if not source or source['id']!=article.get('press_id') or not literal_channel_ids(article.get('title','')+' '+article.get('summary',''),master):continue
        fetched+=1
        article['original_review']={'checked_at':now(),'state':'not_verified'}
        try:
            response=requests.get(article['source_url'],timeout=15)
            outlet=verified_outlet(response.url,matcher)
            if response.status_code!=200 or not safe_url(response.url) or not outlet or outlet['id']!=article['press_id']:continue
            body,method=original_body(response.text)
            ids=literal_channel_ids(body,master)
            if not ids:continue
            article.update(channel_ids=ids,verification_status='verified',reviewed_by='pipeline/original-body-channel-literal-v1',reviewed_at=now(),review_method=method,
                           original_body_sha256=hashlib.sha256(body.encode()).hexdigest(),mention_kind='channel_name',review_note='기사 본문에서 공식 채널명/검토된 별칭 직접 대조; 발언자 검증과 별개')
            article['original_review']['state']='verified'
            verified+=1
        except requests.RequestException:failed+=1
    save(DATA/'raw/articles.json',records)
    save(DATA/'processed/news_verification.json',{'checked_at':now(),'requests':fetched,'verified_articles':verified,'network_errors':failed,'method':'original-body-channel-literal-v1','quotes_auto_published':0})
    status('news_review','ok' if not failed else 'partial',f'원문 요청 {fetched}건 · 관련성 확인 {verified}건 · 통신 오류 {failed}건',calls=fetched)
    return fetched,verified
