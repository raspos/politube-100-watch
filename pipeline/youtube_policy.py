"""API-key observations have no channel-owner authorization for long-term storage."""
import datetime as dt
from .common import DATA, load, now, save

WINDOW_DAYS = 21
STATE_ARTIFACT_DAYS = 7  # Oldest observation in any artifact remains under 30 days.
POLICY_URL = 'https://developers.google.com/youtube/terms/developer-policies#handling-youtube-data-and-content'

def recent(rows, stamp=None):
    end=dt.datetime.fromisoformat(stamp or now())
    cutoff=end-dt.timedelta(days=WINDOW_DAYS)
    out=[]
    for row in rows:
        try:collected=dt.datetime.fromisoformat(row['collected_at'].replace('Z','+00:00'))
        except (KeyError,TypeError,ValueError):continue
        if collected.tzinfo is not None and cutoff < collected <= end:out.append(row)
    return out

def prune():
    for name in ['snapshots','videos']:
        path=DATA/'raw'/f'{name}.json'
        if path.exists():save(path,recent(load(path,[])))

def publication(payload):
    """Expose raw per-channel values; hold cross-owner aggregates and derived metrics."""
    for row in payload['channels']:
        for key in ['delta7','delta30','subscriber_growth','drawdown','observed_peak','views30','views_growth','views_per_subscriber','average_recent_video_views']:
            row[key]=None
    for key in ['subscribers','subscriber_change','views30','views_change','delta30','delta_change','top5_share','top10_share','growing','declining']:
        payload['overview'][key]=None
    for item in payload['series']:
        for key in ['subscribers','views','progressive','conservative','unclassified']:item[key]=None
    payload['youtube_policy']={'observation_window_days':WINDOW_DAYS,'state_artifact_retention_days':STATE_ARTIFACT_DAYS,
        'cross_owner_aggregates_enabled':False,'derived_metrics_enabled':False,'long_term_authorization':False,
        'source_url':POLICY_URL,'reason':'채널별 API 원수치만 표시 · 소유자 승인 없는 장기 보존·합산·파생 지표 보류'}
    return payload
