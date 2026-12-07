import { finite, num } from './charts.js';

const esc = value => String(value ?? '').replace(/[&<>"']/g, char => (
  {'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[char]
));
const groups = {progressive:'진보', conservative:'보수', unclassified:'분류 유보'};
const quantity = (value, unit, digits = 0) => finite(value) ? num(value, digits) + unit : 'N/A';
const stat = (label, value) => `<div class="stat-row"><span>${label}</span><b>${value}</b></div>`;

export function marketPanel({market: market = {}, overview}) {
  const {observations = {}, group_shares: shares = {}} = market;
  const period = !observations.start ? '관측 대기' : observations.start === observations.end
    ? `${observations.start} · 1일` : `${observations.start} — ${observations.end} · ${observations.dates}일`;
  const groupRows = Object.entries(groups).map(([group, label]) => `<tr><th scope="row">${label}</th>
    <td>${quantity(shares[group]?.total_views, '%', 1)}</td>
    <td>${quantity(shares[group]?.views30, '%', 1)}</td></tr>`).join('');
  return `<section class="section market">
    <div class="section-title"><h2>MARKET · 시장 관측</h2><span class="meta">${esc(period)}</span></div>
    <div class="split"><div>
      ${stat('24시간 조회수 증가', quantity(market.views24h, '회'))}
      ${stat('7일 조회수 증가', quantity(market.views7, '회'))}
      ${stat('30일 조회수 증가', quantity(market.views30, '회'))}
      ${stat('30일 구독자 증가 / 감소', quantity(overview.growing, '개') + ' / ' + quantity(overview.declining, '개'))}
    </div><div>
      ${stat('누적 조회수 상위 5 / 10개 비중', quantity(overview.total_views_top5_share, '%', 2) + ' / ' + quantity(overview.total_views_top10_share, '%', 2))}
      ${stat('조회수 HHI · 누적 / 최근 30일', num(market.hhi_total_views, 1) + ' / ' + num(market.hhi_views30, 1))}
      <table class="market-shares"><thead><tr><th scope="col">그룹별 조회수 점유율</th><th scope="col">누적</th><th scope="col">최근 30일</th></tr></thead>
        <tbody>${groupRows}</tbody></table>
    </div></div>
    <p class="table-note">HHI는 조회수 점유율(%)의 제곱 합입니다. 관측 기간이 부족한 값은 N/A로 표시합니다.</p>
  </section>`;
}

export function volumePanel({news_volume: volume, news = {}}) {
  if (!volume) return '';
  const caption = volume.baseline
    ? `기준 ${volume.baseline.start} — ${volume.baseline.end}의 정상 수집 30일 = 100`
    : '정상 수집 30일 확보 후 산출';
  const rows = Object.entries({all:'전체', ...groups}).map(([group, label]) => {
    const count = (group === 'all' ? news : news.groups?.[group])?.days7;
    const baseline = group === 'all' ? volume.baseline : volume.orientation_baseline;
    return stat(label, baseline ? num(volume.groups?.[group]?.index7, 1) : quantity(count, '건'));
  });
  const sample = volume.latest_sample;
  const lastSample = sample ? (
    sample.collection_ok
      ? `최근 확인 대상 ${sample.date} · 검증 ${num(sample.verified)}건 / 후보 ${num(sample.candidates)}건 · 대기 ${num(sample.pending)}건`
      : `최근 확인 대상 ${sample.date} · 수집 미완료`
  ) : '';
  return `<section class="section">
    <div class="section-title"><h2>수집 뉴스언급량 지수 1.0</h2><span class="meta">정상 기준일 · 전체 ${volume.baseline_days ?? 0} / 30 · 성향 ${volume.orientation_baseline_days ?? 0} / 30</span></div>
    <div class="table-note">${volume.baseline || volume.orientation_baseline ? '기준을 확보한 항목은 최근 종료 7일 지수 · 나머지는 검증 기사 건수' : '최근 7일 · 검증 기사 검색 표본'}</div>
    <div class="volume-grid">${rows.join('')}</div>
    ${lastSample ? `<p class="table-note">${esc(lastSample)}</p>` : ''}
    <details class="volume-method"><summary class="meta">지수 기준·수집 범위</summary>
      <p class="table-note">${esc(caption)} · 최근 종료 7일 일평균 ÷ 기준 일평균 × 100. 전체 기사량 대비 정식 NMI는 별도로 집계합니다.</p>
      ${volume.selection ? `<p class="table-note">${esc(volume.selection)}</p>` : ''}
    </details>
  </section>`;
}

export function issuePanel({issues = [], news_volume: volume}, full = false) {
  const visible = full ? issues : issues.filter(row => row.today_articles > 0);
  const rows = visible.slice(0, full ? 50 : 8).map(row => `<tr>
    <th scope="row">${esc(row.keyword)}</th><td>${num(row.today_articles)}</td><td>${num(row.articles7)}</td>
    <td>${num(row.channels)}</td><td>${num(row.quotes)}</td><td>${num(row.outlets)}</td><td>${row.surge ? '급증' : '—'}</td>
  </tr>`).join('');
  return `<section class="section">
    <div class="section-title"><h2>${full ? 'ISSUES · 기사·발언 키워드' : '오늘의 주요 키워드'}</h2>
      ${full ? `<span class="meta">${volume?.complete_recent14 ? '검증 기사 기준' : '급증 판단 기간 확보 대기'}</span>` : '<a class="meta" href="#issues">키워드 현황</a>'}</div>
    <div class="table-scroll issue-table" tabindex="0" aria-label="이슈 키워드 표"><table class="plain-table"><thead>
      <tr><th scope="col">키워드</th><th scope="col">오늘 기사</th><th scope="col">7일 기사</th>
        <th scope="col">채널</th><th scope="col">발언</th><th scope="col">언론사</th><th scope="col">급증</th></tr>
    </thead><tbody>${rows || `<tr><td colspan="7">${full ? '검증 기사 대기' : '오늘 확인된 키워드 없음'}</td></tr>`}</tbody></table></div>
    ${full ? '<p class="table-note">유사 표현은 용어 사전으로 통합합니다. 최근 종료 7일을 직전 7일과 비교하며, 최소 표본과 정상 수집 기간을 충족한 키워드의 급증 여부를 표시합니다.</p>' : ''}
  </section>`;
}

function scatter(points) {
  const width = 880, height = 360, left = 75, bottom = 45, top = 20, right = 20;
  const plotWidth = width - left - right, plotHeight = height - top - bottom;
  const maxX = Math.max(1, ...points.map(point => point.x)) * 1.08;
  const maxY = Math.max(1, ...points.map(point => point.y)) * 1.12;
  const maxSize = Math.max(1, ...points.map(point => point.size ?? 0));
  const x = value => left + value / maxX * plotWidth;
  const y = value => height - bottom - value / maxY * plotHeight;
  const ticks = [0, .25, .5, .75, 1].map(fraction => `<text x="${left-8}" y="${y(maxY*fraction)}" text-anchor="end">${num(maxY*fraction)}</text>
    <text x="${x(maxX*fraction)}" y="${height-20}" text-anchor="middle">${num(maxX*fraction/1e6, 1)}</text>`).join('');
  const dots = points.map(point => `<circle class="${esc(point.orientation)}" cx="${x(point.x)}" cy="${y(point.y)}"
    r="${3 + Math.sqrt((point.size ?? 0) / maxSize) * 12}" fill="currentColor" opacity=".68">
    <title>${esc(point.name)} · ${num(point.x)}회 · 기사 ${num(point.y)}건 · 구독자 ${quantity(point.size, '명')}</title></circle>`).join('');
  return `<div class="scatter-wrap"><svg class="scatter" viewBox="0 0 ${width} ${height}" role="img" aria-label="최근 30일 조회수와 뉴스언급량 산점도">
    <line x1="${left}" x2="${width-right}" y1="${y(0)}" y2="${y(0)}" stroke="currentColor"/>
    <line x1="${left}" x2="${left}" y1="${top}" y2="${y(0)}" stroke="currentColor"/>
    ${ticks}${dots}<text x="${width/2}" y="${height-2}" text-anchor="middle">30일 조회수 · 백만 회</text>
    <text x="${left}" y="12">뉴스언급 · 건</text>
  </svg></div><div class="legend">${Object.entries(groups).map(([key, label]) => `<span class="${key}"><i></i>${label}</span>`).join('')}</div>`;
}

export function relationScreen({relations = {}, channels = []}) {
  const {enabled, details = [], points = [], period} = relations;
  const chart = enabled && points.length ? scatter(points)
    : '<div class="flat-empty">N/A · 100개 채널의 30일 조회수와 동일 범위 뉴스 검증 기간 확보 대기</div>';
  const paths = new Map(channels.map(channel => [channel.channel_id, channel.page_path]));
  const rows = details.map(channel => `<tr><th scope="row"><a href="${esc(paths.get(channel.channel_id) ?? `?channel=${encodeURIComponent(channel.channel_id)}`)}">${esc(channel.name)}</a></th>
    <td>${num(channel.news30)}</td><td>${num(channel.news_per_million_views30, 2)}</td>
    <td>${num(channel.citations_per_million_views30, 2)}</td><td>${num(channel.news_outlets30)}</td>
    <td>${esc(channel.topics?.map(item => typeof item === 'string' ? item : item.topic).filter(Boolean).join(' · ') || 'N/A')}</td></tr>`).join('');
  return `<section class="section">
    <div class="section-title"><h2>IMPACT · 유튜브와 언론</h2><span class="meta">${period ? esc(period.start + ' — ' + period.end) : ''}</span></div>
    ${stat('30일 조회수 ↔ 뉴스언급 Pearson r', num(relations.views_news_r, 3))}
    ${stat('구독자 ↔ 뉴스언급 Pearson r', num(relations.subscribers_news_r, 3))}
    ${stat('완전한 관측 표본', num(relations.sample_size) + ' / 100')}
    ${chart}
    ${enabled ? '<p class="table-note">점 크기는 구독자 수입니다. 상관관계는 인과관계를 의미하지 않습니다.</p>' : ''}
    ${rows ? `<div class="table-scroll section" tabindex="0" aria-label="언론 관계 채널별 지표"><table class="plain-table"><thead><tr>
      <th scope="col">채널</th><th scope="col">뉴스 기사</th><th scope="col">백만 조회당 기사</th>
      <th scope="col">백만 조회당 직접 인용</th><th scope="col">언급 언론사</th><th scope="col">주요 보도 주제</th>
    </tr></thead><tbody>${rows}</tbody></table></div>` : ''}
  </section>`;
}
