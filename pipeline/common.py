from __future__ import annotations
import datetime as dt
import hashlib
import json
import pathlib
import re
import sys
from urllib.parse import urlsplit

ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
KST = dt.timezone(dt.timedelta(hours=9))
sys.path.insert(0, str(ROOT / 'vendor'))

def now():
    return dt.datetime.now(KST).isoformat(timespec='seconds')

def load(path, default=None):
    path = pathlib.Path(path)
    return json.loads(path.read_text(encoding='utf-8-sig')) if path.exists() else default

def save(path, data):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temp.replace(path)

def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()[:24]

def day(value):
    if not value:
        return None
    stamp = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    if stamp.tzinfo is None:
        raise ValueError('timezone required')
    return stamp.astimezone(KST).date().isoformat()

def safe_url(value, hosts=None):
    try:
        u = urlsplit(value or '')
        host = u.hostname or ''
        return u.scheme == 'https' and bool(host) and not u.username and not u.password and (not hosts or any(host == h or host.endswith('.' + h) for h in hosts))
    except ValueError:
        return False

def status(component, state, message, calls=0, quota=0, cost_krw=0):
    path = DATA / 'processed/status.json'
    data = load(path, {})
    previous = data.get(component, {})
    data[component] = {'state': state, 'message': message, 'checked_at': now(),
                       'last_success_at': now() if state == 'ok' else previous.get('last_success_at')}
    save(path, data)
    usage = load(DATA / 'processed/usage.json', [])
    usage.append({'at': now(), 'component': component, 'state': state, 'calls': calls, 'quota_units': quota, 'cost_krw': cost_krw})
    save(DATA / 'processed/usage.json', usage[-1000:])

FIELDS = ('channel_id', 'channel_name', 'channel_url', 'host_names', 'aliases', 'political_orientation',
          'classification_sources', 'classification_date', 'channel_type', 'search_keywords', 'exclusion_keywords', 'active_status')

def channels(rows=None):
    rows = load(DATA / 'channels.json', []) if rows is None else rows
    out, seen = [], set()
    for raw in rows:
        if any(k not in raw for k in FIELDS):
            raise ValueError('channel master missing required fields')
        c = dict(raw)
        cid = c['channel_id']
        if not re.fullmatch(r'UC[A-Za-z0-9_-]{22}', cid) or cid in seen:
            raise ValueError('invalid or duplicate channel_id')
        seen.add(cid)
        if not c['channel_name'] or not safe_url(c['channel_url'], ['youtube.com']):
            raise ValueError('invalid channel name/url')
        if urlsplit(c['channel_url']).path.rstrip('/') != '/channel/' + cid:
            raise ValueError('channel URL must match channel_id')
        for key in ['host_names', 'aliases', 'classification_sources', 'search_keywords', 'exclusion_keywords']:
            if not isinstance(c[key], list):
                raise ValueError('channel list field invalid: ' + key)
        if c['political_orientation'] not in ['progressive', 'conservative', 'unclassified']:
            raise ValueError('invalid political orientation')
        evidence = c['classification_sources']
        approved = bool(evidence and c.get('classification_date') and c.get('classification_reviewed_by') and c.get('classification_verified') is True)
        approved = approved and all(isinstance(e, dict) and e.get('title') and safe_url(e.get('url')) for e in evidence)
        source_groups = {e.get('orientation') for e in evidence if isinstance(e, dict) and e.get('orientation') in ['progressive', 'conservative']}
        if len(source_groups) > 1 or (source_groups and c['political_orientation'] not in source_groups):
            approved = False
            c['classification_conflict'] = True
        if not approved:
            c['political_orientation'] = 'unclassified'
        if c['active_status'] not in ['active', 'inactive', 'review']:
            raise ValueError('invalid active_status')
        if c['channel_type'] not in ['independent', 'party', 'politician', 'press', 'broadcaster']:
            raise ValueError('invalid channel_type')
        c['included'] = c['active_status'] == 'active' and c['channel_type'] == 'independent'
        out.append(c)
    return out

def pct(current, previous):
    return None if current is None or previous is None or previous == 0 else (current - previous) / abs(previous) * 100

def complete_sum(values):
    values = list(values)
    return sum(values) if values and all(v is not None for v in values) else None
