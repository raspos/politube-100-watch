"""Build searchable pages and source-level diffusion from already verified quotes."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from email.utils import format_datetime
from html import escape
import re
from urllib.parse import urlsplit, urlunsplit
from xml.etree import ElementTree as ET

from .common import KST, digest, safe_url


MARKER = '<!-- generated:quote-pages -->'
BRAND = '폴리튜브100 WATCH'
SCOPES = ('channels', 'people', 'quotes')
ORIENTATIONS = {'progressive': '진보', 'conservative': '보수', 'unclassified': '분류 유보'}
REPORT_TYPES = {'syndicated': '전재 확인', 'independent': '독립 취재 확인', 'unknown': '미확인'}
WINDOWS = ((24, '24시간'), (72, '72시간'), (168, '7일'))


def html(value):
    return escape(str(value if value is not None else ''), quote=True)


def timestamp(value):
    if not value:
        return None
    try:
        value = datetime.fromisoformat(value)
    except (ValueError, TypeError):
        return None
    return value if value.tzinfo is not None else None


def report_clock(value):
    value = timestamp(value)
    return value.astimezone(KST).strftime('%Y-%m-%d %H:%M KST') if value else '미확인'


def verified_day(quote):
    value = quote.get('spoken_at')
    if not quote.get('spoken_date_verified') or not value:
        return None
    if quote.get('spoken_time_precision') == 'date' and re.fullmatch(r'\d{4}-\d{2}-\d{2}', value[:10]):
        return value[:10]
    value = timestamp(value)
    return value.astimezone(KST).date().isoformat() if value else None


def channel_path(channel_id):
    return f'/channels/{channel_id}/' if re.fullmatch(r'UC[A-Za-z0-9_-]{22}', channel_id) else None


def sort_counts(counts):
    return sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))


def sources_for(quote, articles):
    records = []
    for article_id in set(quote.get('related_articles', [])):
        article = articles.get(article_id)
        if not article or article.get('verification_status') != 'verified':
            continue
        url = article.get('source_url')
        if not safe_url(url) or not timestamp(article.get('published')) or not article.get('source_name'):
            continue
        kind = article.get('reporting_type') if article.get('reporting_type_verified') is True else None
        records.append({
            'article_id': article_id,
            'source_name': article['source_name'],
            'press_id': article.get('press_id') or article['source_name'],
            'source_url': url,
            'published_at': article['published'],
            'reporting_type': kind if kind in REPORT_TYPES else 'unknown',
        })
    records.sort(key=lambda row: (timestamp(row['published_at']), row['article_id']))
    seen = set()
    unique = []
    for record in records:
        parsed = urlsplit(record['source_url'])
        key = urlunsplit((parsed.scheme, parsed.netloc.lower(), parsed.path, parsed.query, ''))
        if key not in seen:
            seen.add(key)
            unique.append(record)
    return unique


def diffusion(sources, observed_until):
    if not sources:
        return None
    first = timestamp(sources[0]['published_at'])
    observed = timestamp(observed_until)
    outlets = Counter(source['press_id'] for source in sources)
    names = {source['press_id']: source['source_name'] for source in sources}
    offsets = [(timestamp(source['published_at']) - first).total_seconds() / 3600 for source in sources]
    return {
        'first_published_at': sources[0]['published_at'],
        'last_published_at': sources[-1]['published_at'],
        'articles': len(sources),
        'outlets': len(outlets),
        'windows': [
            {
                'hours': hours,
                'articles': sum(offset <= hours for offset in offsets),
                'elapsed': bool(observed and observed >= first + timedelta(hours=hours)),
            }
            for hours, _ in WINDOWS
        ],
        'outlet_counts': [{'source_name': names[key], 'articles': count} for key, count in sort_counts(outlets)],
        'cumulative': [{'hours': hours, 'articles': index} for index, hours in enumerate(offsets, 1)],
        'reporting_types': {kind: sum(s['reporting_type'] == kind for s in sources) for kind in REPORT_TYPES},
    }


def prepare_quote_pages(payload, article_index):
    """Enrich the public payload. This function never reads a private queue."""
    channels = {row['channel_id']: row for row in payload['channels']}
    quotes = [
        quote for quote in payload['quotes']
        if quote.get('verification_status') == 'verified' and quote.get('speaker_name')
        and quote.get('quote_text') and quote.get('channel_id') in channels
    ]
    referenced = {quote['channel_id'] for quote in quotes}
    for row in channels.values():
        if row.get('included') or row['channel_id'] in referenced:
            row['page_path'] = channel_path(row['channel_id'])
    people, entries, existing = {}, {}, {}
    # Stable representative when the source, literal, speaker and event all match.
    for quote in sorted(quotes, key=lambda quote: quote['quote_id']):
        sources = sources_for(quote, article_index)
        if not sources:
            continue
        channel = quote['channel_id']
        speaker = quote['speaker_name']
        attested = quote.get('speaker_person_id') if quote.get('speaker_identity_verified') is True else None
        person_id = digest('person|' + (str(attested) if attested else f'{speaker}|{channel}'))
        person_path = f'/people/{person_id}/'
        identity = (
            person_id, channel, re.sub(r'\s+', ' ', quote['quote_text']).strip(),
            quote.get('speech_event_id') or verified_day(quote),
            tuple(source['article_id'] for source in sources),
        )
        quote_id = quote['quote_id']
        path = existing.setdefault(identity, f'/quotes/{digest("quote|" + quote_id)}/')
        quote['page_path'] = path
        quote['person_path'] = person_path
        quote['spoken_day'] = verified_day(quote)
        quote['reporting_sources'] = sources
        quote['outlet_count'] = len({source['press_id'] for source in sources})
        quote['diffusion'] = diffusion(sources, payload.get('built_at'))
        if path in entries:
            continue
        entries[path] = quote
        person = people.setdefault(person_path, {'name': speaker, 'path': person_path, 'quotes': []})
        person['quotes'].append(quote)
    # Existing API records can still retain provenance for a duplicate. UI and
    # sitemap share the representative path, so a duplicate is never indexed.
    payload['quote_tracker'] = {
        'people': [
            {'name': person['name'], 'path': person['path'], 'quotes': len(person['quotes'])}
            for person in sorted(people.values(), key=lambda person: (person['name'], person['path']))
        ],
        'rss_path': '/rss.xml',
    }
    return {'channels': channels, 'quotes': entries, 'people': people}


def page_layout(title, description, path, origin, body, *, channel=None, article=False):
    canonical = origin.rstrip('/') + path
    title = html(title + ' | ' + BRAND)
    description = html(description)
    analytics = ' data-analytics-page="channel_detail"' if channel else ''
    content = f' id="content" data-channel-page="{html(channel)}"' if channel else ''
    return f'''<!doctype html>
{MARKER}
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title><meta name="description" content="{description}">
<link rel="canonical" href="{html(canonical)}">
<meta property="og:type" content="{'article' if article else 'website'}"><meta property="og:site_name" content="databrew">
<meta property="og:title" content="{title}"><meta property="og:description" content="{description}">
<meta property="og:url" content="{html(canonical)}"><meta property="og:image" content="{html(origin.rstrip('/') + '/og.svg')}">
<meta property="og:locale" content="ko_KR">
<link rel="alternate" type="application/rss+xml" title="{BRAND} · 검증 발언" href="/rss.xml">
<link rel="stylesheet" href="/style.css"><link rel="icon" href="/favicon.svg">
<script defer src="/analytics.js"></script>
{'<script type="module" src="/app.js"></script>' if channel else ''}
</head><body{analytics}><a class="skip" href="#main">본문 바로가기</a>
<header class="top"><div class="top-inner"><a class="brand" href="https://databrew.co.kr/">databrew</a><span class="series">WATCHDOG SERIES</span></div></header>
<main class="archive-page" id="main"><nav class="archive-nav" aria-label="폴리튜브 탐색">
<a href="/">{BRAND}</a><a href="/#channels">채널</a><a href="/#quotes">발언 추적기</a><a href="/#media">뉴스</a></nav>
<div{content}>{body}</div>
<footer><a class="brand" href="https://databrew.co.kr/">databrew</a><a href="/privacy.html">이용·개인정보</a><a href="/rss.xml">RSS</a></footer>
</main></body></html>'''


def number(value, unit=''):
    return 'N/A' if value is None else f'{value:,}{unit}'


def cell(label, value):
    return f'<div class="stat-row"><span>{html(label)}</span><b>{html(value)}</b></div>'


def quote_card(quote, channels, *, show_channel=True):
    channel = channels[quote['channel_id']]
    diff = quote['diffusion']
    channel_link = f' <span class="empty-mark">|</span> <a href="{html(channel["page_path"])}">{html(channel["channel_name"])}</a>' if show_channel else ''
    return f'''<article class="quote-item" data-topic="{html(quote.get('topic'))}" data-spoken="{html(quote['spoken_day'])}" data-published="{html(diff['last_published_at'])}">
<div class="byline"><a href="{html(quote['person_path'])}">{html(quote['speaker_name'])}</a>{channel_link}</div>
<blockquote>“{html(quote['quote_text'])}”</blockquote>
<div class="quote-meta"><span>발언 {html(quote['spoken_day'] or '미확인')}</span><span>보도 {html(report_clock(diff['first_published_at']))}</span>
<span>{diff['articles']}건 · {diff['outlets']}곳</span><a href="{html(quote['page_path'])}">발언·확산</a>
<a data-article-original href="{html(quote['source_url'])}" target="_blank" rel="noopener">원문</a></div></article>'''


def quote_order(quote):
    return timestamp(quote['diffusion']['last_published_at']), quote['quote_id']


def cumulative_chart(diff):
    points = diff['cumulative']
    maximum = max(points[-1]['hours'], 24)
    left, right, bottom, top = 37, 613, 125, 19
    max_count = diff['articles']
    coords = [
        (left + item['hours'] / maximum * (right - left), bottom - item['articles'] / max_count * (bottom - top))
        for item in points
    ]
    steps = [f'M {left} {bottom}'] + [f'H {x:.1f} V {y:.1f}' for x, y in coords]
    dots = ''.join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2.5" fill="currentColor"/>' for x, y in coords)
    ticks = ''.join(
        f'<text x="{left + fraction * (right-left):.1f}" y="149" text-anchor="middle">{maximum * fraction:.0f}h</text>'
        for fraction in (0, .25, .5, .75, 1)
    )
    return f'''<div class="diffusion-plot"><svg viewBox="0 0 640 164" role="img" aria-label="최초 확인 보도 이후 누적 기사 수 그래프">
<path d="M {left} {top} V {bottom} H {right}" class="diffusion-axis" fill="none"/>
<text x="6" y="15">기사</text><text x="8" y="{top+7}">{max_count}</text><text x="14" y="{bottom+4}">0</text>{ticks}
<path d="{' '.join(steps)}" stroke="currentColor" stroke-width="2" fill="none"/>{dots}
</svg></div>'''


def quote_page(quote, channels, origin):
    channel = channels[quote['channel_id']]
    diff = quote['diffusion']
    topic = quote.get('topic') or '확인 발언'
    excerpt = quote['quote_text'][:38].rstrip() + ('…' if len(quote['quote_text']) > 38 else '')
    title = f"{quote['speaker_name']} · {excerpt} · {diff['first_published_at'][:10]}"
    role = {'host': '진행자', 'guest': '출연자'}.get(quote.get('speaker_role'), '역할 미확인')
    windows = ''.join(
        cell(label, f"{window['articles']}건" + ('' if window['elapsed'] else ' · 집계 중'))
        for (_, label), window in zip(WINDOWS, diff['windows'])
    )
    reports = ''.join(
        f'''<tr><td><time datetime="{html(source['published_at'])}">{html(report_clock(source['published_at']))}</time></td>
<td>{html(source['source_name'])}</td><td>{html(REPORT_TYPES[source['reporting_type']])}</td><td>{index}</td>
<td><a data-article-original href="{html(source['source_url'])}" target="_blank" rel="noopener">원문</a></td></tr>'''
        for index, source in enumerate(quote['reporting_sources'], 1)
    )
    outlets = ''.join(cell(outlet['source_name'], f"{outlet['articles']}건") for outlet in diff['outlet_counts'])
    background = f'<p class="quote-context">{html(quote["context_summary"])}</p>' if quote.get('context_summary') else ''
    body = f'''<header class="archive-title"><h1>{html(quote['speaker_name'])} 발언</h1>
<p><a href="{html(quote['person_path'])}">인물별 발언</a> · <a href="{html(channel['page_path'])}">{html(channel['channel_name'])}</a> · {role} · {html(topic)}</p></header>
<div class="quote-item primary-quote"><blockquote>“{html(quote['quote_text'])}”</blockquote>{background}
<div class="quote-meta"><span>발언 {html(quote['spoken_day'] or '미확인')}</span><span>보도 {html(report_clock(quote['published_at']))}</span>
<span>{html(quote['source_name'])}</span><a data-article-original href="{html(quote['source_url'])}" target="_blank" rel="noopener">인용 원문</a></div></div>
<section class="section"><div class="section-title"><h2>MEDIA DIFFUSION · 보도 확산</h2><span class="meta">KST</span></div>
<div class="split"><div>{cell('수집 범위 내 최초 보도',report_clock(diff['first_published_at']))}
{cell('최근 확인 보도',report_clock(diff['last_published_at']))}{cell('관련 기사 / 인용 매체',f"{diff['articles']}건 / {diff['outlets']}곳")}</div><div>{windows}</div></div>
{cumulative_chart(diff)}
<div class="table-scroll diffusion-reports" tabindex="0" aria-label="보도 타임라인"><table class="plain-table">
<thead><tr><th>보도 시각</th><th>매체</th><th>보도 유형</th><th>누적</th><th>출처</th></tr></thead><tbody>{reports}</tbody></table></div>
<p class="table-note">전재·독립 취재 유형은 출처를 확인한 경우에 표시합니다. 수치는 수집된 관련 기사 표본입니다.</p>
<h3 class="subheading">언론사별 보도 건수</h3>{outlets}</section>'''
    desc = f"{quote['speaker_name']}의 {topic} 관련 검증 발언과 {diff['outlets']}개 매체 보도 타임라인."
    return page_layout(title, desc, quote['page_path'], origin, body, article=True)


def person_page(person, channels, origin):
    quotes = sorted(person['quotes'], key=quote_order, reverse=True)
    known = sorted(quote['spoken_day'] for quote in quotes if quote['spoken_day'])
    monthly = Counter(date[:7] for date in known)
    reports = Counter(source['source_name'] for q in quotes for source in q['reporting_sources'])
    topics = Counter(quote['topic'] for quote in quotes if quote.get('topic'))
    channel_ids = sorted({quote['channel_id'] for quote in quotes})
    channel_links = ' · '.join(f'<a href="{html(channels[cid]["page_path"])}">{html(channels[cid]["channel_name"])}</a>' for cid in channel_ids)
    month_rows = ''.join(cell(month, f'{count}건') for month, count in sorted(monthly.items(), reverse=True))
    news_rows = ''.join(cell(name, f'{count}건') for name, count in sort_counts(reports))
    topic_rows = ''.join(f'<option value="{html(topic)}">{html(topic)} · {count}건</option>' for topic, count in sort_counts(topics))
    archive = ''.join(quote_card(quote, channels, show_channel=len(channel_ids) > 1) for quote in quotes)
    name = person['name']
    body = f'''<header class="archive-title"><h1>{html(name)} 발언 추적기</h1><p>{channel_links}</p></header>
{cell('전체 검증 발언',f'{len(quotes)}건')}{cell('최초 / 최근 확인 발언일',f'{known[0]} / {known[-1]}' if known else '미확인')}
{cell('발언일 미확인',f'{len(quotes)-len(known)}건')}
<div class="split section"><section><h2 class="subheading">월별 발언 수 · 발언일 확인</h2>{month_rows or '<p class="meta">확인된 발언일 없음</p>'}</section>
<section><h2 class="subheading">언론사별 인용 건수</h2>{news_rows}</section></div>
<section class="section" id="person-quotes"><div class="section-title"><h2>발언 목록</h2></div>
<div class="quote-filters"><select id="person-topic" aria-label="비교 주제"><option value="">전체 주제</option>{topic_rows}</select>
<select id="person-order" aria-label="발언 정렬"><option value="reported">최근 보도순</option>
<option value="spoken-newest">최근 발언순</option><option value="spoken-oldest">오래된 발언순</option></select></div>
<div id="person-archive">{archive}</div></section><script defer src="/person-page.js"></script>'''
    channel_names = ' · '.join(channels[cid]['channel_name'] for cid in channel_ids)
    return page_layout(f'{name} 발언 추적기 · {channel_names}', f'{name}의 {channel_names} 관련 검증 발언 {len(quotes)}건, 주제와 기사 원문.', person['path'], origin, body)


def static_channel_page(channel, quotes, articles, channels, origin):
    name = channel['channel_name']
    stats = ''.join(cell(label, number(channel.get(key), unit)) for label, key, unit in (
        ('구독자', 'subscribers', '명'), ('누적 조회수', 'total_views', '회'), ('영상 수', 'video_count', '개'),
        ('최근 7일 언급 기사', 'news7', '건'), ('최근 30일 언급 기사', 'news30', '건'),
    ))
    candidates = sorted((a for a in articles if channel['channel_id'] in a.get('channel_ids', [])), key=lambda a: a['published'], reverse=True)
    news = ''.join(f'<li><a data-article-original href="{html(a["source_url"])}">{html(a["title"])}</a> · {html(a["source_name"])}</li>' for a in candidates[:15] if safe_url(a['source_url']))
    citations = ''.join(quote_card(q, channels, show_channel=False) for q in sorted(quotes, key=quote_order, reverse=True))
    group = ORIENTATIONS.get(channel.get('political_orientation'), '분류 유보')
    body = f'''<header class="archive-title"><h1>{html(name)}</h1><p>{html(group)} · {html(' · '.join(channel.get('host_names', [])))}
· <a data-youtube-channel href="{html(channel['channel_url'])}">YouTube 원본 채널</a></p></header>
{stats}<p class="table-note">YouTube API 관측 {html(report_clock(channel.get('collected_at')))}</p>
<section class="section"><h2 class="subheading">검증 발언</h2>{citations or '<p class="meta">확인된 발언 없음</p>'}</section>
<section class="section"><h2 class="subheading">검증 뉴스</h2>{f'<ul>{news}</ul>' if news else '<p class="meta">확인된 기사 없음</p>'}</section>'''
    return page_layout(name, f'{name} 채널의 구독자와 조회수 관측, 뉴스 언급과 검증 발언.', channel['page_path'], origin, body, channel=channel['channel_id'])


def xml_write(path, tree):
    ET.ElementTree(tree).write(path, encoding='utf-8', xml_declaration=True)


def rss(path, quotes, channels, origin, built_at):
    atom = 'http://www.w3.org/2005/Atom'
    ET.register_namespace('atom', atom)
    feed = ET.Element('rss', version='2.0')
    channel = ET.SubElement(feed, 'channel')
    for key, value in (
        ('title', BRAND + ' · 검증 발언'), ('link', origin), ('language', 'ko-KR'),
        ('description', '기사 원문 확인을 마친 정치 유튜브 발언과 보도 확산'),
    ):
        ET.SubElement(channel, key).text = value
    ET.SubElement(channel, f'{{{atom}}}link', href=origin + 'rss.xml', rel='self', type='application/rss+xml')
    stamp = timestamp(built_at)
    if stamp:
        ET.SubElement(channel, 'lastBuildDate').text = format_datetime(stamp)
    for quote in sorted(quotes, key=quote_order, reverse=True)[:50]:
        item = ET.SubElement(channel, 'item')
        link = origin.rstrip('/') + quote['page_path']
        name = channels[quote['channel_id']]['channel_name']
        for key, value in (
            ('title', f"{quote['speaker_name']} · {name} · {quote.get('topic') or '검증 발언'}"),
            ('link', link), ('guid', link), ('description', f"“{quote['quote_text']}”"),
            ('pubDate', format_datetime(timestamp(quote['diffusion']['first_published_at']))),
        ):
            ET.SubElement(item, key).text = value
    xml_write(path, feed)


def write_quote_pages(target, payload, index, origin, extra_links=()):
    origin = origin.rstrip('/') + '/'
    channel_quotes = defaultdict(list)
    pages = {}
    for path, quote in index['quotes'].items():
        channel_quotes[quote['channel_id']].append(quote)
        pages[path] = quote_page(quote, index['channels'], origin)
    for path, person in index['people'].items():
        pages[path] = person_page(person, index['channels'], origin)
    for cid, channel in index['channels'].items():
        if channel.get('page_path'):
            pages[channel['page_path']] = static_channel_page(channel, channel_quotes[cid], payload['articles'], index['channels'], origin)
    live_files = set()
    for route, body in pages.items():
        file = target / route.strip('/') / 'index.html'
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(body, encoding='utf-8')
        live_files.add(file)
    # The local output folder may survive builds. Remove only our expired files.
    for scope in SCOPES:
        for old in (target / scope).glob('*/index.html'):
            if old not in live_files and MARKER in old.read_text(encoding='utf-8')[:120]:
                old.unlink()
    sitemap = ET.Element('urlset', xmlns='http://www.sitemaps.org/schemas/sitemap/0.9')
    routes = dict.fromkeys(['/', *sorted(pages), *extra_links])
    for route in routes:
        link = ET.SubElement(sitemap, 'url')
        ET.SubElement(link, 'loc').text = origin.rstrip('/') + route
    xml_write(target / 'sitemap.xml', sitemap)
    rss(target / 'rss.xml', index['quotes'].values(), index['channels'], origin, payload.get('built_at'))
    (target / 'robots.txt').write_text(f'User-agent: *\nAllow: /\nSitemap: {origin}sitemap.xml\n', encoding='utf-8')
    return {scope: sum(route.startswith(f'/{scope}/') for route in pages) for scope in SCOPES}
