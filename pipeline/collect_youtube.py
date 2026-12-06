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
            'subscriber_precision': 'three_significant_figures', 'source': 'youtube_data_api_v3',
            'source_url': 'https://www.youtube.com/channel/' + item['id']}

def merge_snapshots(old, new):
    out = {(r['date'], r['channel_id']): r for r in old}
    out.update({(r['date'], r['channel_id']): r for r in new})
    return sorted(out.values(), key=lambda r: (r['date'], r['channel_id']))

def collect():
    selected = [c for c in channels() if c['active_status'] == 'active' and c.get('included', True)]
    key = os.getenv('YOUTUBE_API_KEY')
    if not selected or not key:
        status('youtube', 'waiting', '채널 마스터 입력 대기' if not selected else 'YouTube API 키 연결 대기')
        return
    import requests
    calls, units, new, videos, errors = 0, 0, [], [], []
    stamp = now()
    def api(resource, params):
        nonlocal calls, units
        cache = ROOT / '.cache/youtube' / day(stamp) / (digest(resource + str(sorted(params.items()))) + '.json')
        if cache.exists():
            return load(cache)
        calls += 1
        units += 1
        try:
            r = requests.get('https://www.googleapis.com/youtube/v3/' + resource, params={**params, 'key': key}, timeout=20)
            if r.status_code != 200:
                raise ValueError('YouTube HTTP ' + str(r.status_code))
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
                try:
                    page = api('playlistItems', {'playlistId': playlist, 'part': 'contentDetails', 'maxResults': 50})
                    ids = [r['contentDetails']['videoId'] for r in page.get('items', [])]
                    if ids:
                        vdata = api('videos', {'id': ','.join(ids), 'part': 'snippet,statistics', 'maxResults': 50})
                        for v in vdata.get('items', []):
                            videos.append({'video_id': v['id'], 'channel_id': item['id'], 'title': v['snippet']['title'],
                                           'published_at': v['snippet']['publishedAt'], 'views': int(v['statistics']['viewCount']) if 'viewCount' in v.get('statistics', {}) else None,
                                           'collected_at': stamp, 'source_url': 'https://www.youtube.com/watch?v=' + v['id']})
                except ValueError as e:
                    errors.append(str(e))
        except ValueError as e:
            errors.append(str(e))
    if new:
        save(DATA / 'raw/snapshots.json', merge_snapshots(load(DATA / 'raw/snapshots.json', []), new))
    if videos:
        existing = {r['video_id']: r for r in load(DATA / 'raw/videos.json', [])}
        existing.update({r['video_id']: r for r in videos})
        save(DATA / 'raw/videos.json', list(existing.values()))
    status('youtube', 'partial' if errors and new else 'failed' if errors else 'ok',
           f'{len(new)}/{len(selected)}개 채널 수집 · 오류 {len(errors)}건', calls, units)
    if errors:
        save(DATA / 'review/youtube_errors.json', {'at': stamp, 'errors': errors})

if __name__ == '__main__':
    collect()
