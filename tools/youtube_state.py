"""Restore short-lived observation state from Actions, never from public Git history."""
import io
import os
from pathlib import Path
import sys
import zipfile
import requests
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import DATA,save
from pipeline.youtube_policy import prune

def restore():
    token=os.getenv('GITHUB_TOKEN');repo=os.getenv('GITHUB_REPOSITORY')
    if not token or not repo:
        print('State restore: local files only');prune();return
    session=requests.Session();session.headers.update({'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json'})
    base='https://api.github.com/repos/'+repo
    response=session.get(base+'/actions/artifacts',params={'per_page':100,'name':'politube-youtube-state'},timeout=30)
    if response.status_code!=200:raise ValueError('Artifact list HTTP '+str(response.status_code))
    candidates=[r for r in response.json().get('artifacts',[]) if r['name']=='politube-youtube-state' and not r['expired']]
    if not candidates:
        print('State restore: no previous observations');return
    record=max(candidates,key=lambda r:r['created_at'])
    response=session.get(base+'/actions/artifacts/'+str(record['id'])+'/zip',timeout=60)
    if response.status_code!=200:raise ValueError('Artifact download HTTP '+str(response.status_code))
    # Only these two JSON files can be restored. Never extract arbitrary ZIP paths.
    count=0
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        import json
        for entry in archive.infolist():
            if entry.filename not in ['snapshots.json','videos.json'] or entry.file_size>50_000_000:continue
            rows=json.loads(archive.read(entry))
            if not isinstance(rows,list):raise ValueError('Invalid state')
            save(DATA/'raw'/entry.filename,rows);count+=1
    prune();print('State restored:',count,'files')

if __name__=='__main__':
    try:restore()
    except Exception as error:
        # Signed artifact URLs and credentials must never be logged.
        print('State restore failed:',type(error).__name__);raise SystemExit(1)
