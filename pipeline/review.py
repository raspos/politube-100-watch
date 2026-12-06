"""Apply explicit source-review decisions to existing candidates."""
import argparse
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.common import DATA, channels, load, save, now
from pipeline.quotes import verified

def main():
    p=argparse.ArgumentParser()
    p.add_argument('kind',choices=['articles','quotes'])
    p.add_argument('decisions',type=Path)
    p.add_argument('--reviewer',required=True)
    args=p.parse_args()
    rows=load(DATA/('raw/articles.json' if args.kind=='articles' else 'review/quotes.json'),[])
    if args.kind=='quotes':
        rows+=load(DATA/'review/quote_candidates_private.json',[])
    key='id' if args.kind=='articles' else 'quote_id'
    index={r[key]:r for r in rows}
    known={c['channel_id'] for c in channels()}
    article_index={a['id']:a for a in load(DATA/'raw/articles.json',[])}
    for decision in load(args.decisions,[]):
        if decision[key] not in index:
            raise ValueError('decision must reference existing candidate')
        row=index[decision[key]]
        if args.kind=='articles':
            ids=decision.get('channel_ids',[])
            if not ids or not set(ids)<=known or decision.get('verification_status') not in ['verified','rejected']:
                raise ValueError('invalid relevance review')
            row.update(channel_ids=ids,verification_status=decision['verification_status'],reviewed_by=args.reviewer,reviewed_at=now())
        else:
            allowed=['speaker_name','channel_id','context_summary','topic','spoken_at','spoken_date_verified','attribution_verified',
                     'evidence_excerpt','speech_event_id','verification_status']
            row.update({k:decision[k] for k in allowed if k in decision})
            row.update(reviewed_by=args.reviewer,reviewed_at=now())
            if row.get('verification_status')=='verified' and not verified(row,article_index):
                raise ValueError('literal quotation, speaker, source, channel and attribution must be verified')
    if args.kind=='quotes':
        save(DATA/'review/quotes.json',[r for r in index.values() if r.get('verification_status')=='verified'])
        save(DATA/'review/quote_candidates_private.json',[r for r in index.values() if r.get('verification_status')!='verified'])
    else:
        save(DATA/'raw/articles.json',list(index.values()))
    print('Applied review decisions:',args.kind)

if __name__=='__main__':main()
