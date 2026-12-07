"""Build the latest closed KST week from genuine observations and reviewed records."""

from collections import defaultdict
from datetime import date, datetime, timedelta

from .common import day, safe_url, save
from .metrics import offset, window_dates
from .phase3_metrics import EXPECTED_CHANNELS, GROUPS, article_topics, keywords, matches_keyword, scoped_news_days

API_SOURCE = "youtube_data_api_v3"
GROUP_LABELS = {"progressive": "진보", "conservative": "보수", "unclassified": "분류 유보"}
DOWNLOADS = {"markdown": "/downloads/weekly.md", "json": "/downloads/weekly.json"}
DATE_NOTE = "조회수·구독자 증감은 월요일 실측값 간 차이(7일 ±12시간) · 기사는 월요일~일요일(KST) 보도"


def closed_week(as_of):
    today = date.fromisoformat(as_of)
    end_boundary = today - timedelta(days=today.weekday())
    return (end_boundary - timedelta(days=7)).isoformat(), (end_boundary - timedelta(days=1)).isoformat()


def api_observations(snapshots, members, start, end):
    out = {}
    for row in snapshots:
        cid = row["channel_id"]
        stamp = row.get("collected_at")
        observed = row["date"]
        if (
            row.get("source") != API_SOURCE or cid not in members or not start <= observed <= end
            or day(stamp) != observed or not safe_url(row.get("source_url"), ["youtube.com"])
        ):
            continue
        key = (cid, observed)
        existing = out.get(key)
        if not existing or datetime.fromisoformat(stamp) > datetime.fromisoformat(existing["collected_at"]):
            out[key] = row
    return out


def deltas(observations, members, start, end, measure):
    expected = (date.fromisoformat(end) - date.fromisoformat(start)).days * 24
    tolerance = 12
    out = {}
    for cid in members:
        before = observations.get((cid, start), {})
        after = observations.get((cid, end), {})
        if before.get(measure) is None or after.get(measure) is None:
            continue
        elapsed = datetime.fromisoformat(after["collected_at"]) - datetime.fromisoformat(before["collected_at"])
        if abs(elapsed.total_seconds() / 3600 - expected) > tolerance:
            continue
        value = after[measure] - before[measure]
        # A view-count reset or deletion does not measure negative viewing.
        if measure != "views" or value >= 0:
            out[cid] = value
    return out


def ranked(members, values, *, limit=10, ascending=False, nonzero=False):
    items = sorted(values.items(), key=lambda item: (
        item[1] if ascending else -item[1], members[item[0]]["channel_name"], item[0],
    ))
    return [{
        "channel_id": cid,
        "channel_name": members[cid]["channel_name"],
        "political_orientation": members[cid]["political_orientation"],
        "value": value,
    } for cid, value in items[:limit] if value or not nonzero]


def weekly_media(ledger, scope, records, members, start, end):
    days = window_dates(start, end)
    journal = {
        date: row for date, row in scoped_news_days(ledger, scope, offset(end, 1)).items()
        if date >= start
        and row.get("collection_ok") is True and row.get("review_complete") is True
    }
    empty = {"verified_articles": None, "top_channels": None, "issues": None}
    if len(journal) != len(days):
        return len(journal), empty
    channels = defaultdict(set)
    for entry in journal.values():
        for cid, article_ids in entry["channel_article_ids"].items():
            if cid in members:
                channels[cid].update(article_ids)
    article_ids = set().union(*channels.values())
    if not article_ids <= records.keys() or any(
        not start <= day(records[aid]["published"]) <= end for aid in article_ids
    ):
        return len(journal), empty
    article_list = [records[aid] for aid in sorted(article_ids)]
    topics = []
    for topic, aliases in keywords(article_list).items():
        visible = [row for row in article_list if matches_keyword(article_topics(row), aliases)]
        if visible:
            topics.append({"topic": topic, "articles": len(visible)})
    topics.sort(key=lambda row: (-row["articles"], row["topic"]))
    return len(journal), {
        "verified_articles": len(article_ids),
        "top_channels": ranked(members, {cid: len(ids) for cid, ids in channels.items()}, nonzero=True),
        "issues": topics[:10],
    }


def weekly_quotes(quotes, records, members, start, end):
    approved = [
        quote for quote in quotes
        if quote.get("verification_status") == "verified"
        and quote.get("channel_id") in members and quote.get("reviewed_at")
    ]
    counts = {}
    for quote in approved:
        identity = quote["quote_id"]
        reviewed = day(quote.get("first_verified_at") or quote["reviewed_at"])
        counts[identity] = min(counts.get(identity, reviewed), reviewed)

    report_rows = []
    for quote in approved:
        sources = [
            records[aid] for aid in set(quote["related_articles"]) if aid in records
            and start <= day(records[aid]["published"]) <= end and not records[aid].get("dup_of")
            and records[aid].get("verification_status") == "verified"
            and safe_url(records[aid].get("source_url"))
        ]
        if not sources:
            continue
        first = min(sources, key=lambda row: (datetime.fromisoformat(row["published"]), row["id"]))
        report_rows.append({
            **{key: quote[key] for key in ("quote_id", "speaker_name", "channel_id", "quote_text")},
            "source_url": first["source_url"],
            "source_name": first["source_name"],
            "first_confirmed_report": first["published"],
            "outlet_count": len({row["press_id"] for row in sources}),
            "article_count": len(sources),
        })
    report_rows.sort(key=lambda row: (
        -row["outlet_count"], -row["article_count"],
        datetime.fromisoformat(row["first_confirmed_report"]), row["quote_id"],
    ))
    return {
        "new_verified_count": sum(start <= stamp <= end for stamp in counts.values()),
        "most_cited": report_rows[0] if report_rows else None,
        "source_scope": "확인된 기사 범위 내 주간 인용 매체 수",
    }


def weekly_report(master, snapshots, ledger, scope, articles, quotes, as_of, *, youtube_enabled=True):
    start, end = closed_week(as_of)
    boundary = offset(end, 1)
    members = {channel["channel_id"]: channel for channel in master if channel["included"]}
    observations = api_observations(snapshots, members, start, boundary) if youtube_enabled else {}
    views = deltas(observations, members, start, boundary, "views")
    subscribers = deltas(observations, members, start, boundary, "subscribers")
    market_complete = bool(len(members) == EXPECTED_CHANNELS and len(views) == len(members))
    subscriber_complete = market_complete and len(subscribers) == len(members)
    total = sum(views.values()) if market_complete else None
    top = sorted(views.values(), reverse=True)
    article_index = {article["id"]: article for article in articles}
    news_count, media = weekly_media(ledger, scope, article_index, members, start, end)
    daily_views = []
    if market_complete:
        for date_at_point in window_dates(start, end):
            daily = deltas(observations, members, date_at_point, offset(date_at_point, 1), "views")
            daily_views.append({"date": date_at_point, "views": sum(daily.values()) if len(daily) == len(members) else None})
    return {
        "schema_version": 1,
        "status": "ready" if market_complete else "awaiting_observations",
        "period": {"start": start, "end": end, "timezone": "Asia/Seoul", "measurement_end_date": boundary},
        "coverage": {
            "channels": len(members), "view_channels": len(views),
            "subscriber_channels": len(subscribers), "news_days": news_count,
        },
        "market": {
            "total_views_gain": total,
            "group_view_shares": {
                group: 100 * sum(value for cid, value in views.items()
                                 if members[cid]["political_orientation"] == group) / total
                if total else None for group in GROUPS
            },
            "top5_share": 100 * sum(top[:5]) / total if total else None,
            "top10_share": 100 * sum(top[:10]) / total if total else None,
            "top_view_channels": ranked(members, views) if market_complete else None,
            "top_subscriber_gains": ranked(members, {cid: n for cid, n in subscribers.items() if n > 0})
            if subscriber_complete else None,
            "top_subscriber_losses": ranked(members, {cid: n for cid, n in subscribers.items() if n < 0}, ascending=True)
            if subscriber_complete else None,
            "daily_views": daily_views,
        },
        "media": media if market_complete else {key: None for key in media},
        "quotes": weekly_quotes(quotes, article_index, members, start, end)
        if market_complete else {"new_verified_count": None, "most_cited": None},
        "downloads": DOWNLOADS if market_complete else None,
        "measurement_note": DATE_NOTE,
    }


def markdown(report):
    def number(value):
        return "미확보" if value is None else f"{value:,}" if isinstance(value, int) else f"{value:.1f}%"

    def plain(text):
        return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace(
            "\\", "\\\\"
        ).replace("|", "\\|").replace("[", "\\[").replace("]", "\\]").replace("\n", " ").replace("\r", "")

    period, market, media, quotes = (report[k] for k in ["period", "market", "media", "quotes"])
    lines = [
        "# 폴리튜브100 WATCH · 주간 결산", "",
        f"{period['start']} ~ {period['end']} (KST)", "", report["measurement_note"], "",
        "| 전체 조회수 증가 | 상위 5개 점유율 | 상위 10개 점유율 | 검증 기사 | 신규 검증 발언 |",
        "| ---: | ---: | ---: | ---: | ---: |",
        "| " + " | ".join(number(value) for value in (
            market["total_views_gain"], market["top5_share"], market["top10_share"],
            media["verified_articles"], quotes["new_verified_count"],
        )) + " |", "",
        " · ".join(f"{label} {number(market['group_view_shares'][group])}" for group, label in GROUP_LABELS.items()),
    ]
    for title, rows in (
        ("조회수 증가 상위", market["top_view_channels"]),
        ("구독자 증가 상위", market["top_subscriber_gains"]),
        ("구독자 감소 상위", market["top_subscriber_losses"]),
        ("뉴스언급 상위", media["top_channels"]),
    ):
        lines.extend(["", f"## {title}", ""])
        if rows:
            lines.extend(["| 순위 | 채널 | 수치 |", "| ---: | --- | ---: |", *(
                f"| {i} | {plain(row['channel_name'])} | {number(row['value'])} |" for i, row in enumerate(rows, 1)
            )])
        else:
            lines.append("자료 미확보" if rows is None else "해당 채널 없음")
    lines.extend(["", "## 이슈별 기사", ""])
    if media["issues"]:
        lines.extend(f"- {plain(issue['topic'])} {number(issue['articles'])}건" for issue in media["issues"])
    else:
        lines.append("자료 미확보" if media["issues"] is None else "해당 기사 없음")
    lines.extend(["", "## 확인된 기사 범위 내 최다 매체 인용", ""])
    if quotes["most_cited"]:
        quote = quotes["most_cited"]
        url = quote["source_url"].replace(" ", "%20").replace("(", "%28").replace(")", "%29")
        lines.extend([
            f"{plain(quote['speaker_name'])} · {quote['outlet_count']}개 매체 · {quote['article_count']}건",
            "", f"> “{plain(quote['quote_text'])}”", "", f"[{plain(quote['source_name'])} 원문]({url})",
        ])
    else:
        lines.append("확인된 인용 없음")
    return "\n".join(lines) + "\n"


def write_weekly_exports(target, report):
    """Publish current-week files only in the short-lived deployment output."""
    directory = target / "downloads"
    json_path = directory / "weekly.json"
    markdown_path = directory / "weekly.md"
    if report["status"] != "ready":
        for path in (json_path, markdown_path):
            path.unlink(missing_ok=True)
        return
    save(json_path, report)
    markdown_path.write_text(markdown(report), encoding="utf-8")
