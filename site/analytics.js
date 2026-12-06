/* databrew 조회수: 페이지별 카운터(countapi) + 선택적 GoatCounter.
   - 세션당 페이지마다 1회만 올립니다(새로고침·뒤로 가기로 부풀지 않음). 배포 도메인이 아니면 읽기만 합니다.
   - 키: databrew_pv_<페이지키>. 페이지키는 경로를 밑줄로 이은 것(허브=home, 영어 허브=en, projects_<이름>, articles_<날짜>_<코드>).
   - GoatCounter를 쓰려면 아래 GC_CODE에 사이트 코드(https://<코드>.goatcounter.com 의 <코드>)를 넣으세요. null이면 쓰지 않습니다. */
const analyticsOptOut = () =>
  navigator.doNotTrack === '1' || navigator.globalPrivacyControl === true;
const countRequestOptions = {
  cache: 'no-store', referrerPolicy: 'no-referrer', credentials: 'omit', keepalive: true,
};

(function () {
  'use strict';
  var GC_CODE = null;
  var API = 'https://countapi.mileshilliard.com/api/v1/';
  function pageKey(path) {
    var p = String(path || location.pathname).replace(/^\/databrew\//, '').replace(/index\.html$/, '').replace(/\/+$/, '').replace(/^\/+/, '');
    if (!p) return 'politube';
    var section = p.match(/^(channels|people|quotes)(?:\/|$)/);
    if (section) return 'politube_' + section[1];
    return 'politube_' + p.replace(/[^a-z0-9]+/gi, '_').toLowerCase().replace(/^_|_$/g, '');
  }
  var me = document.currentScript;
  if (me && me.src && document.querySelector('main.art')) { var c = document.createElement('script'); c.src = me.src.replace(/analytics\.js(\?.*)?$/, 'comments.js'); c.defer = true; document.head.appendChild(c); }
  window.DatabrewAnalytics = { pageKey: pageKey, prefix: 'databrew_pv_' };
  if (analyticsOptOut()) return;
  if (GC_CODE && /^[a-z0-9][a-z0-9-]{1,29}$/.test(GC_CODE) && !document.querySelector('script[data-goatcounter]')) {
    var g = document.createElement('script'); g.async = true; g.src = 'https://gc.zgo.at/count.js';
    g.setAttribute('data-goatcounter', 'https://' + GC_CODE + '.goatcounter.com/count'); document.head.appendChild(g);
  }
  if (typeof fetch !== 'function') return;
  var key = 'databrew_pv_' + pageKey(), flag = 'pv_' + key, hit = /^(politube\.databrew\.co\.kr|databrew\.co\.kr)$/.test(location.hostname);
  try { if (sessionStorage.getItem(flag)) hit = false; } catch (e) {}
  fetch(API + (hit ? 'hit/' : 'get/') + key, countRequestOptions)
    .then(function (r) { return r.json(); })
    .then(function (j) {
      if (typeof j.value !== 'number') return;
      try { if (hit) sessionStorage.setItem(flag, '1'); } catch (e) {}
      document.querySelectorAll('[data-pv]').forEach(function (el) {
        el.textContent = Number(j.value).toLocaleString('en-US');
        var h = el.closest('[hidden]'); if (h) h.hidden = false;
      });
    })
    .catch(function () {});
})();

/* Aggregate-only WATCHDOG events. Never send a channel ID, query, speaker,
   article URL, orientation filter, persistent user ID or browsing profile. */
(function(){
  'use strict';
  var allowed=['channel_detail','quote_search','article_original','youtube_channel','period_filter','table_sort','browser_day','return_browser_day'];
  var enabled=location.hostname==='politube.databrew.co.kr'&&!analyticsOptOut();
  var analytics=window.DatabrewAnalytics||{};
  analytics.track=function(event){
    if(!enabled||allowed.indexOf(event)<0||typeof fetch!=='function')return false;
    fetch('https://countapi.mileshilliard.com/api/v1/hit/databrew_ev_politube_'+event,countRequestOptions).catch(function(){});
    return true;
  };
  analytics.returnDefinition='재방문 브라우저 일수 / 관측 브라우저 일수 · 이용자 식별 없음';
  window.DatabrewAnalytics=analytics;
  if(!enabled)return;
  if(document.body.dataset.analyticsPage==='channel_detail')analytics.track('channel_detail');
  try{
    var today=new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Seoul',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
    var last=localStorage.getItem('databrew_politube_last_day');
    if(last!==today){analytics.track('browser_day');if(last&&Date.parse(today)-Date.parse(last)<=30*86400000&&Date.parse(today)>Date.parse(last))analytics.track('return_browser_day');localStorage.setItem('databrew_politube_last_day',today);}
  }catch(e){}
  document.addEventListener('click',function(event){
    var a=event.target.closest&&event.target.closest('a[href]');if(!a)return;
    try{
      var u=new URL(a.href);
      if(u.protocol!=='https:')return;
      if(a.hasAttribute('data-youtube-channel')&&/(^|\.)youtube\.com$/.test(u.hostname))analytics.track('youtube_channel');
      else if(a.hasAttribute('data-article-original'))analytics.track('article_original');
    }catch(e){}
  });
})();
