"""Measured market and news indicators with explicit coverage windows."""

import datetime as dt
import hashlib
import json
import math
import re
from collections import defaultdict

from .common import complete_sum, day, safe_url
from .metrics import change, offset, snapshot_at, unique_articles, window_dates
from .news_volume_scope import SELECTION_ID, SELECTION_LABEL

GROUPS = ("progressive", "conservative", "unclassified")

VOLUME_METHOD = "verified-news-volume-v2"
EXPECTED_CHANNELS = 100
EXPECTED_OUTLETS = 47


def interval_change(snapshots, cid, end, hours=24, tolerance_hours=3):
    """Compare the latest observation on end with one near its actual prior hour."""
    current = snapshot_at(snapshots, cid, end)
    if not current or current.get("views") is None:
        return None
    stamp = dt.datetime.fromisoformat(current["collected_at"])
    target = stamp - dt.timedelta(hours=hours)
    prior = [
        (abs((dt.datetime.fromisoformat(row["collected_at"]) - target).total_seconds()), row)
        for row in snapshots
        if row["channel_id"] == cid and row.get("source_url") and row.get("views") is not None
        and dt.datetime.fromisoformat(row["collected_at"]) < stamp
    ]
    if not prior:
        return None
    distance, baseline = min(prior, key=lambda item: item[0])
    value = current["views"] - baseline["views"]
    return value if distance <= tolerance_hours * 3600 and value >= 0 else None


def news_days(articles):
    """Index only reviewed articles, grouping by channel and KST publication date."""
    days = defaultdict(lambda: defaultdict(set))
    for article in unique_articles(articles):
        date = day(article["published"])
        for cid in article["channel_ids"]:
            days[cid][date].add(article["id"])
    return days


def enrich_rows(rows, snapshots, articles, quotes, date, enabled=True, *, youtube_date=None):
    observed_news = news_days(articles)
    observed = youtube_date or date
    quote_dates = defaultdict(list)
    for quote in quotes:
        quote_dates[quote["channel_id"]].append(day(quote["published_at"]))
    by_channel = defaultdict(list)
    for snapshot in snapshots:
        by_channel[snapshot["channel_id"]].append(snapshot)
    for row in rows:
        cid = row["channel_id"]
        own = sorted(by_channel[cid], key=lambda item: item["collected_at"])
        observed_peak = max(
            (s["subscribers"] for s in own if s["date"] <= observed and s.get("subscribers") is not None),
            default=None,
        )
        subscribers, views, videos = row["subscribers"], row["total_views"], row["video_count"]
        row.update(
            views24h=interval_change(own, cid, observed) if enabled else None,
            views7=change(own, cid, observed, 7, "views") if enabled else None,
            observed_drawdown=(subscribers / observed_peak - 1) * 100
            if enabled and observed_peak and subscribers is not None else None,
            news7=row["news"]["days7"],
            verified_quotes=len(quote_dates[cid]),
            total_views_per_subscriber=views / subscribers
            if enabled and views is not None and subscribers else None,
            average_video_views=views / videos if enabled and views is not None and videos else None,
            news_outlets30=row["news"]["outlets30"],
        )
        source_dates = {s["date"] for s in own} | set(observed_news[cid])
        history = []
        for date_at_point in sorted(d for d in source_dates if d <= date)[-90:]:
            current = snapshot_at(own, cid, date_at_point) or {}
            peak = max(
                (s["subscribers"] for s in own
                 if s["date"] <= date_at_point and s.get("subscribers") is not None),
                default=None,
            )
            current_subscribers = current.get("subscribers")
            count_to_date = sum(d <= date_at_point for d in quote_dates[cid])
            news_history = {}
            for days in (7, 30):
                window = window_dates(offset(date_at_point, 1 - days), date_at_point)
                found = set().union(*(observed_news[cid].get(d, set()) for d in window))
                news_history[f"news{days}"] = len(found) if found else None
            history.append({
                "date": date_at_point,
                "views24h": interval_change(own, cid, date_at_point) if enabled else None,
                "views7": change(own, cid, date_at_point, 7, "views") if enabled else None,
                "views30": change(own, cid, date_at_point, 30, "views") if enabled else None,
                "delta7": change(own, cid, date_at_point, 7, "subscribers") if enabled else None,
                "delta30": change(own, cid, date_at_point, 30, "subscribers") if enabled else None,
                "observed_peak": peak if enabled and current_subscribers is not None else None,
                "observed_drawdown": (current_subscribers / peak - 1) * 100
                if enabled and peak and current_subscribers is not None else None,
                "verified_quotes": count_to_date if quote_dates[cid] and
                date_at_point >= min(quote_dates[cid]) else None,
                **news_history,
            })
        row["momentum_history"] = history


def hhi(values):
    values = list(values)
    total = complete_sum(values)
    return sum((value / total * 100) ** 2 for value in values) if total else None


def market(rows, snapshots, enabled=True):
    selected = [row for row in rows if row["included"]]
    ids = {row["channel_id"] for row in selected}
    dates = sorted({s["date"] for s in snapshots if s["channel_id"] in ids})
    measures = ("views24h", "views7", "views30", "delta7", "delta30")
    complete = enabled and len(ids) == EXPECTED_CHANNELS
    total = complete_sum(row["total_views"] for row in selected) if complete else None
    views30 = complete_sum(row["views30"] for row in selected) if complete else None
    shares = {}
    for group in GROUPS:
        members = [row for row in selected if row["political_orientation"] == group]
        shares[group] = {
            "total_views": sum(row["total_views"] for row in members) / total * 100 if total else None,
            "views30": sum(row["views30"] for row in members) / views30 * 100 if views30 else None,
        }
    return {
        "views24h": complete_sum(row["views24h"] for row in selected) if complete else None,
        "views7": complete_sum(row["views7"] for row in selected) if complete else None,
        "views30": views30,
        "hhi_total_views": hhi(row["total_views"] for row in selected) if complete else None,
        "hhi_views30": hhi(row["views30"] for row in selected) if complete else None,
        "group_shares": shares,
        "observations": {"start": dates[0] if dates else None, "end": dates[-1] if dates else None, "dates": len(dates)},
        "coverage": {key: sum(row.get(key) is not None for row in selected) for key in measures},
        "subscriber_total_definition": "채널별 공개 구독자 합계 · 동일인의 중복 구독 포함",
        "hhi_definition": "조회수 점유율(%) 제곱 합 · 0~10,000",
    }


def cohort_id(master, registry_hash, coverage=None):
    coverage = coverage or {}
    scope = {
        "channels": sorted(
            (row["channel_id"], row["political_orientation"]) for row in master if row["included"]
        ),
        "registry": registry_hash,
        "query_plan": coverage.get("query_plan_sha256"),
        "query_limit": coverage.get("query_limit"),
        "selection": coverage.get("volume_selection"),
        "verification": SELECTION_ID,
        "method": VOLUME_METHOD,
    }
    return hashlib.sha256(json.dumps(scope, sort_keys=True).encode()).hexdigest()


def news_volume(ledger, scope, master, date):
    daily = {
        row["date"]: row for row in ledger
        if row.get("cohort_id") == scope and row["date"] < date
    }
    valid = {
        date: row["channel_article_ids"] for date, row in daily.items()
        if row.get("collection_ok") and row.get("review_complete")
    }
    baseline_dates = sorted(valid)[:30]
    baseline = (
        {"start": baseline_dates[0], "end": baseline_dates[-1], "dates": baseline_dates, "value": 100}
        if len(baseline_dates) == 30 else None
    )
    recent7 = window_dates(offset(date, -7), offset(date, -1))
    recent14 = window_dates(offset(date, -14), offset(date, -1))
    recent30 = window_dates(offset(date, -30), offset(date, -1))
    complete7 = all(d in valid for d in recent7)
    complete14 = all(d in valid for d in recent14)
    complete30 = all(d in valid for d in recent30)

    def article_ids(dates, ids):
        return set().union(*(valid[d].get(cid, []) for d in dates for cid in ids))

    def value(ids):
        baseline_mean = sum(len(article_ids([d], ids)) for d in baseline_dates) / 30 if baseline else None
        weekly_count = sum(len(article_ids([d], ids)) for d in recent7) if complete7 else None
        weekly_mean = weekly_count / 7 if weekly_count is not None else None
        return {
            "index7": weekly_mean / baseline_mean * 100
            if weekly_mean is not None and baseline_mean else None,
            "daily_average7": weekly_mean,
            "baseline_daily_average": baseline_mean,
            "days7": weekly_count,
            "days30": len(article_ids(recent30, ids)) if complete30 else None,
        }

    groups = {group: [] for group in ("all", *GROUPS)}
    for row in master:
        if row["included"]:
            groups["all"].append(row["channel_id"])
            groups[row["political_orientation"]].append(row["channel_id"])
    latest = daily[max(daily)] if daily else None
    latest_sample = None
    if latest is not None:
        candidates = len(latest["candidate_article_ids"]) if "candidate_article_ids" in latest else None
        pending = latest.get("pending_articles")
        latest_sample = {
            "date": latest["date"],
            "collection_ok": latest.get("collection_ok") is True,
            "candidates": candidates,
            "verified": len(set().union(*latest.get("channel_article_ids", {}).values())),
            "resolved": candidates - pending if candidates is not None and pending is not None else None,
            "pending": pending,
        }
    return {
        "name": "수집 뉴스언급량 지수 1.0",
        "cohort_id": scope,
        "baseline": baseline,
        "baseline_days": len(baseline_dates),
        "normal_days": len(valid),
        "normal_dates": sorted(valid),
        "selection": SELECTION_LABEL,
        "latest_sample": latest_sample,
        "complete_recent30": complete30,
        "complete_recent14": complete14,
        "recent_start": recent7[0],
        "recent_end": recent7[-1],
        "groups": {group: value(ids) for group, ids in groups.items()},
        "channels": {cid: value([cid]) for cid in groups["all"]},
        "comparison_article_ids": {
            cid: sorted(article_ids(recent30, [cid])) for cid in groups["all"]
        } if complete30 else {},
        "comparison_14_article_ids": sorted(article_ids(recent14, groups["all"])) if complete14 else [],
        "method": "최근 종료 7일 검증 기사 일평균 / 최초 정상 수집 30일 일평균 × 100",
        "missing_policy": "실패·미검증일 제외 · 수집 범위 변경 시 새 기준 기간 축적",
    }


def record_news_day(ledger, coverage, master, registry_hash, articles, stamp, observed_ids=None):
    """Freeze this run's exact channel/program sample for one closed KST date."""
    date = offset(day(stamp), -1)
    scope = cohort_id(master, registry_hash, coverage)
    ids = sorted(row["channel_id"] for row in master if row["included"])
    current_run = day(coverage.get("observed_at")) == day(stamp) and observed_ids is not None
    normal = bool(
        current_run and coverage.get("query_plan_sha256") and coverage.get("query_count", 0) > 0
        and coverage.get("volume_selection") == SELECTION_ID
        and coverage.get("failed_queries") == 0 and coverage.get("channel_count") == len(ids)
        and len(ids) == EXPECTED_CHANNELS and coverage.get("outlet_count") == EXPECTED_OUTLETS
    )
    article_index = {article["id"]: article for article in articles}
    candidate_ids = set()
    for aid in observed_ids or ():
        article = article_index.get(aid)
        if article and article.get("dup_of"):
            article = article_index.get(article["dup_of"])
        if article is None:
            normal = False
        elif day(article["published"]) == date:
            candidate_ids.add(article["id"])
    current = {
        "date": date,
        "collected_at": stamp,
        "cohort_id": scope,
        "collection_ok": normal,
        "registry_sha256": registry_hash,
        "query_plan_sha256": coverage.get("query_plan_sha256"),
        "verification_method": SELECTION_ID,
        "volume_selection": coverage.get("volume_selection"),
        "query_count": coverage.get("query_count") if current_run else None,
        "failed_queries": coverage.get("failed_queries") if current_run else None,
        "outlet_count": coverage.get("outlet_count") if current_run else None,
        "query_limit": coverage.get("query_limit"),
        "method": VOLUME_METHOD,
        "candidate_article_ids": sorted(candidate_ids),
        "member_ids": ids,
    }
    results = {(row["cohort_id"], row["date"]): dict(row) for row in ledger}
    existing = results.get((scope, date), {})
    if not existing.get("collection_ok"):
        results[(scope, date)] = current

    return refresh_news_review(
        sorted(results.values(), key=lambda row: (row["date"], row["cohort_id"])), articles
    )


def refresh_news_review(ledger, articles):
    """Update the status of the same sampled IDs as pending reviews are resolved."""
    article_index = {article["id"]: article for article in articles}
    output = []
    for original in ledger:
        row = dict(original)
        output.append(row)
        if row.get("method") != VOLUME_METHOD or row.get("volume_selection") != SELECTION_ID:
            continue
        period = row["date"]
        unresolved = 0
        confirmed = {cid: set() for cid in row["member_ids"]}
        for aid in row["candidate_article_ids"]:
            article = article_index.get(aid)
            review = article.get("volume_original_review", {}) if article else {}
            proof_valid = (
                article and day(article["published"]) == period and safe_url(article.get("source_url"))
                and review.get("method") == SELECTION_ID and review.get("checked_at")
                and re.fullmatch(r"[a-f0-9]{64}", review.get("original_body_sha256") or "")
            )
            if proof_valid and review.get("state") == "no_match":
                continue
            confirmed_members = set(review.get("channel_ids", [])) & set(confirmed)
            if not proof_valid or review.get("state") != "verified" or not confirmed_members:
                unresolved += 1
                continue
            for cid in confirmed_members:
                confirmed[cid].add(aid)
        row.update(
            review_complete=unresolved == 0,
            pending_articles=unresolved,
            channel_article_ids={cid: sorted(ids) for cid, ids in confirmed.items() if ids},
        )
    return output


def pending_volume_review(ledger, scope):
    """Queue freshest sampled originals first; reserve their recorded identities."""
    return list(dict.fromkeys(
        aid
        for row in reversed(ledger)
        if row.get("cohort_id") == scope and row.get("collection_ok") and not row.get("review_complete")
        for aid in row.get("candidate_article_ids", ())
    ))


def pearson(pairs):
    if len(pairs) < 3:
        return None
    xs, ys = zip(*pairs)
    mean_x, mean_y = sum(xs) / len(xs), sum(ys) / len(ys)
    denom = math.sqrt(
        sum((x - mean_x) ** 2 for x in xs) * sum((y - mean_y) ** 2 for y in ys)
    )
    return sum((x - mean_x) * (y - mean_y) for x, y in pairs) / denom if denom else None


KEYWORDS = {
    "비상계엄": ["비상계엄", "비상 계엄", "12·3 계엄", "12.3 계엄"],
    "탄핵": ["탄핵", "파면"],
    "사법개혁": ["사법개혁", "사법 개혁"],
    "검찰개혁": ["검찰개혁", "검찰 개혁", "공소취소", "공소 취소"],
    "특검": ["특검", "특별검사"],
    "선거": ["선거", "지방선거", "대통령 선거"],
    "부동산": ["부동산", "종부세", "주택"],
    "민생": ["민생", "물가", "가계부채"],
    "정치 유튜브": ["정치 유튜브", "유튜버", "정치유튜브"],
    "정당 갈등": ["당내 갈등", "계파 갈등", "징계", "공천"],
}
TOPIC_TERMS = re.compile(
    r"(?:^|[^가-힣])([가-힣]{2,10}(?:청문회|개혁안|정책안|공판|개헌|협상|개편안))(?=[^가-힣]|$)"
)


def keywords(articles):
    """Add recurring explicit topic terms from independent titles, without inferring entities."""
    found = defaultdict(lambda: {"articles": set(), "outlets": set()})
    for article in articles:
        for term in TOPIC_TERMS.findall(article["title"]):
            if any(alias.replace(" ", "") in term for aliases in KEYWORDS.values() for alias in aliases):
                continue
            found[term]["articles"].add(article["id"])
            found[term]["outlets"].add(article["press_id"])
    ranked = sorted(found, key=lambda term: (-len(found[term]["articles"]), term))
    recurring = {
        term: [term] for term in ranked
        if len(found[term]["articles"]) >= 3 and len(found[term]["outlets"]) >= 2
    }
    return {**KEYWORDS, **dict(list(recurring.items())[:30])}


def matches_keyword(text, aliases):
    return any(alias in text for alias in aliases)


def article_topics(article):
    return article["title"] + " " + (article.get("summary") or "")


def relations(rows, volume, articles, quotes, date, enabled=True):
    selected = [row for row in rows if row["included"]]
    comparable = volume.get("comparison_article_ids", {})
    ready = bool(
        enabled and volume["complete_recent30"] and len(selected) == EXPECTED_CHANNELS
        and all(row["views30"] is not None and row["subscribers"] is not None for row in selected)
        and all(row["channel_id"] in comparable for row in selected)
    )
    note = "최근 30일 실측과 뉴스 검증 기간 확보 후 표시 · 상관관계는 인과관계가 아님"
    if not ready:
        return {"enabled": False, "sample_size": 0, "views_news_r": None, "subscribers_news_r": None,
                "period": None, "points": [], "details": [], "note": note}
    indexed = {article["id"]: article for article in articles}
    all_comparable = [indexed[aid] for aid in set().union(*comparable.values())]
    relevant_keywords = keywords(all_comparable)
    points, details = [], []
    for row in selected:
        cid = row["channel_id"]
        hits = set(comparable[cid])
        records = [indexed[aid] for aid in hits]
        channel_quotes = [
            quote for quote in quotes
            if quote["channel_id"] == cid and hits.intersection(quote["related_articles"])
        ]
        counts = {
            topic: sum(matches_keyword(article_topics(a), aliases) for a in records)
            for topic, aliases in relevant_keywords.items()
        }
        topics = sorted((topic for topic in counts if counts[topic]), key=lambda t: (-counts[t], t))[:3]
        x, y = row["views30"], len(hits)
        points.append({"channel_id": cid, "name": row["channel_name"], "x": x, "y": y,
                       "size": row["subscribers"], "orientation": row["political_orientation"]})
        details.append({
            "channel_id": cid,
            "name": row["channel_name"],
            "news30": y,
            "news_per_million_views30": y / x * 1e6 if x else None,
            "citations_per_million_views30": len(channel_quotes) / x * 1e6 if x else None,
            "news_outlets30": len({article["press_id"] for article in records}),
            "topics": topics,
        })
    return {
        "enabled": True,
        "sample_size": len(points),
        "views_news_r": pearson([(point["x"], point["y"]) for point in points]),
        "subscribers_news_r": pearson([(point["size"], point["y"]) for point in points]),
        "period": {"start": offset(date, -30), "end": offset(date, -1)},
        "points": points,
        "details": details,
        "note": note,
    }


def issues(articles, quotes, date, volume, sample_records=None):
    observed = [
        article for article in unique_articles(articles)
        if offset(date, -14) <= day(article["published"]) <= date
    ]
    comparison_ids = set(volume.get("comparison_14_article_ids", []))
    comparison_rows = [
        article for article in (articles if sample_records is None else sample_records)
        if article["id"] in comparison_ids
    ]
    output = []
    for keyword, aliases in keywords(observed).items():
        matched = [a for a in observed if matches_keyword(article_topics(a), aliases)]
        sampled = [a for a in comparison_rows if matches_keyword(article_topics(a), aliases)]
        current = [a for a in matched if offset(date, -6) <= day(a["published"]) <= date]
        closed = [
            a for a in sampled if offset(date, -7) <= day(a["published"]) < date
        ]
        prior = [
            a for a in sampled if offset(date, -14) <= day(a["published"]) < offset(date, -7)
        ]
        matching_quotes = [
            q for q in quotes
            if offset(date, -6) <= day(q["published_at"]) <= date
            and matches_keyword(q["quote_text"] + " " + (q.get("topic") or ""), aliases)
        ]
        if not current and not matching_quotes and not closed:
            continue
        outlets = {a["press_id"] for a in current}
        channel_ids = {cid for a in current for cid in a["channel_ids"]}
        closed_outlets = {a["press_id"] for a in closed}
        closed_channels = {cid for a in closed for cid in a["channel_ids"]}
        surge = bool(
            volume.get("complete_recent14") and len(closed) >= 5 and len(closed_outlets) >= 3
            and len(closed_channels) >= 2 and len(prior) >= 3 and len(closed) >= len(prior) * 2
        )
        output.append({
            "keyword": keyword,
            "aliases": aliases,
            "today_articles": sum(day(a["published"]) == date for a in current),
            "articles7": len(current),
            "closed_articles7": len(closed) if volume.get("complete_recent14") else None,
            "prior7": len(prior) if volume.get("complete_recent14") else None,
            "channels": len(channel_ids),
            "quotes": len(matching_quotes),
            "outlets": len(outlets),
            "surge": surge,
            "article_ids": [a["id"] for a in current],
        })
    return sorted(output, key=lambda row: (-row["today_articles"], -row["articles7"], row["keyword"]))
