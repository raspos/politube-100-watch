"""Optional browser integration checks. Test fixtures are intercepted in memory only."""
import copy
import os
import functools
import http.server
import json
import mimetypes
import threading
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET
from playwright.sync_api import expect, sync_playwright

ROOT=Path(__file__).resolve().parents[1]
SITE=ROOT/('site' if os.getenv('POLITUBE_QA_SOURCE') else 'dist')
FIXTURE_DIR=ROOT/'dist'
public_data=json.loads((FIXTURE_DIR/'data/dashboard.json').read_text(encoding='utf-8'))

class Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self,*args):pass
    def translate_path(self,path):
        candidate=Path(super().translate_path(path))
        return str(candidate if candidate.exists() else FIXTURE_DIR/candidate.relative_to(SITE))

server=http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Handler,directory=str(SITE)))
threading.Thread(target=server.serve_forever,daemon=True).start()
base=f'http://127.0.0.1:{server.server_port}'
out=ROOT/'.cache/qa/screenshots';out.mkdir(parents=True,exist_ok=True)
checks=[]
with sync_playwright() as p:
    browser=p.chromium.launch(channel='chrome',headless=True)
    context=browser.new_context(viewport={'width':1440,'height':1000},device_scale_factor=1)
    context.route('https://countapi.mileshilliard.com/**',lambda route:route.fulfill(json={'value':0}))
    page=context.new_page();errors=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    page.goto(base);page.wait_for_selector('#nav a')
    assert page.locator('.kpis .kpi').count()==6
    assert 'N/A' in page.locator('.kpis').inner_text()
    assert page.locator('#registered').inner_text()=='100'
    has_volume_baseline=bool(public_data.get('news_volume',{}).get('baseline'))
    assert page.locator('th:has([data-sort])').count()==(28 if has_volume_baseline else 27)
    page.screenshot(path=str(out/'desktop.png'),full_page=True)
    for screen in ['channels','trends','money','media','quotes','events','impact','issues','overview']:
        page.locator(f'#nav a[href="#{screen}"]').click()
        page.wait_for_timeout(80)
        assert page.locator(f'#nav a[href="#{screen}"]').get_attribute('aria-current')=='page'
        assert page.locator('#content').inner_text()
        checks.append('navigation:'+screen)
    for label in ['7D','90D','1Y','ALL','30D']:
        page.get_by_role('button',name=label,exact=True).click()
        assert page.get_by_role('button',name=label,exact=True).get_attribute('aria-pressed')=='true'
    page.get_by_role('button',name='산식·출처 보기').click()
    page.get_by_role('button',name='47개 매체 목록').click()
    assert page.locator('#outlets span').count()==47
    checks.append('periods,methods,47-outlet-list')
    mobile=context.new_page()
    mobile.set_viewport_size({'width':390,'height':844})
    mobile.goto(base);mobile.wait_for_selector('#nav a')
    assert mobile.locator('.kpis').bounding_box()['y']<220
    assert mobile.locator('.kpis').bounding_box()['y']+mobile.locator('.kpis').bounding_box()['height']<500
    assert mobile.evaluate('document.documentElement.scrollWidth<=window.innerWidth')
    mobile.screenshot(path=str(out/'mobile.png'),full_page=True)
    checks.append('mobile:390px,no-overflow,kpis-first-screen')
    for width in [320,375,768,1440,1920]:
        mobile.set_viewport_size({'width':width,'height':900})
        mobile.wait_for_timeout(120)
        assert mobile.evaluate('document.documentElement.scrollWidth<=window.innerWidth'),width
        checks.append('responsive:'+str(width))
    # Synthetic API response, never written into dist, data or public screenshots.
    fixture=copy.deepcopy(public_data)
    fixture['as_of']='2026-12-06'
    fixture['youtube_as_of']='2026-12-05'
    fixture['channels']=[]
    fixture['overview']['coverage']['subscribers']=2
    for idx,(name,subs,group) in enumerate([('가상 채널 A',100,'unclassified'),('가상 채널 B',300,'progressive'),('가상 채널 C',None,'conservative')]):
        cid='UC'+str(idx)*22
        fixture['channels'].append({'channel_id':cid,'channel_name':name,'host_names':['가상 진행자 '+str(idx)],'aliases':[],
          'included':True,'channel_url':'https://youtube.com/channel/'+cid,'political_orientation':group,'classification_sources':[],
          'subscribers':subs,'delta7':None,'delta30':None,'peak':None,'drawdown':None,'views30':1000000,'views_growth':None,
          'direct_citation_articles30':3,
          'superchat30':None,'news30':None,'nmi':None,'quotes30':None,'history':[], 'observed_peak':subs,
          'views7':idx*100, 'momentum_history':[{'views7':idx*30},{'views7':idx*100}]})
    test=context.new_page()
    test.route('**/data/dashboard.json',lambda route:route.fulfill(json=fixture))
    test.goto(base+'/#channels');test.wait_for_selector('tbody tr')
    assert test.locator('tbody tr').count()==3
    assert test.locator('tbody tr').first.inner_text().find('가상 채널 B')>=0
    test.locator('#channel-search').fill('가상 채널 A');assert test.locator('tbody tr').count()==1
    test.locator('tbody a[href^="?channel="]').click();test.wait_for_selector('.detail-title h2')
    assert test.locator('.detail-title h2').inner_text()=='가상 채널 A'
    assert 'YouTube 기준 2026-12-05' in test.locator('#kpis').inner_text()
    assert test.locator('.stat-row').filter(has_text='조회수 100만 회당 직접 인용').locator('b').inner_text()=='N/A'
    test.goto(base+'/#channels');test.wait_for_selector('tbody tr')
    assert test.locator('tbody tr').count()==3
    test.locator('[data-sort="views7"]').press('Enter')
    assert test.locator('tbody tr').first.inner_text().find('가상 채널 C')>=0
    assert test.locator('th:has([data-sort="views7"])').get_attribute('aria-sort')=='descending'
    assert test.locator('tbody .spark[aria-label^="7일 조회수"]').count()==3
    assert test.locator('[data-sort="views7"]').evaluate('(el)=>el===document.activeElement')
    checks.append('synthetic:momentum-order,sparkline,keyboard')
    test.get_by_role('button',name='보수',exact=False).first.click()
    assert '가상 채널 C' in test.locator('tbody').inner_text()
    checks.append('synthetic:sort,search,detail,orientation-filter')
    page.goto(base+'/#media');page.wait_for_selector('.stat-row')
    assert '뉴스언급 현황' in page.locator('#content').inner_text()
    if 'news_volume' in public_data:
        assert page.get_by_role('heading',name='수집 뉴스언급량 지수 1.0').count()==1
    page.locator('#content details summary').filter(has_text='정식 NMI').click()
    assert 'NMI가 아닙니다' in page.locator('#content').inner_text()
    page.goto(base+'/#quotes');page.locator('[data-quick="all"]').click()
    page.wait_for_selector('.quote-item')
    assert page.locator('.quote-item').count()>=3
    page.locator('#quote-query').fill('차분하게 기다려달라')
    assert page.locator('.quote-item').count()==1
    checks.append('real:news-counts,verified-quote-search')

    # Freeze the visit just after midnight KST. Previous-day reports remain in
    # the rolling 24-hour window, while today's reports enter both windows.
    test.clock.set_fixed_time(datetime.fromisoformat('2026-12-06T00:30:00+09:00'))
    case_channel=fixture['channels'][0]['channel_id']
    common_quote={'channel_id':case_channel,'source_name':'가상 매체','spoken_at':None,'topic':'가상 주제'}
    fixture['quotes']=[
        {**common_quote,'speaker_name':'가상 진행자','speaker_role':'host','quote_text':'오늘의 확인된 발언',
         'published_at':'2026-12-06T00:10:00+09:00','source_url':'https://example.org/today',
         'spoken_at':'2026-12-04','spoken_date_verified':True,'spoken_time_precision':'date',
         'related_articles':['a'],'outlet_count':1},
        {**common_quote,'speaker_name':'가상 출연자','speaker_role':'guest','quote_text':'어제의 확인된 발언',
         'published_at':'2026-12-04T12:00:00+09:00','latest_published_at':'2026-12-05T23:00:00+09:00',
         'source_url':'https://example.org/yesterday','related_articles':['b','c'],'outlet_count':2,
         'reporting_sources':[{'source_name':'두 번째 매체','source_url':'https://example.org/second','published_at':'2026-12-05T23:00:00+09:00'}]},
        {**common_quote,'speaker_name':'가상 진행자','speaker_role':'host','quote_text':'과거의 확인된 발언',
         'published_at':'2026-12-01T12:00:00+09:00','source_url':'https://example.org/prior',
         'related_articles':['d','e','f'],'outlet_count':1},
    ]
    test.goto(base+'/#overview')
    test.reload()
    test.wait_for_selector('.today-quotes .quote-item')
    assert test.locator('.today-quotes .quote-item').count()==1
    test.locator('#today-quote-archive').click()
    assert test.locator('[data-quick="today"]').get_attribute('aria-pressed')=='true'
    assert test.locator('#quote-results .quote-item').count()==1
    test.locator('#nav a[href="#overview"]').click()
    test.locator('[data-today="24"]').press('Enter')
    assert test.locator('.today-quotes .quote-item').count()==2
    test.locator('[data-today="7"]').click()
    assert test.locator('.today-quotes .quote-item').count()==3
    test.locator('.today-quotes a[href="#quotes"]').click()
    assert test.locator('.quote-day').count()==3
    assert '가상 진행자' in test.locator('#quote-results .byline').first.inner_text()
    test.locator('#quote-sort').select_option('articles')
    assert '과거의' in test.locator('#quote-results blockquote').first.inner_text()
    test.locator('#quote-sort').select_option('outlets')
    result=test.locator('#quote-results .quote-item').first
    assert '가상 출연자' in result.inner_text()
    result.locator('summary').click()
    assert result.locator('a[href="https://example.org/second"]').is_visible()
    test.locator('#quote-speaker').select_option('가상 진행자')
    assert test.locator('#quote-results .quote-item').count()==2
    test.locator('#quote-from').fill('2026-12-06')
    assert test.locator('#quote-results .quote-item').count()==1
    checks.append('synthetic:today,24h,7d,timeline,sort,reports,person,date')
    test.locator('#quote-reset').click()
    test.locator('#quote-outlet').select_option('두 번째 매체')
    assert test.locator('#quote-results .quote-item').count()==1
    test.locator('#quote-from').fill('2026-12-06')
    assert test.locator('#quote-results .quote-item').count()==0
    test.locator('#quote-reset').click()
    test.locator('#quote-spokenFrom').fill('2026-12-04')
    assert test.locator('#quote-results .quote-item').count()==1
    assert '오늘의' in test.locator('#quote-results blockquote').inner_text()
    checks.append('synthetic:outlet-at-report-date,verified-spoken-date')

    fixture['news']={'days7':12,'groups':{'progressive':{'days7':5},
                       'conservative':{'days7':0},'unclassified':{'days7':None}}}
    fixture['news_volume']={'baseline':None,'baseline_days':0,
                            'selection':'공식 채널명 확인 표본',
                            'latest_sample':{'date':'2026-12-05','collection_ok':True,
                                             'candidates':4,'verified':3,'resolved':3,'pending':1}}
    test.goto(base+'/#media')
    test.reload()
    test.wait_for_selector('.volume-grid')
    assert test.locator('.volume-grid b').all_text_contents()==['12건','5건','0건','N/A']
    assert '검증 3건 / 후보 4건 · 대기 1건' in test.locator('#content').inner_text()
    test.locator('.volume-method summary').click()
    assert '공식 채널명 확인 표본' in test.locator('.volume-method').inner_text()
    checks.append('synthetic:news-counts-before-index,scope,zero-and-missing')

    fixture['series']=[]
    origin=date(2026,9,1)
    for n in range((date(2026,12,6)-origin).days+1):
        current=origin+timedelta(days=n)
        fixture['series'].append({'date':current.isoformat(),'views':10,
                                  'progressive':3,'conservative':None if current==date(2026,10,1) else 2,
                                  'unclassified':5})
    test.goto(base+'/#trends')
    test.reload()
    test.wait_for_selector('#trend-metric')
    test.locator('[data-period="90"]').click()
    test.locator('[data-frequency="monthly"]').click()
    expect(test.locator('.full-chart circle')).to_have_count(3)
    assert test.locator('.full-chart polyline').count()==1
    assert '2026-10 · 전체: 310 회' in test.locator('.full-chart circle title').all_text_contents()
    group_chart=test.locator('.charts .chart-wrap')
    assert group_chart.locator('circle').count()==8
    assert group_chart.locator('polyline').count()==2
    checks.append('synthetic:monthly-complete-totals-and-group-gaps')

    fixture['relations']={'enabled':False,'sample_size':0,'points':[]}
    test.goto(base+'/#impact')
    test.reload()
    assert '확보 대기' in test.locator('#content .flat-empty').inner_text()
    assert test.locator('.scatter').count()==0
    fixture['relations']={
        'enabled':True,'sample_size':100,'views_news_r':0.41,'subscribers_news_r':-0.23,
        'period':{'start':'2026-11-06','end':'2026-12-05'},
        'points':[{'x':1000000,'y':0,'size':100,'name':'가상 채널 A','orientation':'unclassified'}],
        'details':[{'channel_id':case_channel,'name':'가상 채널 A','news30':0,'news_per_million_views30':0,
                    'citations_per_million_views30':0,'news_outlets30':0,'topics':[]}],
    }
    test.reload()
    test.wait_for_selector('.scatter')
    assert test.locator('.scatter circle').count()==1
    assert test.locator('.plain-table tbody tr td').first.inner_text()=='0'
    assert '-0.23' in test.locator('#content').inner_text()
    checks.append('synthetic:impact-coverage,scatter,zero')

    # Exercise the site under its canonical hostname without contacting it or
    # the analytics provider. Every analytics request is inspected in memory.
    def production_route(route):
        url=urlsplit(route.request.url)
        if url.path=='/data/dashboard.json':
            return route.fulfill(json=fixture)
        filename=url.path.lstrip('/') or 'index.html'
        target=SITE/filename
        if target.is_file():
            return route.fulfill(path=str(target),content_type=mimetypes.guess_type(filename)[0])
        return route.fulfill(status=404)

    analytic_context=browser.new_context()
    analytic_requests=[]
    def analytics_route(route):
        analytic_requests.append(route.request)
        route.fulfill(json={'value':0})
    analytic_context.route('https://politube.databrew.co.kr/**',production_route)
    analytic_context.route('https://countapi.mileshilliard.com/**',analytics_route)
    analytic_context.add_init_script("if (!localStorage.getItem('databrew_politube_last_day')) localStorage.setItem('databrew_politube_last_day','2026-12-05')")
    live=analytic_context.new_page()
    live.clock.set_fixed_time(datetime.fromisoformat('2026-12-06T00:30:00+09:00'))
    live.goto('https://politube.databrew.co.kr/')
    live.wait_for_selector('[data-sort="views7"]')
    live.locator('[data-sort="views7"]').click()
    live.locator('[data-period="7"]').click()
    live.locator('#nav a[href="#quotes"]').click()
    live.locator('#quote-query').fill('private-search-keyword')
    live.wait_for_timeout(800)
    live.locator('#quote-query').fill('')
    live.evaluate("document.addEventListener('click', e => { if (e.target.closest('[data-article-original]')) e.preventDefault() })")
    live.locator('[data-article-original]').first.click()
    live.goto('https://politube.databrew.co.kr/?channel='+case_channel)
    live.evaluate("document.addEventListener('click', e => { if (e.target.closest('[data-youtube-channel]')) e.preventDefault() })")
    live.locator('[data-youtube-channel]').click()
    live.wait_for_timeout(150)
    event_prefix='/api/v1/hit/databrew_ev_politube_'
    events={urlsplit(request.url).path.removeprefix(event_prefix) for request in analytic_requests
            if urlsplit(request.url).path.startswith(event_prefix)}
    assert events=={'channel_detail','quote_search','article_original','youtube_channel','period_filter','table_sort','browser_day','return_browser_day'},events
    for request in analytic_requests:
        parsed=urlsplit(request.url)
        assert not parsed.query and not parsed.fragment and not request.post_data
        assert case_channel not in request.url and 'private-search-keyword' not in request.url
        assert not request.all_headers().get('referer') and not request.all_headers().get('cookie')
    assert live.evaluate("localStorage.getItem('databrew_politube_last_day')")=='2026-12-06'
    # One browser-day across repeat visits on the same Seoul date.
    assert sum(request.url.endswith(event_prefix+'browser_day') for request in analytic_requests)==1
    analytic_context.close()
    for preference in ["Object.defineProperty(navigator,'doNotTrack',{value:'1'})",
                       "Object.defineProperty(navigator,'globalPrivacyControl',{value:true})"]:
        private=browser.new_context()
        private.route('https://politube.databrew.co.kr/**',production_route)
        private.route('https://countapi.mileshilliard.com/**',analytics_route)
        private.add_init_script(preference)
        count=len(analytic_requests)
        private_page=private.new_page()
        private_page.goto('https://politube.databrew.co.kr/?channel='+case_channel)
        private_page.wait_for_selector('.detail-title')
        assert private_page.evaluate("window.DatabrewAnalytics.track('channel_detail')") is False
        assert len(analytic_requests)==count
        private.close()
    checks.append('synthetic:aggregate-events,revisit-KST,no-identifiers,DNT,GPC')

    if public_data.get('quote_tracker') and public_data['quote_tracker']['people']:
        featured=next(quote for quote in public_data['quotes'] if quote.get('page_path'))
        channel=next(channel for channel in public_data['channels'] if channel['channel_id']==featured['channel_id'])
        quote_path=featured['page_path']
        # Indexable content and source links must remain available with JS off.
        static_context=browser.new_context(java_script_enabled=False,viewport={'width':390,'height':844})
        reader=static_context.new_page()
        reader.goto(base+quote_path)
        assert reader.locator('blockquote').inner_text()=='“'+featured['quote_text']+'”'
        assert reader.locator('link[rel=canonical]').get_attribute('href').endswith(quote_path)
        assert reader.locator('meta[property="og:url"]').get_attribute('content').endswith(quote_path)
        assert reader.locator('svg[aria-label*="누적 기사"]').count()==1
        assert reader.locator('.diffusion-reports tbody tr').count()==featured['diffusion']['articles']
        assert '수집 범위 내 최초 보도' in reader.locator('main').inner_text()
        reader.goto(base+featured['person_path'])
        assert featured['speaker_name'] in reader.locator('h1').inner_text()
        assert reader.locator('a[href="'+quote_path+'"]').count()>=1
        reader.goto(base+channel['page_path'])
        assert reader.locator('h1').inner_text()==channel['channel_name']
        assert reader.locator('a[href="'+quote_path+'"]').count()>=1
        static_context.close()
        checks.append('static:quote,person,channel,no-js,canonical,og,timeline')

        feed=ET.parse(FIXTURE_DIR/'rss.xml')
        sitemap=ET.parse(FIXTURE_DIR/'sitemap.xml')
        indexed=[loc.text for loc in sitemap.findall('.//{http://www.sitemaps.org/schemas/sitemap/0.9}loc')]
        assert len(indexed)==len(set(indexed)) and all('?' not in url for url in indexed)
        for item in feed.findall('channel/item'):
            assert item.findtext('link') in indexed
        checks.append('static:rss-canonical,sitemap-no-duplicates')

        page.goto(base+'/?channel='+channel['channel_id'])
        page.wait_for_url(base+channel['page_path'])
        page.wait_for_selector('.detail-title h1')
        assert page.locator('.detail-title h1').inner_text()==channel['channel_name']
        assert page.locator('.chart-wrap').count()>=2
        mobile.goto(base+quote_path)
        mobile.set_viewport_size({'width':320,'height':844})
        assert mobile.evaluate('document.documentElement.scrollWidth<=window.innerWidth')
        checks.append('static:legacy-redirect,interactive-channel,mobile-diffusion')
    page.emulate_media(color_scheme='dark');page.goto(base);page.wait_for_selector('#nav a')
    assert page.evaluate('getComputedStyle(document.body).backgroundColor')=='rgb(25, 36, 42)'
    assert page.locator('th:has([data-sort])').first.evaluate('(el)=>getComputedStyle(el).backgroundColor')=='rgb(18, 25, 30)'
    assert page.locator('.table-scroll:has([data-sort]) tbody td:nth-child(2)').first.evaluate('(el)=>getComputedStyle(el).backgroundColor')=='rgb(25, 36, 42)'
    page.screenshot(path=str(out/'dark.png'),full_page=True)
    checks.append('dark-mode:tokens,no-script-error')
    assert not errors,errors
    browser.close()
server.shutdown()
(ROOT/os.getenv('POLITUBE_QA_REPORT','docs/browser-result.json')).write_text(json.dumps({'passed':len(checks),'checks':checks,'page_errors':errors},ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'passed':len(checks),'page_errors':errors},ensure_ascii=False))
