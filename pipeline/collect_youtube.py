from __future__ import annotations
import os
import sys
import datetime as dt
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.common import DATA, ROOT, channels, day, digest, load, now, save, status

def parse_channel(item, stamp):
    stats = item.get('statistics', {})
    return {'channel_id': item['id'], 'date': day(stamp), 'collected_at': stamp,
            'subscribers': None if stats.get('hiddenSubscriberCount') or 'subscriberCount' not in stats else int(stats['subscriberCount']),
            'views': int(stats['viewCount']) if 'viewCount' in stats else None,
            'videos': int(stats['videoCount']) if 'videoCount' in stats else None,
            'observed_channel_name': item.get('snippet', {}).get('title'),
            'subscriber_precision': 'three_significant_figures', 'source': 'youtube_data_api_v3',
            'source_url': 'https://www.youtube.com/channel/' + item['id']}

def merge_snapshots(old, new):
    out = {(r['date'], r['channel_id']): r for r in old}
    out.update({(r['date'], r['channel_id']): r for r in new})
    return sorted(out.values(), key=lambda r: (r['date'], r['channel_id']))

def collect(repair_only=False):
    all_selected = [c for c in channels() if c['active_status'] == 'active' and c.get('included', True)]
    selected=all_selected
    if repair_only:
        current={r['channel_id']:r for r in load(DATA/'raw/snapshots.json',[]) if r['date']==day(now())}
        counts={c['channel_id']:sum(v['channel_id']==c['channel_id'] for v in load(DATA/'raw/videos.json',[])) for c in all_selected}
        selected=[c for c in all_selected if c['channel_id'] not in current or counts[c['channel_id']]<min(50,current[c['channel_id']].get('videos') or 0)]
    key = os.getenv('YOUTUBE_API_KEY')
    if repair_only and not selected:
        status('youtube','ok','보충 대상 없음 · 기존 관측 유지')
        return
    if not selected or not key:
        status('youtube', 'waiting', '채널 마스터 입력 대기' if not selected else 'YouTube API 키 연결 대기')
        return
    import requests
    calls, units, new, videos, errors = 0, 0, [], [], []
    resources = {'channels': 0, 'playlistItems': 0, 'videos': 0, 'search': 0}
    refreshed_samples=set()
    unavailable_items=0
    sample_shortfalls=[]
    session=requests.Session()
    stamp = now()
    def api(resource, params):
        nonlocal calls, units
        cache = ROOT / '.cache/youtube' / day(stamp) / (digest(resource + str(sorted(params.items()))) + '.json')
        if cache.exists():
            return load(cache)
        calls += 1
        units += 1
        resources[resource] += 1
        try:
            r = session.get('https://www.googleapis.com/youtube/v3/' + resource, params={**params, 'key': key}, timeout=20)
            if r.status_code != 200:
                try:
                    error=r.json().get('error',{});reasons=[e.get('reason') for e in error.get('errors',[])]+[e.get('reason') for e in error.get('details',[])]
                except (ValueError,TypeError):reasons=[]
                allowed={'quotaExceeded','dailyLimitExceeded','accessNotConfigured','keyInvalid','forbidden','ipRefererBlocked','API_KEY_INVALID','API_KEY_SERVICE_BLOCKED','API_KEY_HTTP_REFERRER_BLOCKED','SERVICE_DISABLED'}
                reason=next((x for x in reasons if x in allowed),'http_error')
                raise ValueError('YouTube HTTP ' + str(r.status_code) + ' ' + reason)
            payload = r.json()
        except requests.RequestException:
            raise ValueError('YouTube network error') from None
        save(cache, payload)
        save(DATA / 'raw/youtube' / day(stamp) / (digest(resource + str(sorted(params.items()))) + '.json'), payload)
        return payload
    for start in range(0, len(selected), 50):
        batch = selected[start:start+50]
        try:
            payload = api('channels', {'id': ','.join(c['channel_id'] for c in batch), 'part': 'snippet,statistics,contentDetails', 'maxResults': 50})
            returned = {i['id'] for i in payload.get('items', [])}
            errors.extend('channel_not_returned:' + c['channel_id'] for c in batch if c['channel_id'] not in returned)
            for item in payload.get('items', []):
                new.append(parse_channel(item, stamp))
                playlist = item.get('contentDetails', {}).get('relatedPlaylists', {}).get('uploads')
                if not playlist:
                    continue
                sample=[];page_received=False
                try:
                    token=None;seen_ids=set();seen_tokens=set()
                    for page_number in range(5):
                        params={'playlistId':playlist,'part':'contentDetails','maxResults':50}
                        if token:params['pageToken']=token
                        page=api('playlistItems',params);page_received=True
                        ids=list(dict.fromkeys(r['contentDetails']['videoId'] for r in page.get('items',[]) if r['contentDetails']['videoId'] not in seen_ids))
                        seen_ids.update(ids)
                        if ids:
                            vdata=api('videos',{'id':','.join(ids),'part':'snippet,statistics','maxResults':50})
                            returned_videos={v['id']:v for v in vdata.get('items',[])}
                            unavailable_items+=len(set(ids)-set(returned_videos))
                            for vid in ids:
                                v=returned_videos.get(vid)
                                if v is None:continue
                                sample.append({'video_id':v['id'],'channel_id':item['id'],'title':v['snippet']['title'],
                                    'published_at':v['snippet']['publishedAt'],'views':int(v['statistics']['viewCount']) if 'viewCount' in v.get('statistics',{}) else None,
                                    'likes':int(v['statistics']['likeCount']) if 'likeCount' in v.get('statistics',{}) else None,
                                    'comments':int(v['statistics']['commentCount']) if 'commentCount' in v.get('statistics',{}) else None,
                                    'collected_at':stamp,'source_url':'https://www.youtube.com/watch?v='+v['id']})
                                if len(sample)==50:break
                        token=page.get('nextPageToken')
                        if len(sample)>=50 or not token or token in seen_tokens:break
                        seen_tokens.add(token)
                    inventory=new[-1]['videos']
                    if inventory is not None and len(sample)<min(50,inventory):
                        # Upload playlists can be incomplete even when the channel counter is >=50.
                        # Confirm remaining public uploads using the documented channel search.
                        result=api('search',{'channelId':item['id'],'type':'video','order':'date','part':'snippet','maxResults':50})
                        present={v['video_id'] for v in sample}
                        extra=list(dict.fromkeys(r.get('id',{}).get('videoId') for r in result.get('items',[]) if r.get('id',{}).get('videoId') not in present))
                        extra=[v for v in extra if v]
                        if extra:
                            vdata=api('videos',{'id':','.join(extra),'part':'snippet,statistics','maxResults':50})
                            for v in sorted(vdata.get('items',[]),key=lambda v:v['snippet']['publishedAt'],reverse=True):
                                if v['snippet'].get('channelId',item['id'])!=item['id']:continue
                                sample.append({'video_id':v['id'],'channel_id':item['id'],'title':v['snippet']['title'],
                                    'published_at':v['snippet']['publishedAt'],'views':int(v['statistics']['viewCount']) if 'viewCount' in v.get('statistics',{}) else None,
                                    'likes':int(v['statistics']['likeCount']) if 'likeCount' in v.get('statistics',{}) else None,
                                    'comments':int(v['statistics']['commentCount']) if 'commentCount' in v.get('statistics',{}) else None,
                                    'collected_at':stamp,'source_url':'https://www.youtube.com/watch?v='+v['id']})
                            sample=sorted(sample,key=lambda v:v['published_at'],reverse=True)[:50]
                except ValueError as e:
                    errors.append(str(e))
                if page_received:
                    refreshed_samples.add(item['id']);videos.extend(sample)
                    inventory=new[-1]['videos']
                    if inventory is not None and len(sample)<min(50,inventory):sample_shortfalls.append(item['id'])
        except ValueError as e:
            errors.append(str(e))
    session.close()
    if new:
        save(DATA / 'raw/snapshots.json', merge_snapshots(load(DATA / 'raw/snapshots.json', []), new))
    if refreshed_samples:
        # Keep the current latest-upload sample for successfully refreshed channels.
        existing = {r['video_id']: r for r in load(DATA / 'raw/videos.json', []) if r['channel_id'] not in refreshed_samples}
        existing.update({r['video_id']: r for r in videos})
        save(DATA / 'raw/videos.json', list(existing.values()))
    status('youtube', 'partial' if errors and new else 'failed' if errors else 'ok',
           f'{len(new)}/{len(selected)}개 채널 수집 · 오류 {len(errors)}건', calls, units)
    save(DATA / 'review/youtube_errors.json', {'at': stamp, 'errors': errors})
    master={c['channel_id']:c for c in selected}
    comparison=[]
    for row in new:
        expected=master[row['channel_id']];external=expected.get('selection_observation',{})
        comparison.append({'channel_id':row['channel_id'],'master_name':expected.get('channel_name'),
            'api_name':row.get('observed_channel_name'),'external_subscribers':external.get('subscribers'),
            'external_date':external.get('source_date'),'external_source_url':external.get('source_url'),
            'api_subscribers':row.get('subscribers'),'api_collected_at':stamp})
    save(DATA / 'processed/youtube_comparison.json',comparison)
    current=[r for r in load(DATA/'raw/snapshots.json',[]) if r['date']==day(stamp) and r['channel_id'] in master] if not repair_only else [r for r in load(DATA/'raw/snapshots.json',[]) if r['date']==day(stamp) and r['channel_id'] in {c['channel_id'] for c in all_selected}]
    current_videos=load(DATA/'raw/videos.json',[])
    save(DATA / 'processed/youtube_collection.json',{'checked_at':stamp,'authentication_verified':bool(new),
        'scope':'repair_incomplete_samples' if repair_only else 'full_collection','channels_requested':len(all_selected),'channels_requested_this_run':len(selected),
        'channels_returned':len(current),'channels_returned_this_run':len(new),'subscribers_observed':sum(r['subscribers'] is not None for r in current),
        'views_observed':sum(r['views'] is not None for r in current),'video_counts_observed':sum(r['videos'] is not None for r in current),
        'latest_video_records':len(current_videos),'latest_video_channels':len({r['channel_id'] for r in current_videos}),
        'unavailable_video_items':unavailable_items,'unfilled_sample_channels':sample_shortfalls,
        'requests':calls,'quota_units':units,'requests_by_resource':resources,'error_count':len(errors),
        'quota_buckets_requested':{'general':calls-resources['search'],'search':resources['search']},
        'default_daily_quota_buckets':{'general':10000,'search':100},
        'default_daily_quota_reference':10000,'project_remaining_quota':None,
        'quota_note':'응답으로 남은 프로젝트 할당량은 확인할 수 없음. Cloud Console에서 별도 확인.',
        'cross_owner_statistic_totals_published':False})

if __name__ == '__main__':
    collect()
