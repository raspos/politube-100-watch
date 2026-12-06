"""Apply the service owner's recorded exception scope, with a safe unapproved default."""
import datetime as dt
from .common import DATA, load, now, save

WINDOW_DAYS = 21
STATE_ARTIFACT_DAYS = 7  # Included in the configured maximum retention period.
POLICY_URL = 'https://developers.google.com/youtube/terms/developer-policies#handling-youtube-data-and-content'

def authorization():
    record=load(DATA/'config.json',{}).get('youtube_exception',{})
    return record if record.get('status')=='user_confirmed' else {}

def aggregation_enabled():
    return authorization().get('cross_owner_aggregation') is True

def derived_enabled():
    return authorization().get('derived_metrics') is True

def retention(auth=None):
    auth=authorization() if auth is None else auth
    maximum=auth.get('max_total_retention_days')
    backup=STATE_ARTIFACT_DAYS
    if auth.get('state_artifact_retention_days',backup)!=backup:
        raise ValueError('State artifact retention must match the workflow')
    if isinstance(maximum,int) and not isinstance(maximum,bool) and maximum>backup:
        return maximum-backup,backup,maximum
    return WINDOW_DAYS,STATE_ARTIFACT_DAYS,30

def recent(rows, stamp=None, auth=None):
    end=dt.datetime.fromisoformat(stamp or now())
    window,_,maximum=retention(auth)
    # Allow for the interval between pruning and the 7-day artifact's creation.
    cutoff=end-dt.timedelta(days=window)+dt.timedelta(hours=1 if maximum>30 else 0)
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

def publication(payload, auth=None):
    auth=authorization() if auth is None else auth
    aggregate=auth.get('cross_owner_aggregation') is True
    derived=auth.get('derived_metrics') is True
    if not derived:
        for row in payload['channels']:
            for key in ['delta7','delta30','subscriber_growth','drawdown','observed_peak','views30','views_growth','views_per_subscriber','average_recent_video_views']:row[key]=None
        for summary in [payload['overview'],*payload.get('groups',{}).values()]:
            for key in ['subscriber_change','views30','views_change','delta30','delta_change','top5_share','top10_share','total_views_top5_share','total_views_top10_share','growing','declining']:summary[key]=None
        for item in payload['series']:
            for key in ['views','progressive','conservative','unclassified']:item[key]=None
    if not aggregate:
        for summary in [payload['overview'],*payload.get('groups',{}).values()]:
            for key in ['subscribers','total_views','video_count','subscriber_change','views30','views_change','delta30','delta_change','top5_share','top10_share','total_views_top5_share','total_views_top10_share','growing','declining']:summary[key]=None
        for item in payload['series']:
            for key in ['subscribers','total_views','views','progressive','conservative','unclassified']:item[key]=None
    window,backup,maximum=retention(auth)
    payload['youtube_policy']={'observation_window_days':window,'state_artifact_retention_days':backup,'max_total_retention_days':maximum,
        'cross_owner_aggregates_enabled':aggregate,'derived_metrics_enabled':derived,'long_term_authorization':maximum>30,
        'approval_status':auth.get('status','not_recorded'),'confirmation_date':auth.get('confirmation_date'),
        'confirmation_source':auth.get('confirmation_source'),'source_url':POLICY_URL,
        'reason':'운영자가 확인한 예외 승인 범위 적용' if aggregate or derived else '예외 승인 미등록 · 기본 제한 적용'}
    return payload
