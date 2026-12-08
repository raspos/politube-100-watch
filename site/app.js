import {marketPanel,volumePanel,issuePanel,relationScreen} from './phase3.js';
import {diffusionPanel,newsHealth,weeklyPanel} from './phase4.js';
import {num,compact,finite,drawChart,monthlyViews,spark} from './charts.js';
const $=s=>document.querySelector(s);
const staticChannel = $('#content')?.dataset.channelPage;
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const url=u=>{try{const x=new URL(u);return x.protocol==='https:'?esc(x.href):'#'}catch{return '#'}};
const orientation={progressive:'진보',conservative:'보수',unclassified:'분류 유보'};
const seoulDay = new Intl.DateTimeFormat('en-CA', {timeZone:'Asia/Seoul', year:'numeric', month:'2-digit', day:'2-digit'});
const nav=[['overview','OVERVIEW','전체 현황'],['channels','CHANNELS','채널'],['trends','TRENDS','시계열'],['money','MONEY','슈퍼챗'],['media','MEDIA','뉴스'],['quotes','QUOTES','발언'],['events','EVENTS','이벤트'],['impact','IMPACT','언론 관계'],['issues','ISSUES','키워드']];
let data, screen='overview',period='30',group='all',search='',sortKey='subscribers',sortAsc=false,metric='subscribers',eventLines=true,frequency='daily';
const quoteDefaults = {query:'',speaker:'',channel:'',topic:'',orientation:'all',outlet:'',from:'',to:'',spokenFrom:'',spokenTo:'',quick:'7',sort:'latest'};
let quote = {...quoteDefaults};
let quoteTrackTimer;
const charts=[];
function dateOffset(date,n){const d=new Date(date+'T12:00:00+09:00');d.setUTCDate(d.getUTCDate()+n);return seoulDay.format(d)}
const dateLabel=v=>v?new Date(v).toLocaleString('ko-KR',{timeZone:'Asia/Seoul',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false}):'N/A';
const delta=v=>finite(v)?`${v>0?'+':''}${num(v,1)}%`:'N/A';
const deltaClass=v=>!finite(v)||v===0?'':v>0?'up':'down';
const signed=v=>finite(v)?`${v>0?'+':''}${num(v)}`:'N/A';
const quantity=(v,u,d=0)=>finite(v)?num(v,d)+u:'N/A';
const included=()=>data.channels.filter(c=>c.included);
const channelHref=(id, channel=data.channels.find(item=>item.channel_id===id)) => channel?.page_path ?? `${staticChannel ? '/' : ''}?channel=${encodeURIComponent(id)}`;
function kpi(label,value,unit,change,sub='직전 기간 대비'){return `<div class="kpi"><div class="kpi-label">${label}</div><div class="kpi-value">${compact(value)}${finite(value)?`<small>${unit}</small>`:''}</div><div class="kpi-change ${deltaClass(change)}">${change===undefined?'':delta(change)} <span>${sub}</span></div></div>`}
function head(){const o=data.overview;const snapshotLabel=data.youtube_as_of&&data.youtube_as_of!==data.as_of?`YouTube 기준 ${esc(data.youtube_as_of)}`:'채널별 API 원수치 합계';$('#kpis').innerHTML=kpi('전체 구독자 합계',o.subscribers,'명',o.subscriber_change)+kpi('누적 조회수 합계',o.total_views,'회',undefined,snapshotLabel)+kpi('최근 30일 조회수',o.views30,'회',o.views_change)+kpi('최신 영상 수집 표본',data.videos?.length,'개',undefined,'채널별 최대 50개')+kpi('최근 30일 뉴스언급',data.news?.days30,'건',data.news?.change30,'검토된 검색 표본')+kpi('최근 7일 주요 발언',o.quotes7,'건',undefined,'원문 검증 완료');
$('#registered').textContent=o.channels;$('#coverage').textContent=o.channels?num(o.coverage.subscribers/o.channels*100,1)+'%':'N/A';$('#updated').textContent=`최근 수집 ${dateLabel(data.last_data_at)} · KST`;
const s=$('#collection-state');const states=Object.values(data.status);const problems=states.some(x=>['failed','partial','empty'].includes(x.state));s.textContent=problems?'일부 수집 지연':!o.channels?'채널 마스터 입력 대기':o.coverage.subscribers===o.channels?'일별 수집':'YouTube API 연결 대기';s.classList.toggle('ok',!!o.channels&&!problems&&o.coverage.subscribers===o.channels);
$('#build-date').textContent='빌드 '+dateLabel(data.built_at);$('#baseline-note').textContent=data.baseline?`기준 기간 ${data.baseline.start} — ${data.baseline.end} = 100`:'기준 기간 미설정 · 2025년 연속성 검증 대기';$('#outlets').innerHTML=data.outlets.map(o=>`<span>${esc(o.name)}</span>`).join('');}
function renderNav() {
  const tabs = $('#nav');
  const focused = tabs.contains(document.activeElement);
  const scrollLeft = tabs.scrollLeft;
  tabs.innerHTML = nav.map(([id, label, ko]) => `<a href="#${id}" ${id===screen ? 'aria-current="page"' : ''}>${label}<small>${ko}</small></a>`).join('');
  tabs.scrollLeft = scrollLeft;
  if (focused) tabs.querySelector('[aria-current="page"]').focus({preventScroll:true});
}
function range(){return {start:period==='all'?'2024-01-01':dateOffset(data.as_of,1-Number(period)),end:data.as_of}}
function periodControl(){return `<div class="segmented" aria-label="그래프 기간">${[['7','7D'],['30','30D'],['90','90D'],['365','1Y'],['all','ALL']].map(([v,l])=>`<button data-period="${v}" aria-pressed="${period===v}">${l}</button>`).join('')}</div>`}
function toolbar(){return `<div class="toolbar"><div class="toolbar-left"><span class="meta">기준 ${esc(data.as_of)} · KST</span>${periodControl()}</div><div class="toolbar-right"><label class="meta"><input type="checkbox" id="event-lines" ${eventLines?'checked':''}> 정치 이벤트</label><span class="meta">직전 기간 대비 <span class="up">+ 상승</span> / <span class="down">− 하락</span></span></div></div>`}
function chart(title,kind,unit,options={}){const id='chart-'+charts.length;charts.push({id,kind,unit,...options});return `<section class="chart-panel"><div class="section-title"><h2>${title}</h2><span class="unit">${unit}</span></div><div class="chart-wrap" id="${id}"></div><div class="legend">${options.groups?Object.entries(orientation).map(([k,l])=>`<span class="${k}"><i></i>${l} ${included().filter(c=>c.political_orientation===k).length}개</span>`).join(''):'<span><i></i>전체</span>'}</div></section>`}
function renderCharts() {
  for (const chart of charts) {
    const keys = chart.groups ? Object.keys(orientation) : ['total'];
    const daily = chart.groups ? data.series : (chart.history ?? data.series).map(row => ({
      date:row.date, total:row[chart.kind],
    }));
    const monthly = screen === 'trends' && frequency === 'monthly' && chart.kind === 'views';
    const empty = chart.kind === 'nmi' ? '전체 기사량·기준 기간 검증 대기'
      : chart.kind === 'superchat' ? '이용 권한이 확인된 자료 대기'
      : monthly ? '월 전체 일간 조회수 관측 대기' : '수집된 시계열 없음';
    drawChart($('#' + chart.id), monthly ? monthlyViews(daily, keys) : daily, keys, data.events, {
      ...range(), unit:chart.unit, eventLines, monthly,
      labels:chart.groups ? orientation : {total:'전체'}, empty,
    });
  }
}
const columns=[["rank", "순위"], ["channel_name", "채널명"], ["host_names", "주요 진행자"], ["political_orientation", "정치 성향"], ["subscribers", "API 구독자"], ["selection_subscribers", "선정 구독자¹"], ["total_views", "누적 조회수"], ["video_count", "영상 수"], ["views24h", "24시간 조회수 +"], ["views7", "7일 조회수 +"], ["views30", "30일 조회수 +"], ["delta7", "7일 구독자 ±"], ["delta30", "30일 구독자 ±"], ["observed_peak", "관측 최고 구독자"], ["observed_drawdown", "관측 최고 대비 %"], ["news7", "7일 뉴스"], ["news30", "30일 뉴스"], ["verified_quotes", "검증 발언"], ["average_video_views", "영상당 평균 조회수"], ["total_views_per_subscriber", "구독자 대비 누적 조회수"], ["news_volume_index7", "언급량 지수1.0"], ["peak", "역대 최고¹"], ["drawdown", "역대 최고 대비 %"], ["views_growth", "조회수 증감 %"], ["superchat30", "30일 슈퍼챗"], ["nmi", "정식 NMI"], ["quotes30", "30일 발언"], ["trend", "선택 지표 추이"]];
const momentumKeys = new Set(['views24h','views7','views30','delta7','delta30','observed_peak','observed_drawdown','news7','news30','verified_quotes']);
function selectedSpark(channel) {
  const selected = ({rank:'subscribers', total_views:'views', trend:'delta30'})[sortKey] ?? sortKey;
  if (!momentumKeys.has(selected) && !['subscribers','views'].includes(selected)) return 'N/A';
  const history = (momentumKeys.has(selected) ? channel.momentum_history : channel.history) ?? [];
  const label = selected === 'views' ? '누적 조회수' : columns.find(([id]) => id === selected)?.[1];
  return spark(history.slice(-90).map(point => point[selected] ?? null), label + ' 추이');
}
function channelTable(limit=null){const shownColumns=data.news_volume?.baseline?columns:columns.filter(([key])=>key!=='news_volume_index7');const base=included();const counts=Object.fromEntries(Object.keys(orientation).map(k=>[k,base.filter(c=>c.political_orientation===k).length]));let rows=base.filter(c=>(group==='all'||c.political_orientation===group)&&[c.channel_name,...c.host_names,...c.aliases].join(' ').toLowerCase().includes(search.toLowerCase()));const value=(c,k)=>k==='host_names'?c.host_names.join(','):k==='trend'?c.delta30:c[k];const effective=sortKey==='rank'?'subscribers':sortKey==='trend'?'delta30':sortKey;
rows.sort((a,b)=>{const av=value(a,effective),bv=value(b,effective);if(av==null&&bv==null)return a.channel_name.localeCompare(b.channel_name,'ko');if(av==null)return 1;if(bv==null)return -1;return (typeof av==='number'?av-bv:String(av).localeCompare(String(bv),'ko'))*(sortAsc?1:-1)});
const ranked=[...base].filter(c=>finite(c[effective])).sort((a,b)=>(a[effective]-b[effective])*(sortAsc?1:-1));const rank=c=>!finite(c[effective])?'—':ranked.findIndex(r=>r[effective]===c[effective])+1;
const total=rows.length;if(limit)rows=rows.slice(0,limit);
return `<div class="table-tools"><div class="filter-set" aria-label="정치 성향 필터">${[['all','전체',base.length],...Object.entries(orientation).map(([k,l])=>[k,l,counts[k]])].map(([k,l,n])=>`<button data-group="${k}" aria-pressed="${group===k}">${l}<b>${n}</b></button>`).join('')}</div><input type="search" id="channel-search" aria-label="채널·진행자 검색" placeholder="채널·진행자 검색" value="${esc(search)}"></div><div class="table-scroll" tabindex="0" aria-label="채널 현황 가로 스크롤"><table><thead><tr>${shownColumns.map(([k,l])=>`<th scope="col" aria-sort="${sortKey===k?(sortAsc?'ascending':'descending'):'none'}"><button data-sort="${k}">${l}${sortKey===k?(sortAsc?' ↑':' ↓'):''}</button></th>`).join('')}</tr></thead><tbody>${rows.length?rows.map(c=>`<tr>${shownColumns.map(([k])=>`<td>${k==='rank'?rank(c):k==='channel_name'?`<a href="${esc(channelHref(c.channel_id,c))}">${esc(c.channel_name)}</a>`:k==='host_names'?esc(c.host_names.join(' · '))||'N/A':k==='political_orientation'?`<span class="orientation ${c.political_orientation}">${orientation[c.political_orientation]}</span>`:k==='selection_subscribers'?`<a href="${url(c.selection_source_url)}" target="_blank" rel="noopener">${num(c[k])}</a>`:k==='trend'?selectedSpark(c):['observed_drawdown','drawdown','views_growth'].includes(k)?delta(c[k]):['delta7','delta30'].includes(k)?signed(c[k]):num(c[k],['average_video_views','total_views_per_subscriber','news_volume_index7'].includes(k)?1:0)}</td>`).join('')}</tr>`).join(''):`<tr class="empty-row"><td colspan="${shownColumns.length}"><div class="empty-table-message">${base.length?'검색 조건에 맞는 채널 없음':'검토할 채널 마스터가 아직 등록되지 않았습니다.'}<small>${base.length?'검색어 또는 성향 필터를 변경하세요.':'등록 0 / 목표 100 · 검증된 수치 입력 전 N/A'}</small></div></td></tr>`}</tbody></table></div><p class="table-note">${total}개 채널${limit&&total>limit?` 중 상위 ${limit}개 표시`:''} · 단위: 명 / 회 / 원 / 건 · N/A: 미확보·기간 부족 · 현재 정렬: ${columns.find(c=>c[0]===sortKey)?.[1]} · 숫자 컬럼 선택 시 해당 통계 순위<br>¹ 역대 최고는 외부 검증 자료만 표시. 정렬한 지표의 최근 최대 90개 관측을 마지막 열에 표시. 24시간은 관측 간격 ±3시간 이내.<br>¹ 선정 구독자: 2026-12-06 외부 공개 순위의 반올림 관측값 · YouTube API 실측·증감 통계와 별도</p>`}
function eventList(compactMode=false){return `<div class="event-list ${compactMode?'event-compact':''}">${data.events.map(e=>`<div class="event"><time datetime="${e.date}">${e.date.replaceAll('-','.')}</time><span>${esc(e.label)}</span><a href="${url(e.source_url)}" target="_blank" rel="noopener">${esc(e.source_name)} 원문</a></div>`).join('')}</div>`}
function stats(items){return items.map(([l,v])=>`<div class="stat-row"><span>${l}</span><b>${v}</b></div>`).join('')}
function overview(){return toolbar()+todayQuotes()+marketPanel(data)+weeklyPanel(data, data.weekly?.market?.daily_views?.length ? chart('일간 조회수 증가','views','회',{history:data.weekly.market.daily_views}) : '')+issuePanel(data)+`<div class="charts">${chart('일간 뉴스언급 · 검토된 기사','news','건')}${`<section class="chart-panel"><div class="section-title"><h2>관측 채널 구성</h2><span class="unit">개</span></div>${stats(Object.entries(orientation).map(([g,l])=>[l,num(included().filter(c=>c.political_orientation===g).length)]))}${stats([['공식 채널 신원 대조',included().length+' / 100'],['진보 구독자 합계',num(data.groups?.progressive?.subscribers)+'명'],['보수 구독자 합계',num(data.groups?.conservative?.subscribers)+'명'],['분류 유보 구독자 합계',num(data.groups?.unclassified?.subscribers)+'명'],['YouTube API 실측',data.overview.coverage.subscribers+' / '+included().length]])}<p class="table-note">¹ 이슈타운·lazytube 공개 관측값. 구독자 중복 포함. API 실측·증감과 별도 집계.</p></section>`}</div><section class="section"><div class="section-title"><h2>채널 현황</h2><a class="meta" href="#channels">전체 채널</a></div>${channelTable(10)}</section>${data.series.some(r=>finite(r.views)||finite(r.superchat))?`<div class="mini-charts">${chart('일간 조회수','views','회')}${chart('슈퍼챗 후원금','superchat','원')}${chart('뉴스언급지수','nmi','기준=100')}</div>`:'<p class="table-note">조회수 증감·슈퍼챗 시계열: 관측 기간·자료 확보 후 표시</p>'}<section class="section"><div class="section-title"><h2>정치 이벤트</h2><a class="meta" href="#events">전체 일정</a></div>${eventList(true)}</section>`}
function channelsScreen(){const excluded=data.channels.filter(c=>!c.included);return `<section class="section"><div class="section-title"><h2>채널 현황</h2><span class="meta">등록 ${included().length}</span></div>${channelTable()}${excluded.length?`<details class="section"><summary>본 집계 제외 ${excluded.length}개</summary>${excluded.map(c=>`<p><a href="${esc(channelHref(c.channel_id,c))}">${esc(c.channel_name)}</a> · ${esc(c.channel_type)} · ${esc(c.active_status)}</p>`).join('')}</details>`:''}</section>`}
function trends(){return toolbar()+`<div class="table-tools"><select id="trend-metric" aria-label="시계열 지표">${[['subscribers','API 구독자'],['total_views','누적 조회수'],['views','일간 조회수'],['superchat','슈퍼챗'],['news','뉴스언급 기사'],['nmi','뉴스언급지수']].map(([v,l])=>`<option value="${v}" ${v===metric?'selected':''}>${l}</option>`).join('')}</select><div class="segmented" aria-label="집계 단위"><button data-frequency="daily" aria-pressed="${frequency==='daily'}">일간</button><button data-frequency="monthly" aria-pressed="${frequency==='monthly'}">월간 조회수</button></div></div><div class="full-chart">${chart(({subscribers:'전체 구독자 추이',total_views:'누적 조회수 합계',views:frequency==='monthly'?'월간 조회수':'일간 조회수',superchat:'슈퍼챗 추이',news:'뉴스언급 기사 추이',nmi:'뉴스언급지수 추이'})[metric],metric,({subscribers:'명',total_views:'회',views:'회',superchat:'원',news:'건',nmi:'기준=100'})[metric])}</div><div class="charts">${chart(frequency==='monthly'?'진보·보수·분류 유보 월간 조회수':'진보·보수·분류 유보 일간 조회수','views','회',{groups:true})}<section class="chart-panel"><div class="section-title"><h2>누적 조회수 집중도</h2></div>${stats([['상위 5개 채널 비중',delta(data.overview.total_views_top5_share).replace('+','')],['상위 10개 채널 비중',delta(data.overview.total_views_top10_share).replace('+','')],['구독자 증가 채널',num(data.overview.growing)+'개'],['구독자 감소 채널',num(data.overview.declining)+'개'],['구독자 증감 관측 표본',included().filter(c=>finite(c.delta30)).length+' / '+included().length]])}<p class="table-note">그룹별 채널 수와 결측값이 합계 비교에 영향을 줍니다.</p></section></div>`}
function money(){const rows=included().filter(c=>finite(c.superchat30));return toolbar()+`<div class="money-kpis">${kpi('최근 30일 슈퍼챗',data.overview.superchat30,'원',data.overview.superchat_change)}${kpi('집계 가능한 채널',rows.length,'개',null,'표본 '+included().length+'개')}${kpi('조회수 100만 회당 슈퍼챗',data.overview.views30&&finite(data.overview.superchat30)?data.overview.superchat30/data.overview.views30*1e6:null,'원',null)}</div><div class="full-chart">${chart('슈퍼챗 후원금 추이','superchat','원')}</div><section class="section"><div class="section-title"><h2>채널별 슈퍼챗</h2><span class="meta">KRW · 수수료·세전 여부는 원자료 기준</span></div>${channelTable()}<p class="table-note">슈퍼챗은 채널의 전체 유튜브 수익 또는 순수익과 다릅니다. 플레이보드 자료는 재이용 권한 확인 후 연결합니다.</p></section>`}
function media(){const n=data.news||{};return toolbar()+volumePanel(data)+diffusionPanel(data,dateLabel)+`<div class="charts">${chart('일간 뉴스언급 · 검토된 기사','news','건')}<section class="chart-panel"><div class="section-title"><h2>뉴스언급 현황</h2></div>${stats([['오늘',num(n.daily)+'건'],['최근 7일',num(n.days7)+'건'],['최근 30일',num(n.days30)+'건'],['직전 30일 대비',delta(n.change30)],['언급 언론사 · 최근 30일',num(n.outlets30)+' / 47개'],['직접 발언 인용 기사 · 최근 30일',num(n.direct_citations30)+'건']])}<p class="table-note">키워드 검색 후 관련성을 검토한 기사 표본. 미수집·검토 대기 기사는 제외합니다. 동일 범위의 직전 기간이 확보되기 전 증감률은 N/A.</p></section></div><div class="split section"><section><div class="section-title"><h2>그룹별 뉴스언급 · 최근 30일</h2></div>${stats(Object.entries(orientation).map(([g,l])=>[l,num(n.groups?.[g]?.days30)+'건']))}<p class="table-note">분류 유보는 전체에 포함하며 진보·보수 합계에서 제외. 여러 그룹을 다룬 기사는 각 그룹에 포함됩니다.</p></section><section><div class="section-title"><h2>채널별 언급 점유율 · 최근 30일</h2></div>${stats(included().filter(c=>finite(c.news_share30)).sort((a,b)=>b.news_share30-a.news_share30).slice(0,10).map(c=>[esc(c.channel_name),num(c.news30)+'건 · '+num(c.news_share30,1)+'%']))}<p class="table-note">전체 관련 고유 기사 대비 채널 언급 기사 비중. 복수 채널 기사로 합계는 100%를 넘을 수 있습니다.</p></section></div><section class="section"><div class="section-title"><h2>최근 관련 뉴스</h2><span class="meta">검증 ${data.articles.length}건 · 검토 대기 ${data.pending_articles}건</span></div>${newsList(data.articles)}</section><details class="section"><summary>정식 NMI · 수집 범위</summary>${stats([['뉴스언급지수',num(data.overview.nmi)],['전체 기사량 분모',data.news_complete?'확보':'N/A'],['기준 기간',data.baseline?esc(data.baseline.start)+' — '+esc(data.baseline.end):'미설정'],['수집 기준',esc(n.coverage?.method||'키워드 검색')]])}<p class="table-note">전체 기사량·동일 수집 범위·연속성·기준 기간 검증 후 산출합니다. 현재 건수는 정식 NMI가 아닙니다.</p></details>${newsHealth(data)}<section class="section"><div class="section-title"><h2>수집 상태</h2></div>${collectionStatus()}</section>`}
function newsList(rows){return rows.length?rows.slice(0,30).map(a=>`<article class="quote-item"><a data-article-original href="${url(a.source_url)}" target="_blank" rel="noopener">${esc(a.title)}</a><p class="meta">${esc(a.source_name)} · 보도 ${dateLabel(a.published)}${a.dup_of?' · 중복 식별':''}</p></article>`).join(''):'<div class="flat-empty">공개 가능한 검증 기사 없음</div>'}
function collectionStatus(){return ['youtube','news','news_review','ai_quotes','quotes'].map(k=>{const s=data.status[k];return `<div class="status-row"><span>${{youtube:'YouTube API',news:'뉴스 API · 47개 매체',news_review:'기사 원문 대조',ai_quotes:'AI 발언 검증',quotes:'발언 추출'}[k]}</span><span>${esc(s?.message||'연결 대기')}</span><time>${dateLabel(s?.checked_at)}</time></div>`}).join('')}
const latestReport = item => Date.parse(item.latest_published_at || item.published_at);
const articleCount = item => item.diffusion?.articles ?? item.related_articles?.length ?? 0;
const outletCount = item => item.outlet_count ?? 1;
function filteredQuotes(filters = quote) {
  const now = Date.now();
  const today = seoulDay.format(now);
  const start = filters.quick === 'today' ? today : filters.quick === '7' ? dateOffset(today, -6) : filters.from;
  const query = filters.query.trim().toLowerCase();
  const channels = new Map(data.channels.map(channel => [channel.channel_id, channel]));
  const seen = new Set();
  return data.quotes.filter(item => {
    const stamp = latestReport(item);
    if (!finite(stamp) || stamp > now) return false;
    const channel = channels.get(item.channel_id);
    const searchable = [item.quote_text, item.context_summary, item.topic, item.speaker_name, channel?.channel_name, ...(channel?.aliases ?? [])].join(' ').toLowerCase();
    const spoken = item.spoken_day || (item.spoken_date_verified ? item.spoken_at?.slice(0,10) : null);
    const reports = item.reporting_sources?.length ? item.reporting_sources : [{source_name:item.source_name,published_at:item.latest_published_at || item.published_at}];
    const matchesReport = reports.some(report => {
      const published = Date.parse(report.published_at);
      if (!finite(published) || published > now) return false;
      const day = seoulDay.format(published);
      return (!filters.outlet || (report.press_id || report.source_name) === filters.outlet)
        && (!start || day >= start) && (!filters.to || day <= filters.to)
        && (filters.quick !== '24' || published >= now - 86400000);
    });
    const match = (!query || searchable.includes(query))
      && (!filters.speaker || item.speaker_name === filters.speaker)
      && (!filters.channel || item.channel_id === filters.channel)
      && (!filters.topic || item.topic === filters.topic)
      && (filters.orientation === 'all' || channel?.political_orientation === filters.orientation)
      && (!filters.spokenFrom || spoken && spoken >= filters.spokenFrom)
      && (!filters.spokenTo || spoken && spoken <= filters.spokenTo)
      && matchesReport;
    if (!match || item.page_path && seen.has(item.page_path)) return false;
    if (item.page_path) seen.add(item.page_path);
    return true;
  }).sort((a, b) => {
    if (filters.sort === 'articles' && articleCount(b) !== articleCount(a)) return articleCount(b) - articleCount(a);
    if (filters.sort === 'outlets' && outletCount(b) !== outletCount(a)) return outletCount(b) - outletCount(a);
    return latestReport(b) - latestReport(a);
  });
}
let todayRange='today';
function todayQuotes() {
  const rows = filteredQuotes({...quoteDefaults, quick:todayRange});
  const periods = [['today','오늘 보도'], ['24','최근 24시간'], ['7','최근 7일']];
  return `<section class="section today-quotes">
    <div class="section-title"><h2>TODAY'S QUOTES</h2><a class="meta" href="#quotes" id="today-quote-archive">인물·키워드 검색</a></div>
    <div class="filter-set" aria-label="주요 발언 보도 기간">${periods.map(([value, label]) => `<button data-today="${value}" aria-pressed="${todayRange === value}">${label}</button>`).join('')}
      <span class="meta">${rows.length}건</span>
    </div>${quotesList(rows.slice(0, 3), true)}
  </section>`;
}

function quotesList(rows, compactMode = false) {
  if (!rows.length) return `<div class="${compactMode ? 'flat-empty' : 'archive-empty'}">검증 완료된 발언 없음</div>`;
  return rows.map(item => {
    const channel = data.channels.find(channel => channel.channel_id === item.channel_id);
    const spokenDate = !item.spoken_at ? '미확인' : item.spoken_time_precision === 'date'
      ? item.spoken_at.slice(0, 10) : dateLabel(item.spoken_at);
    const sourceLinks = (item.reporting_sources ?? []).filter(source => source.source_url !== item.source_url).map(source =>
      `<a data-article-original href="${url(source.source_url)}" target="_blank" rel="noopener">${esc(source.source_name)} · ${dateLabel(source.published_at)}</a>`
    );
    return `<article class="quote-item">
      <div class="byline">${item.person_path ? `<a href="${esc(item.person_path)}">${esc(item.speaker_name)}</a>` : esc(item.speaker_name)}
        <small>${({guest:'출연자', host:'진행자'})[item.speaker_role] ?? '역할 미확인'}</small>
        <span class="empty-mark">|</span> <a href="${esc(channelHref(item.channel_id,channel))}">${esc(channel?.channel_name || 'N/A')}</a></div>
      <blockquote>“${esc(item.quote_text)}”</blockquote>
      ${item.context_summary && !compactMode ? `<p><small>맥락 요약</small> ${esc(item.context_summary)}</p>` : ''}
      <div class="quote-meta"><span>발언 ${spokenDate}</span><span>보도 ${dateLabel(item.published_at)}</span>
        ${latestReport(item) > Date.parse(item.published_at) ? `<span>최근 보도 ${dateLabel(item.latest_published_at)}</span>` : ''}
        <span>${esc(item.source_name)}</span>${item.speech_venue && !compactMode ? `<span>${esc(item.speech_venue)}</span>` : ''}
        <span>관련 기사 ${articleCount(item)}건 · 인용 언론사 ${outletCount(item)}곳</span>
        ${item.page_path ? `<a href="${esc(item.page_path)}" class="quote-permalink">발언·확산</a>` : ''}
        <a data-article-original href="${url(item.source_url)}" target="_blank" rel="noopener" aria-label="${esc(item.source_name)} 기사 원문">원문</a>
      </div>${sourceLinks.length && !compactMode ? `<details class="quote-reports"><summary>추가 보도 ${sourceLinks.length}건</summary>${sourceLinks.join('')}</details>` : ''}
    </article>`;
  }).join('');
}

function quoteResults(rows) {
  if (quote.sort !== 'latest' || !rows.length) return quotesList(rows);
  const days = new Map();
  for (const item of rows) {
    const date = seoulDay.format(latestReport(item));
    if (!days.has(date)) days.set(date, []);
    days.get(date).push(item);
  }
  return [...days.entries()].map(([date, items]) => `<section class="quote-day"><h3><time datetime="${date}">${date}</time></h3>${quotesList(items)}</section>`).join('');
}
function channelDetails(channel) {
  const withSign = value => finite(value) ? signed(value) + '명' : 'N/A';
  return stats([
    ['조회수 증가 · 24시간 / 7일 / 30일', [channel.views24h, channel.views7, channel.views30].map(n=>quantity(n,'회')).join(' / ')],
    ['구독자 증감 · 7일 / 30일', [channel.delta7, channel.delta30].map(withSign).join(' / ')],
    ['구독자 성장률 · 30일', delta(channel.subscriber_growth)],
    ['조회수 성장률 · 30일', delta(channel.views_growth)],
    ['뉴스언급 · 7일 / 30일', [channel.news7, channel.news30].map(n=>quantity(n,'건')).join(' / ')],
    ['검증 발언', quantity(channel.verified_quotes,'건')],
    ['구독자 대비 누적 조회수', quantity(channel.total_views_per_subscriber,'회',1)],
    ['영상당 평균 조회수', quantity(channel.average_video_views,'회',1)],
    ['최근 수집 영상당 평균 조회수', finite(channel.average_recent_video_views)
      ? quantity(channel.average_recent_video_views,'회',1) + ` · 표본 ${channel.recent_video_sample_size}개` : 'N/A'],
    ['조회수 100만 회당 뉴스언급', quantity(channel.news_per_million_views30,'건',2)],
    ['조회수 100만 회당 직접 인용', quantity(channel.citations_per_million_views30,'건',2)],
    ['조회수 100만 회당 슈퍼챗', channel.views30 && finite(channel.superchat30)
      ? quantity(channel.superchat30/channel.views30*1e6,'원') : 'N/A'],
  ]);
}
function quoteScreen() {
  const options = (key, label, choices) => `<select id="quote-${key}" aria-label="${label}">
    ${key === 'sort' ? '' : `<option value="">${label}</option>`}
    ${choices.map(([value, name]) => `<option value="${esc(value)}" ${quote[key] === value ? 'selected' : ''}>${esc(name)}</option>`).join('')}
  </select>`;
  const choices = key => [...new Set(data.quotes.map(item=>item[key]).filter(Boolean))].sort((a,b)=>a.localeCompare(b,'ko')).map(value=>[value,value]);
  const outlets = new Map();
  for (const item of data.quotes) {
    const reports = item.reporting_sources?.length ? item.reporting_sources : [item];
    for (const report of reports) if (report.source_name) outlets.set(report.press_id || report.source_name, report.source_name);
  }
  const dates = (from, to, label) => `<fieldset class="quote-dates"><legend>${label}</legend>
    <label>시작 <input id="quote-${from}" type="date" aria-label="${label} 시작일" value="${esc(quote[from])}"></label>
    <label>종료 <input id="quote-${to}" type="date" aria-label="${label} 종료일" value="${esc(quote[to])}"></label>
  </fieldset>`;
  const rows = filteredQuotes();
  const pending = data.quote_backlog?.pending ?? data.pending_quotes;
  const exclusions = data.quote_backlog?.exclusions;
  const total = new Set(data.quotes.map(item=>item.page_path ?? item.quote_id ?? item)).size;
  return `<div class="toolbar"><div class="filter-set" aria-label="보도 기간 빠른 선택">
    ${[['today','오늘'],['24','최근 24시간'],['7','최근 7일'],['all','전체']].map(([value,label]) =>
      `<button data-quick="${value}" aria-pressed="${quote.quick===value}">${label}</button>`).join('')}</div>
    <div class="toolbar-right"><span class="meta">검증 ${num(total)}건 · 검토 대기 ${num(pending)}건${data.quote_auto_publication===false?' · 자동 공개 보류':''}</span>
    ${data.quote_tracker?.rss_path ? `<a class="meta" href="${esc(data.quote_tracker.rss_path)}">RSS</a>` : ''}</div></div>
    ${exclusions ? `<p class="table-note">검토 제외 · 중복 출처 ${num(exclusions.duplicate_source)}건 · 사용 불가 링크 ${num(exclusions.unusable_source_url)}건${data.quote_backlog?.states?.review_excluded ? ` · 원문 검수 제외 ${num(data.quote_backlog.states.review_excluded)}건` : ''}</p>` : ''}
    <div class="quote-filters"><input type="search" id="quote-query" placeholder="발언·인물·키워드 검색" aria-label="발언 검색" value="${esc(quote.query)}">
      ${options('sort','정렬',[['latest','최신순'],['articles','관련 기사 수'],['outlets','인용 언론사 수']])}
      ${options('speaker','전체 인물',choices('speaker_name'))}
      ${options('channel','전체 채널',data.channels.map(channel=>[channel.channel_id,channel.channel_name]))}
      ${options('topic','전체 주제',choices('topic'))}
      ${options('outlet','전체 인용 언론사',[...outlets].sort((a,b)=>a[1].localeCompare(b[1],'ko')))}
      <select id="quote-orientation" aria-label="발언 정치 성향"><option value="all">전체 성향</option>
      ${Object.entries(orientation).map(([value,label])=>`<option value="${value}" ${quote.orientation===value?'selected':''}>${label}</option>`).join('')}</select>
      <div class="quote-periods">${dates('spokenFrom','spokenTo','발언 기간')}${dates('from','to','보도 기간')}<button id="quote-reset">초기화</button></div>
    </div>
    <div class="section-title"><h2>QUOTE TRACKER · 발언 추적기</h2><span class="meta" id="quote-count">${rows.length}건</span></div>
    <div id="quote-results">${quoteResults(rows)}</div>`;
}
function events(){return `<h2 class="screen-title">정치 이벤트</h2><div class="toolbar"><span class="meta">공식 자료 확인 · ${data.events.length}개 일정</span>${periodControl()}</div>${eventList()}<div class="full-chart">${chart('이벤트와 조회수 추이','views','회')}</div><p class="table-note">이벤트 전후 수치 변화는 동시 발생한 관측값이며 인과관계를 의미하지 않습니다.</p>`}
function detail(cid){const c=data.channels.find(c=>c.channel_id===cid);if(!c)return '<div class="archive-empty">등록되지 않은 채널입니다. <a href="/#channels">채널 현황으로</a></div>';const qs=data.quotes.filter(q=>q.channel_id===cid).sort((a,b)=>latestReport(b)-latestReport(a)),news=data.articles.filter(a=>a.channel_ids.includes(cid));const v=data.videos.filter(v=>v.channel_id===cid).sort((a,b)=>(b.views??-1)-(a.views??-1)).slice(0,10);return `<div class="detail-title"><a href="/#channels">채널 현황</a><${staticChannel ? "h1" : "h2"}>${esc(c.channel_name)}</${staticChannel ? "h1" : "h2"}><p>${esc(c.host_names.join(' · '))||'진행자 N/A'} · <span class="orientation ${c.political_orientation}">${orientation[c.political_orientation]}</span> · <a data-youtube-channel href="${url(c.channel_url)}" target="_blank" rel="noopener">YouTube 원본 채널</a>${!c.included?' · 본 집계 제외':''}</p><div class="sources">분류 근거: ${c.political_orientation==='unclassified'?'명시적 채널 분류 추가 확인 중':c.classification_sources.map(s=>`<a href="${url(s.url)}" target="_blank" rel="noopener">${esc(s.title)}</a>`).join('')}${c.political_orientation!=='unclassified'?' · '+esc(c.classification_date):''}</div>${c.political_orientation==='unclassified'&&c.classification_review_note?`<p class="table-note">${esc(c.classification_review_note)} · 검토 ${dateLabel(c.classification_last_reviewed_at)}</p>`:''}</div><div class="detail-kpis">${[['구독자 수',c.subscribers,'명'],['관측 최고 구독자',c.observed_peak,'명'],['관측 최고 대비 증감률',c.observed_drawdown,'%'],['7일 구독자 증감',c.delta7,'명'],['공개 영상 수',c.video_count,'개'],['누적 조회수',c.total_views,'회'],['30일 슈퍼챗',c.superchat30,'원'],['뉴스언급지수',c.nmi,'']].map(([l,n,u])=>kpi(l,n,u,null)).join('')}</div>${toolbar()}<div class="charts">${chart('구독자 시계열','subscribers','명',{history:c.history})}${chart('조회수 시계열','views','누적 회',{history:c.history})}</div><div class="charts">${chart('슈퍼챗 시계열','superchat','원',{history:c.history})}${chart('뉴스언급량 시계열','news','건',{history:c.history})}</div><p class="table-note">수집 ${dateLabel(c.collected_at)} · 역대 최고 구독자 ${quantity(c.peak,'명')} · 역대 최고 대비 ${delta(c.drawdown)}</p><div class="split section"><section><div class="section-title"><h2>채널 모멘텀 · 분석 지표</h2></div>${channelDetails(c)}</section><section><div class="section-title"><h2>최근 영상 · 조회수순</h2></div>${v.length?v.map(v=>`<div class="stat-row"><a href="${url(v.source_url)}" target="_blank" rel="noopener">${esc(v.title)}</a><b>${compact(v.views)}</b></div>`).join(''):'<div class="flat-empty">수집된 영상 없음</div>'}<p class="table-note">최근 업로드 최대 50개 수집 표본</p></section></div><div class="split section"><section><div class="section-title"><h2>주요 발언</h2></div>${quotesList(qs,true)}</section><section><div class="section-title"><h2>최근 관련 뉴스</h2></div>${newsList(news)}</section></div><section class="section"><div class="section-title"><h2>이벤트 전후 구독자 변화 · ±7일</h2></div>${data.events.map(e=>{const a=c.history.find(h=>h.date===dateOffset(e.date,-7)),b=c.history.find(h=>h.date===dateOffset(e.date,7));return `<div class="stat-row"><span>${e.date} · ${esc(e.label)}</span><b>${finite(a?.subscribers)&&finite(b?.subscribers)?signed(b.subscribers-a.subscribers)+'명':'N/A'}</b></div>`}).join('')}<p class="table-note">관측 시점이 없으면 N/A. 인과관계를 의미하지 않습니다.</p></section>`}
function render(){
  charts.length=0;
  const cid=staticChannel || new URLSearchParams(location.search).get('channel');
  if (!staticChannel) renderNav();
  $('#content').innerHTML=cid ? detail(cid) : ({overview, channels:channelsScreen, trends, money, media, quotes:quoteScreen,
    events, impact:()=>relationScreen(data), issues:()=>issuePanel(data,true)}[screen]||overview)();
  bind();
  requestAnimationFrame(renderCharts);
}
function redraw(focusSelector) {
  const scrollLeft = document.querySelector('.table-scroll')?.scrollLeft;
  render();
  if (scrollLeft != null) {
    const table = document.querySelector('.table-scroll');
    if (table) table.scrollLeft = scrollLeft;
  }
  if (focusSelector) $(focusSelector)?.focus({preventScroll:true});
}
function rerenderSearch() {
  const pos = $('#channel-search')?.selectionStart;
  redraw('#channel-search');
  if (pos != null) $('#channel-search').setSelectionRange(pos, pos);
}
function bind() {
  const track = event => window.DatabrewAnalytics?.track?.(event);
  const buttons = (key, action) => document.querySelectorAll(`[data-${key}]`).forEach(button => {
    button.onclick = () => {
      const value = button.dataset[key];
      action(value);
      redraw(`[data-${key}="${value}"]`);
    };
  });
  buttons('today', value => { todayRange = value; track('period_filter'); });
  if ($('#today-quote-archive')) $('#today-quote-archive').onclick = () => {
    quote = {...quoteDefaults, quick:todayRange};
  };
  buttons('period', value => { period = value; track('period_filter'); });
  buttons('group', value => { group = value; });
  buttons('sort', value => {
    sortAsc = sortKey === value ? !sortAsc : ['channel_name','host_names','political_orientation'].includes(value);
    sortKey = value;
    track('table_sort');
  });
  buttons('frequency', value => {
    frequency = value;
    if (frequency === 'monthly') metric = 'views';
    track('period_filter');
  });
  buttons('quick', value => {
    quote.quick = value;
    quote.from = quote.to = '';
    track('period_filter');
  });
  if ($('#channel-search')) $('#channel-search').oninput = event => {
    search = event.target.value;
    rerenderSearch();
  };
  if ($('#event-lines')) $('#event-lines').onchange = event => {
    eventLines = event.target.checked;
    renderCharts();
  };
  if ($('#trend-metric')) $('#trend-metric').onchange = event => {
    metric = event.target.value;
    if (metric !== 'views') frequency = 'daily';
    redraw('#trend-metric');
  };
  for (const key of ['query','speaker','channel','topic','orientation','outlet','from','to','spokenFrom','spokenTo','sort']) {
    const input = $('#quote-' + key);
    input?.addEventListener(key === 'query' ? 'input' : 'change', () => {
      quote[key] = input.value;
      if (key === 'query') {
        clearTimeout(quoteTrackTimer);
        if (input.value.trim()) quoteTrackTimer = setTimeout(() => track('quote_search'), 700);
      }
      if (key === 'from' || key === 'to' || key === 'spokenFrom' || key === 'spokenTo') {
        quote.quick = 'all';
        track('period_filter');
        document.querySelectorAll('[data-quick]').forEach(button =>
          button.setAttribute('aria-pressed', String(button.dataset.quick === 'all'))
        );
      }
      if (key === 'sort') track('table_sort');
      const rows = filteredQuotes();
      $('#quote-results').innerHTML = quoteResults(rows);
      $('#quote-count').textContent = rows.length + '건';
    });
  }
  if ($('#quote-reset')) $('#quote-reset').onclick = () => {
    quote = {...quoteDefaults};
    redraw('#quote-query');
  };
}
if ($('#method-toggle')) $('#method-toggle').onclick=()=>{const open=$('#method-body').hidden;$('#method-body').hidden=!open;$('#method-toggle').setAttribute('aria-expanded',String(open))};if ($('#outlets-toggle')) $('#outlets-toggle').onclick=()=>{$('#outlets').hidden=!$('#outlets').hidden};
window.addEventListener('hashchange',()=>{const id=location.hash.slice(1);if(nav.some(n=>n[0]===id)){screen=id;render()}});
let resize;window.addEventListener('resize',()=>{clearTimeout(resize);resize=setTimeout(renderCharts,100)});
try {
  const response = await fetch(new URL('./data/dashboard.json', import.meta.url), {cache:'no-cache'});
  if (!response.ok) throw Error('data');
  data = await response.json();
  const id = location.hash.slice(1);
  screen = nav.some(entry=>entry[0]===id) ? id : 'overview';
  if (!data.overview.coverage.subscribers) sortKey = 'selection_subscribers';
  if (!staticChannel) {
    const legacy = new URLSearchParams(location.search).get('channel');
    const channel = data.channels.find(item=>item.channel_id===legacy);
    if (channel?.page_path) location.replace(channel.page_path);
    else if (channel) window.DatabrewAnalytics?.track?.('channel_detail');
    head();
  }
  render();
} catch {
  // Keep the static channel page available if the interactive payload is offline.
  if (!staticChannel) {
    $('#collection-state').textContent='데이터 연결 실패';
    $('#content').innerHTML='<div class="archive-empty">데이터를 불러오지 못했습니다.<p>잠시 후 다시 시도해 주세요.</p><button id="retry">다시 불러오기</button></div>';
    $('#retry').onclick=()=>location.reload();
  }
}
