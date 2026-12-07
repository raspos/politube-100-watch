"""Private loopback workbench for explicit quote promotion review."""
from __future__ import annotations

import argparse
import hashlib
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import re
import secrets
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.ai_quotes import article_fingerprint, publication_budget, report_quotes, validate_decision
from pipeline.common import DATA, ROOT, channels, digest, load, now, safe_url, save
from pipeline.quote_evidence import assess
from pipeline.review_promotions import anchored_date, prepare


ASSETS = Path(__file__).with_suffix('').with_name('quote_review_assets')
IDENTIFIER = re.compile(r'[a-f0-9]{24}')
DECISION_FILE = 'decisions.ready.json'
DRAFT_FILE = 'review-drafts.json'
FIELDS = {
    'reason': 250, 'speaker_name': 80, 'speaker_role': 8, 'channel_id': 24,
    'evidence_excerpt': 650, 'venue_evidence': 650, 'topic': 60, 'context_summary': 160,
    'spoken_date': 10, 'date_evidence': 650, 'context_proof': 650,
}
CONFIRMATIONS = ('confirm_broadcast', 'confirm_direct_original')
TERMINAL = ('approve', 'archive_only')


def checked_source_dir(source_dir, root=ROOT):
    cache = root.resolve() / '.cache'
    if cache.resolve() != cache:
        raise ValueError('검수 폴더는 저장소의 실제 .cache 하위여야 합니다.')
    source = source_dir.resolve()
    if cache not in source.parents:
        raise ValueError('검수 폴더는 저장소의 .cache 하위여야 합니다.')
    return source


class Workbench:
    def __init__(self, source, reviewer, *, data=DATA, master=None):
        self.source = source
        self.reviewer = reviewer.strip()
        if not self.reviewer or len(self.reviewer) > 80:
            raise ValueError('검토자 이름을 입력하세요. 최대 80자입니다.')
        self.data = data
        self.master = master if master is not None else channels()
        self.channel_names = {channel['channel_id']: channel['channel_name'] for channel in self.master}

    def private_file(self, name):
        target = self.source / name
        if target.is_symlink() or target.resolve().parent != self.source:
            raise ValueError('검수 자료 경로를 확인할 수 없습니다.')
        return target

    def review_state(self):
        state = load(self.private_file(DRAFT_FILE), {})
        if state and state.get('reviewer') != self.reviewer:
            raise ValueError('이 폴더에 다른 검토자의 기록이 있습니다. 기존 작업의 검토자 이름으로 실행하세요.')
        return state.get('drafts', {})

    def active(self):
        cache = load(self.data / 'processed/ai_quote_cache.json', {})
        active = {}
        for article in load(self.data / 'raw/articles.json', []):
            aid = article['id']
            record = cache.get(aid)
            if not isinstance(record, dict) or not IDENTIFIER.fullmatch(aid) or article.get('dup_of'):
                continue
            if not safe_url(article.get('source_url')) or record.get('article_fingerprint') != article_fingerprint(article):
                continue
            for proof in dict.fromkeys(record.get('pending_promotion_hashes', [])):
                if isinstance(proof, str) and IDENTIFIER.fullmatch(proof):
                    active[f'{aid}/{proof}'] = (article, record)
        return active

    def list_view(self):
        drafts = self.review_state()
        priorities = {
            row['key']: row for row in load(self.private_file('priority.json'), {}).get('queue', [])
            if isinstance(row, dict) and isinstance(row.get('key'), str) and type(row.get('priority')) is int
        }
        rows = []
        for key, (article, _) in self.active().items():
            priority = priorities.get(key, {})
            rows.append({
                'key': key,
                'title': article['title'],
                'outlet': article['source_name'],
                'published_at': article['published'],
                'packet_exists': (self.source / (article['id'] + '.json')).is_file(),
                'action': drafts.get(key, {}).get('action'),
                'priority': priority.get('priority'),
                'editorial_hold': priority.get('editorial_hold') is True,
            })
        rows.sort(key=lambda row: (row['priority'] is None, row['priority'] or 0))
        return {
            'reviewer': self.reviewer, 'queue': rows,
            'channels': [{'channel_id': key, 'channel_name': name} for key, name in self.channel_names.items()],
            'export_exists': self.private_file(DECISION_FILE).is_file(),
        }

    def source_proof(self, key, active):
        if key not in active:
            raise ValueError('후보가 변경되었거나 검토가 끝났습니다. 목록을 새로고침하세요.')
        article, record = active[key]
        aid, proof = key.split('/')
        packet = load(self.private_file(aid + '.json'), {})
        body = packet.get('body') or ''
        if (not body or packet.get('source_url') != article['source_url']
                or hashlib.sha256(body.encode()).hexdigest() != record.get('original_body_sha256')):
            return article, record, None, [], {}
        matches = [match for match in report_quotes(body) if digest(match.group(1) or match.group(2)) == proof]
        metadata = next((row for row in packet.get('candidates', []) if row.get('candidate_hash') == proof), {})
        return article, record, body, matches, metadata

    def item_view(self, key):
        drafts = self.review_state()
        article, record, body, matches, metadata = self.source_proof(key, self.active())
        ready = bool(body and matches)
        literal = (matches[0].group(1) or matches[0].group(2)) if ready else None
        contexts = [body[max(match.start()-500, 0):match.end()+500] for match in matches[:6]]
        candidate_channels = list(dict.fromkeys(article.get('channel_ids', []) + article.get('candidate_channel_ids', [])))
        proposed = {
            field: metadata[field] for field in FIELDS
            if field != 'reason' and isinstance(metadata.get(field), str)
        }
        return {
            'key': key, 'title': article['title'], 'outlet': article['source_name'],
            'published_at': article['published'], 'source_url': article['source_url'],
            'ready': ready, 'literal': literal, 'contexts': contexts,
            'occurrences': len(matches), 'draft': drafts.get(key), 'proposal': proposed,
            'candidate_channels': [self.channel_names[cid] for cid in candidate_channels if cid in self.channel_names],
            'model_results': metadata.get('model_results') or {},
            'disagreement_reason': metadata.get('disagreement_reason') or None,
            'lane': record.get('lane') or 'daily',
        }

    def decision_row(self, key, submitted, active, existing_quotes):
        article, _, body, matches, _ = self.source_proof(key, active)
        action = submitted.get('action')
        if action not in (*TERMINAL, 'hold'):
            raise ValueError('승인, 제외 또는 보류를 선택하세요.')
        row = {'article_id': article['id'], 'candidate_hash': key.split('/')[1], 'action': action}
        for field, limit in FIELDS.items():
            value = submitted.get(field, '')
            if not isinstance(value, str) or len(value) > limit:
                raise ValueError(f'입력 길이 또는 형식 오류: {field}')
            row[field] = value
        row.update({field: submitted.get(field) is True for field in CONFIRMATIONS})
        if action == 'hold':
            return row
        if not matches:
            raise ValueError('같은 기사 원문 해시를 확인한 뒤 승인하거나 제외할 수 있습니다.')
        if not row['reason'].strip():
            raise ValueError('검토 사유를 입력하세요.')
        if action == 'approve':
            if not all(row[field] for field in CONFIRMATIONS):
                raise ValueError('등록 채널의 해당 방송과 발언자 본인의 직접 발언 여부를 확인하세요.')
            literal = matches[0].group(1) or matches[0].group(2)
            if not row['topic'].strip():
                raise ValueError('주제를 입력하세요.')
            proof = {
                'speaker_name': row['speaker_name'], 'speaker_role': row['speaker_role'],
                'channel_id': row['channel_id'], 'related': True, 'direct': True,
                'speaker_evidence': row['evidence_excerpt'], 'venue_evidence': row['venue_evidence'],
            }
            if not validate_decision({'quote_text': literal}, proof, body, self.master):
                raise ValueError('발언자와 직인용이 함께 나오는 원문을 넣으세요. 출연자에게는 방송 출연 근거도 필요합니다.')
            row.update(medium='tracked_broadcast', direct=True, relay=False)
            outcome = assess(
                {'quote_text': literal, 'context': body, 'channels': self.master, 'published_at': article['published']},
                {**proof, 'speaker_proof': proof['speaker_evidence'], 'venue_proof': proof['venue_evidence'],
                 'medium': row['medium'], 'direct': row['direct'], 'relay': row['relay'], 'literal_exact': True,
                 'context_proof': row['context_proof']},
            )
            if not outcome['eligible']:
                raise ValueError('발언자, 등록 채널의 해당 방송, 발언 맥락을 원문에서 다시 확인하세요.')
            if not publication_budget(literal, article['id'], existing_quotes):
                raise ValueError('이 기사의 인용 한도를 넘겼습니다.')
            anchored_date(row, body, article)
            existing_quotes.append({'quote_text': literal, 'evidence_article_id': article['id']})
        return row

    def save_decision(self, key, submitted):
        drafts = self.review_state()
        active = self.active()
        quotes = load(self.data / 'review/quotes.json', [])
        row = self.decision_row(key, submitted, active, quotes)
        drafts[key] = {**row, 'saved_at': now()}
        save(self.private_file(DRAFT_FILE), {'reviewer': self.reviewer, 'drafts': drafts})
        self.private_file(DECISION_FILE).unlink(missing_ok=True)
        return {'action': row['action'], 'saved_at': drafts[key]['saved_at']}

    def export_decisions(self):
        drafts = self.review_state()
        active = self.active()
        quotes = load(self.data / 'review/quotes.json', [])
        # Already-applied decisions can stay in the draft history. Only an
        # active decision that passes today's gate can enter an apply file.
        ready = [
            self.decision_row(key, draft, active, quotes)
            for key, draft in drafts.items()
            if key in active and draft['action'] in TERMINAL
        ]
        if not ready:
            raise ValueError('적용할 승인·제외 기록이 없습니다.')
        output = self.private_file(DECISION_FILE)
        save(output, ready)
        return {
            'approve': sum(row['action'] == 'approve' for row in ready),
            'exclude': sum(row['action'] == 'archive_only' for row in ready),
            'file': str(output.relative_to(ROOT)),
            'source_dir': str(self.source.relative_to(ROOT)),
            'reviewer': self.reviewer,
        }


def handler_for(workbench, token):
    prefix = '/review/' + token + '/'
    routes = {
        '': ('index.html', 'text/html; charset=utf-8'),
        'review.css': ('review.css', 'text/css; charset=utf-8'),
        'review.js': ('review.js', 'text/javascript; charset=utf-8'),
    }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def respond(self, result, status=HTTPStatus.OK, content_type='application/json; charset=utf-8'):
            body = result if isinstance(result, bytes) else json.dumps(result, ensure_ascii=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('X-Robots-Tag', 'noindex, nofollow')
            self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
            self.send_header('Content-Security-Policy', "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            self.end_headers()
            self.wfile.write(body)

        def get_route(self):
            host = f'127.0.0.1:{self.server.server_port}'
            path = self.path.partition('?')[0]
            if self.headers.get('Host') != host or not path.startswith(prefix):
                self.respond({'error': '페이지를 찾을 수 없습니다.'}, HTTPStatus.NOT_FOUND)
                return None
            return path[len(prefix):]

        def do_GET(self):
            route = self.get_route()
            if route is None:
                return
            try:
                if route in routes:
                    file, kind = routes[route]
                    self.respond((ASSETS / file).read_bytes(), content_type=kind)
                elif route == 'api/queue':
                    self.respond(workbench.list_view())
                elif route.startswith('api/item/'):
                    self.respond(workbench.item_view(route.removeprefix('api/item/')))
                else:
                    self.respond({'error': '페이지를 찾을 수 없습니다.'}, HTTPStatus.NOT_FOUND)
            except ValueError as error:
                self.respond({'error': str(error)}, HTTPStatus.BAD_REQUEST)

        def do_POST(self):
            route = self.get_route()
            if route is None:
                return
            origin = f'http://127.0.0.1:{self.server.server_port}'
            if self.headers.get('Origin') != origin or self.headers.get_content_type() != 'application/json':
                self.respond({'error': '허용되지 않은 요청입니다.'}, HTTPStatus.FORBIDDEN)
                return
            try:
                size = int(self.headers.get('Content-Length', '0'))
                if not 0 < size <= 16384:
                    raise ValueError('검토 요청 크기가 올바르지 않습니다.')
                submitted = json.loads(self.rfile.read(size))
                if not isinstance(submitted, dict):
                    raise ValueError('검토 요청 형식이 올바르지 않습니다.')
                if route == 'api/decision':
                    self.respond(workbench.save_decision(submitted.get('key'), submitted))
                elif route == 'api/export':
                    self.respond(workbench.export_decisions())
                else:
                    self.respond({'error': '페이지를 찾을 수 없습니다.'}, HTTPStatus.NOT_FOUND)
            except (ValueError, TypeError) as error:
                self.respond({'error': str(error)}, HTTPStatus.BAD_REQUEST)

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-dir', type=Path, default=ROOT / '.cache/promotion-review')
    parser.add_argument('--reviewer', required=True)
    parser.add_argument('--port', type=int, default=0)
    parser.add_argument('--prepare', type=int, metavar='LIMIT',
                        help='Prepare exact-match original packets with the existing collector before opening the workbench.')
    args = parser.parse_args()
    try:
        source = checked_source_dir(args.source_dir)
        workbench = Workbench(source, args.reviewer)
        workbench.review_state()
        if args.prepare is not None:
            ready, attempted = prepare(source, args.prepare)
            print(f'원문 대조 자료 {ready}/{attempted}건', flush=True)
    except ValueError as error:
        parser.error(str(error))
    token = secrets.token_urlsafe(32)
    with HTTPServer(('127.0.0.1', args.port), handler_for(workbench, token)) as server:
        print(f'http://127.0.0.1:{server.server_port}/review/{token}/', flush=True)
        print('검수와 적용 파일 작성만 수행합니다. 종료하려면 Ctrl+C.', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
