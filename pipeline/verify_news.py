"""Conservative original-body relevance review. Never infer a speaker from a channel."""
from __future__ import annotations
import json
import re
from html.parser import HTMLParser
from .common import DATA, channels, load, now, day, save, safe_url, status
from .collect_news import upstream, verified_outlet
from .news_volume_scope import SELECTION_ID

BODY = re.compile(
    r'(?:^|[\s_-])(?:article[-_]?(?:body|text|txt|content)|news[-_]?(?:body|text|content)'
    r'|article-view-content-div|newsct_article|article-end-body|cmadcontent|jose_news_view)(?:$|[\s_-])',
    re.I,
)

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
    from bs4 import BeautifulSoup
    soup=BeautifulSoup(html,'html.parser')
    # Prefer a publisher's explicit article body; the outer article can contain ads
    # and recommended stories. JSON-LD is handled below for compatible publishers.
    for node in soup(['script','style','nav','aside','header','footer']):
        if node.name!='script' or node.get('type')!='application/ld+json':node.decompose()
    for node in list(soup.find_all(True)):
        if node.attrs is not None and re.search(r'(?:^|[\s_-])(?:related|recommend\w*|popular|ranking|advert\w*|ad|best|copyright|reporter)(?:$|[\s_-])',str(node.get('id',''))+' '+' '.join(node.get('class',[])),re.I):node.decompose()
    explicit=[n for n in soup.find_all(True) if BODY.search(str(n.get('id',''))+' '+' '.join(n.get('class',[])))]
    if explicit:
        text=max((n.get_text(' ',strip=True) for n in explicit),key=len)
        if len(text)>=100:return text,'explicit_article_body_v2'
    parser=BodyParser();parser.feed(str(soup))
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
    ambiguous={'백브리핑','기운내자','아고라','새날'}
    def matches(term):
        term=re.sub(r'\s+','',term).casefold()
        if term not in compact:return False
        if term in ambiguous:return bool(re.search(r'(?:유튜브|유튜버|채널)[^。.!?]{0,35}'+re.escape(term)+r'|'+re.escape(term)+r'[^。.!?]{0,25}(?:유튜브|채널|백광현)',compact))
        return len(term)>=4
    return [c['channel_id'] for c in master if c.get('included') and any(matches(t) for t in [c['channel_name'],*c['aliases']])]

def search_literal_channel_ids(article, master):
    # Never make a name appear by joining the end of a title to a summary.
    return set(literal_channel_ids(article.get('title') or '', master)) | set(
        literal_channel_ids(article.get('summary') or '', master)
    )


def run(limit=20, volume_ids=()):
    import requests
    from .ai_quotes import fetch_body
    records=load(DATA/'raw/articles.json',[]); master=channels();matcher=upstream().PressMatcher()
    rank = {aid: pos for pos, aid in reversed(list(enumerate(volume_ids)))}
    queue = sorted(records, key=lambda article: rank.get(article['id'], len(volume_ids)))
    fetched=0;verified=0;failed=0;unavailable=0
    for article in queue:
        if fetched>=limit:break
        index_review = article['id'] in rank
        previous = article.get('volume_original_review', {}) if index_review else article.get('original_review', {})
        if index_review and previous.get('method') == SELECTION_ID and previous.get('state') in ('verified','no_match'):
            continue
        if not index_review and (article.get('verification_status')!='pending' or article.get('dup_of')):
            continue
        if not safe_url(article.get('source_url')) or day(previous.get('checked_at')) == day(now()):
            continue
        # Fetch only where a non-ambiguous channel term was already observed.
        source=verified_outlet(article['source_url'],matcher)
        if not source or source['id']!=article.get('press_id'):
            continue
        if not index_review and not search_literal_channel_ids(article, master):
            continue
        fetched+=1
        stamp = now()
        article['original_review']={'checked_at':stamp,'state':'not_verified'}
        if index_review:
            article['volume_original_review'] = {'checked_at': stamp, 'method': SELECTION_ID, 'state': 'unavailable'}
        try:
            source_body=fetch_body(article)
            if not source_body:
                unavailable+=1
                continue
            body=source_body['body']
            ids=literal_channel_ids(body,master)
            if index_review:
                article['volume_original_review'].update(
                    state='verified' if ids else 'no_match',
                    channel_ids=ids,
                    original_body_sha256=source_body['sha256'],
                )
            if not ids:continue
            if article.get('verification_status')!='verified':
                article.update(verification_status='verified',reviewed_by='pipeline/original-body-channel-literal-v2',reviewed_at=stamp,review_method=source_body['method'],
                               original_body_sha256=source_body['sha256'],mention_kind='channel_name',review_note='기사 본문에서 공식 채널명·검토된 별칭 직접 대조')
            article['channel_ids'] = sorted(set(article.get('channel_ids', [])) | set(ids))
            article['original_review']['state']='verified'
            verified+=1
        except requests.RequestException:failed+=1
    save(DATA/'raw/articles.json',records)
    save(DATA/'processed/news_verification.json',{'checked_at':now(),'requests':fetched,'verified_articles':verified,'network_errors':failed,'body_unavailable':unavailable,'method':'original-body-channel-literal-v2','quotes_auto_published':0})
    state = 'partial' if failed or unavailable else 'ok'
    status('news_review',state,f'원문 요청 {fetched}건 · 관련성 확인 {verified}건 · 통신 오류 {failed}건 · 본문 미확보 {unavailable}건',calls=fetched)
    return fetched,verified
