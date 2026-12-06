"""Optional browser integration checks. Test fixtures are intercepted in memory only."""
import copy
import os
import functools
import http.server
import json
import threading
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]
class Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self,*args):pass
server=http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Handler,directory=str(ROOT/'dist')))
threading.Thread(target=server.serve_forever,daemon=True).start()
base=f'http://127.0.0.1:{server.server_port}'
out=ROOT/'.cache/qa/screenshots';out.mkdir(parents=True,exist_ok=True)
checks=[]
with sync_playwright() as p:
    browser=p.chromium.launch(channel='chrome',headless=True)
    context=browser.new_context(viewport={'width':1440,'height':1000},device_scale_factor=1)
    page=context.new_page();errors=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    page.goto(base);page.wait_for_selector('#nav a')
    assert page.locator('.kpis .kpi').count()==6
    assert 'N/A' in page.locator('.kpis').inner_text()
    assert page.locator('#registered').inner_text()=='100'
    assert page.locator('th').count()==17
    page.screenshot(path=str(out/'desktop.png'),full_page=True)
    for screen in ['channels','trends','money','media','quotes','events','overview']:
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
    fixture=json.loads((ROOT/'dist/data/dashboard.json').read_text(encoding='utf-8'))
    fixture['channels']=[]
    fixture['overview']['coverage']['subscribers']=2
    for idx,(name,subs,group) in enumerate([('가상 채널 A',100,'unclassified'),('가상 채널 B',300,'progressive'),('가상 채널 C',None,'conservative')]):
        cid='UC'+str(idx)*22
        fixture['channels'].append({'channel_id':cid,'channel_name':name,'host_names':['가상 진행자 '+str(idx)],'aliases':[],
          'included':True,'channel_url':'https://youtube.com/channel/'+cid,'political_orientation':group,'classification_sources':[],
          'subscribers':subs,'delta7':None,'delta30':None,'peak':None,'drawdown':None,'views30':None,'views_growth':None,
          'superchat30':None,'news30':None,'nmi':None,'quotes30':None,'history':[], 'observed_peak':subs})
    test=context.new_page()
    test.route('**/data/dashboard.json',lambda route:route.fulfill(json=fixture))
    test.goto(base+'/#channels');test.wait_for_selector('tbody tr')
    assert test.locator('tbody tr').count()==3
    assert test.locator('tbody tr').first.inner_text().find('가상 채널 B')>=0
    test.locator('#channel-search').fill('가상 채널 A');assert test.locator('tbody tr').count()==1
    test.locator('tbody a[href^="?channel="]').click();test.wait_for_selector('.detail-title h2')
    assert test.locator('.detail-title h2').inner_text()=='가상 채널 A'
    test.goto(base+'/#channels');test.wait_for_selector('tbody tr')
    test.get_by_role('button',name='보수',exact=False).first.click()
    assert '가상 채널 C' in test.locator('tbody').inner_text()
    checks.append('synthetic:sort,search,detail,orientation-filter')
    page.goto(base+'/#media');page.wait_for_selector('.stat-row')
    assert '뉴스언급 현황' in page.locator('#content').inner_text()
    page.locator('details summary').click()
    assert 'NMI가 아닙니다' in page.locator('#content').inner_text()
    page.goto(base+'/#quotes');page.wait_for_selector('.quote-item')
    assert page.locator('.quote-item').count()>=3
    page.locator('#quote-query').fill('차분하게 기다려달라')
    assert page.locator('.quote-item').count()==1
    checks.append('real:news-counts,verified-quote-search')
    page.emulate_media(color_scheme='dark');page.goto(base);page.wait_for_selector('#nav a')
    assert page.evaluate('getComputedStyle(document.body).backgroundColor')=='rgb(25, 36, 42)'
    assert page.locator('th').first.evaluate('(el)=>getComputedStyle(el).backgroundColor')=='rgb(18, 25, 30)'
    assert page.locator('tbody td:nth-child(2)').first.evaluate('(el)=>getComputedStyle(el).backgroundColor')=='rgb(25, 36, 42)'
    page.screenshot(path=str(out/'dark.png'),full_page=True)
    checks.append('dark-mode:tokens,no-script-error')
    assert not errors,errors
    browser.close()
server.shutdown()
(ROOT/'docs/browser-result.json').write_text(json.dumps({'passed':len(checks),'checks':checks,'page_errors':errors},ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'passed':len(checks),'page_errors':errors},ensure_ascii=False))
