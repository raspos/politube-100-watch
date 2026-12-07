import { finite, num } from './charts.js';

const esc = value => String(value ?? '').replace(/[&<>"']/g, char =>
  ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'})[char]
);
const unit = (value, suffix) => finite(value) ? num(value, 1) + suffix : 'N/A';
const stats = entries => entries.map(([label, value]) =>
  `<div class="stat-row"><span>${esc(label)}</span><b>${esc(value)}</b></div>`
).join('');

export function diffusionPanel(data, dateLabel) {
  const unique = new Map();
  for (const quote of data.quotes) {
    if (quote.page_path && quote.diffusion && !unique.has(quote.page_path)) unique.set(quote.page_path, quote);
  }
  const order = (a, b) => b.diffusion.outlets - a.diffusion.outlets || b.diffusion.articles - a.diffusion.articles
    || Date.parse(b.diffusion.first_published_at) - Date.parse(a.diffusion.first_published_at);
  const top = [...unique.values()].sort(order).slice(0, 8);
  if (!top.length) return '';
  const rows = top.map(quote => `<tr>
    <th scope="row"><a href="${esc(quote.page_path)}">${esc(quote.speaker_name)} <span class="meta">${esc(quote.topic)}</span></a></th>
    <td>${esc(dateLabel(quote.diffusion.first_published_at))}</td><td>${num(quote.diffusion.articles)}</td>
    <td>${num(quote.diffusion.outlets)}</td>${quote.diffusion.windows.map(window => `<td>${num(window.articles)}${window.elapsed ? '' : ' <span class="meta">집계 중</span>'}</td>`).join('')}
  </tr>`).join('');
  return `<section class="section"><div class="section-title"><h2>MEDIA DIFFUSION · 발언별 보도 확산</h2><a class="meta" href="#quotes">발언 추적기</a></div>
  <div class="table-scroll" tabindex="0" aria-label="발언별 보도 확산"><table class="plain-table">
  <thead><tr><th>발언</th><th>수집 범위 내 최초 보도</th><th>기사</th><th>매체</th><th>24시간</th><th>72시간</th><th>7일</th></tr></thead><tbody>${rows}</tbody></table></div></section>`;
}

export function weeklyPanel(data, chartMarkup = '') {
  const weekly = data.weekly;
  if (!weekly?.period) return '';
  const {start, end} = weekly.period;
  const coverage = weekly.coverage ?? {};
  const market = weekly.market;
  const links = weekly.downloads
    ? [['Markdown', weekly.downloads.markdown], ['JSON', weekly.downloads.json]].map(([label, href]) => `<a href="${esc(href)}" download>${label}</a>`).join(' · ')
    : '';
  const heading = `<div class="section-title"><h2>WEEKLY · 주간 결산</h2><span class="meta">${esc(start)} — ${esc(end)} ${links ? ' · ' + links : ''}</span></div>`;
  if (weekly.status !== 'ready' || !market) {
    return `<section class="section" id="weekly">${heading}<div class="flat-empty">주간 실측 대기 · 조회수 ${num(coverage.view_channels)} / ${num(coverage.channels)}개 채널</div></section>`;
  }
  const channels = new Map(data.channels.map(channel => [channel.channel_id, channel]));
  const ranking = (title, entries, suffix) => `<section><h3 class="subheading">${title}</h3>
    <ol class="weekly-ranking">${(entries ?? []).map(entry => {
      const path = channels.get(entry.channel_id)?.page_path ?? `?channel=${encodeURIComponent(entry.channel_id)}`;
      return `<li><a href="${esc(path)}">${esc(entry.channel_name)}</a><b>${unit(entry.value,suffix)}</b></li>`;
    }).join('') || '<li>관측 없음</li>'}</ol></section>`;
  const groupNames = {progressive:'진보', conservative:'보수', unclassified:'분류 유보'};
  const marketStats = stats([
    ['전체 조회수 증가', unit(market.total_views_gain, '회')],
    ['상위 5 / 10개 채널 비중', unit(market.top5_share,'%') + ' / ' + unit(market.top10_share,'%')],
    ['그룹별 조회수 점유율', Object.entries(groupNames).map(([key,label]) => `${label} ${unit(market.group_view_shares?.[key],'%')}`).join(' · ')],
    ['검증 언급 기사', unit(weekly.media?.verified_articles,'건')],
    ['신규 검증 발언', unit(weekly.quotes?.new_verified_count,'건')],
  ]);
  const cited = weekly.quotes?.most_cited;
  const quotePath = cited && data.quotes.find(quote => quote.quote_id === cited.quote_id)?.page_path;
  const quoteItem = cited && quotePath
    ? `<div class="quote-item"><div class="byline"><a href="${esc(quotePath)}">${esc(cited.speaker_name)}</a> · ${unit(cited.outlet_count,'개 매체')}</div><blockquote>“${esc(cited.quote_text)}”</blockquote></div>`
    : '';
  const issues = weekly.media?.issues?.length ? stats(weekly.media.issues.map(item => [item.topic, unit(item.articles,'건')])) : '';
  return `<section class="section" id="weekly">${heading}${marketStats}${chartMarkup}
  <div class="weekly-rankings">${ranking('조회수 증가 상위', market.top_view_channels,'회')}
  ${ranking('구독자 증가', market.top_subscriber_gains,'명')}${ranking('구독자 감소', market.top_subscriber_losses,'명')}</div>
  <div class="split section">${ranking('뉴스언급 상위', weekly.media?.top_channels,'건')}
  <section><h3 class="subheading">주요 이슈별 기사</h3>${issues || '<p class="meta">집계 대기</p>'}</section></div>
  ${quoteItem}<p class="table-note">${esc(weekly.measurement_note)}</p></section>`;
}

export function newsHealth({news_volume: volume}) {
  const health = volume?.health;
  if (!health) return '';
  const latest = health.original_access_latest ?? {};
  const cohort = health.cohort ?? {};
  const collected = health.collection_coverage ?? {};
  const reviewed = health.review_coverage ?? {};
  const labels = {normal:'정상', missing:'미관측', collection_failed:'수집 실패', review_pending:'검토 대기'};
  const scopeFields = {
    query_limit:'검색 결과 한도', query_plan_sha256:'검색어 구성', registry_sha256:'언론사 구성',
    verification_method:'기사 검증 방식', deduplication_method:'중복 판정 방식', member_ids:'채널 구성',
    channel_classification_sha256:'성향 분류', method:'집계 방식', classification_or_older_scope_version:'분류 또는 이전 집계 버전',
  };
  const recent = (health.recent_days ?? []).map(day => `<tr><th scope="row">${esc(day.date)}</th>
    <td>${esc(labels[day.state] ?? day.state)}</td><td>${num(day.candidates)}</td><td>${num(day.pending)}</td><td>${num(day.verified)}</td></tr>`).join('');
  const scopeChanges = (health.scope_changes ?? []).map(item => `<li>${esc(item.first_date)} — ${esc(item.last_date)}
    · ${esc(item.changes.map(field => scopeFields[field] ?? field).join(' · '))}</li>`).join('');
  const weekday = (health.weekday_breakdown ?? []).map(day => [day.label, `${unit(day.average_verified_articles,'건')} · ${unit(day.days,'일')}`]);
  return `<details class="section"><summary>뉴스언급량 수집 상태 · 기준 표본</summary>
  ${stats([
    ['활성 표본', cohort.id ? `${cohort.id.slice(0,8)} · ${cohort.first_sample_date ?? '첫 수집 대기'}` : 'N/A'],
    ['검토 대기', unit(health.pending_articles,'건')],
    ['원문 접근 대기', unit(health.pending_original_access,'건')],
    ['최근 7일 수집 성공', num(collected.successful_days)+' / '+num(collected.window_days)+'일'],
    ['최근 7일 원문 검토', num(reviewed.resolved_candidates)+' / '+num(reviewed.candidates)+'건'],
    ['최근 원문 접근 실패율', unit(latest.failure_rate == null ? null : latest.failure_rate * 100,'%') + ' · ' + unit(latest.requests,'회')],
    ['대상 채널 / 매체', unit(cohort.channel_count,'개') + ' / ' + unit(cohort.outlet_count,'곳')],
    ['검색어 수 / 결과 한도', unit(cohort.query_count,'개') + ' / ' + unit(cohort.query_limit,'건')],
    ['기사 검증 / 중복 판정', [cohort.verification_method, cohort.deduplication_method].filter(Boolean).join(' · ') || 'N/A'],
  ])}
  ${recent ? `<div class="table-scroll" tabindex="0" aria-label="날짜별 수집 상태"><table class="plain-table">
    <thead><tr><th>날짜</th><th>상태</th><th>후보</th><th>대기</th><th>검증</th></tr></thead><tbody>${recent}</tbody></table></div>` : ''}
  ${weekday.length ? `<h3 class="subheading">정상 수집일 · 요일별 일평균</h3>${stats(weekday)}` : ''}
  ${scopeChanges ? `<h3 class="subheading">이전 표본 · 별도 집계</h3><ul>${scopeChanges}</ul>` : ''}</details>`;
}
