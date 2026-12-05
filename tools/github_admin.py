"""Use the existing Git credential helper in memory. Never print or persist credentials."""
import argparse
import json
import os
import subprocess
import requests

def main():
    p=argparse.ArgumentParser()
    p.add_argument('action',choices=['check','create','pages','status','collect'])
    args=p.parse_args()
    env={**os.environ,'GIT_TERMINAL_PROMPT':'0','GCM_INTERACTIVE':'Never'}
    result=subprocess.run(['git','credential','fill'],input='protocol=https\nhost=github.com\n\n',text=True,capture_output=True,env=env,timeout=30)
    if result.returncode:
        raise SystemExit('Git credential helper unavailable')
    credentials=dict(line.split('=',1) for line in result.stdout.splitlines() if '=' in line)
    token=credentials.get('password')
    if not token:raise SystemExit('Git authentication unavailable')
    session=requests.Session()
    session.headers.update({'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28'})
    base='https://api.github.com'
    owner='raspos';name='politube-100-watch';repo=f'{owner}/{name}'
    response=session.get(base+'/repos/'+repo,timeout=20)
    if args.action=='check':
        print(json.dumps({'repo_exists':response.status_code==200,'status_code':response.status_code}))
        return
    if args.action=='create':
        if response.status_code==404:
            response=session.post(base+'/user/repos',json={'name':name,'description':'databrew POLITUBE 100 WATCH — 정치 유튜브 데이터 현황판','private':False,'auto_init':False},timeout=20)
        if response.status_code not in [200,201]:
            raise SystemExit('Repository setup failed: HTTP '+str(response.status_code))
        obj=response.json();print(json.dumps({'full_name':obj['full_name'],'html_url':obj['html_url'],'default_branch':obj['default_branch']}))
    elif args.action=='pages':
        response=session.get(base+'/repos/'+repo+'/pages',timeout=20)
        method=session.put if response.status_code==200 else session.post
        response=method(base+'/repos/'+repo+'/pages',json={'build_type':'workflow'},timeout=20)
        print(json.dumps({'status_code':response.status_code,'html_url':response.json().get('html_url'),'build_type':response.json().get('build_type')}))
    elif args.action=='collect':
        response=session.post(base+'/repos/'+repo+'/actions/workflows/update.yml/dispatches',json={'ref':'main','inputs':{'collect':True}},timeout=20)
        print(json.dumps({'dispatch_accepted':response.status_code==204,'status_code':response.status_code}))
        if response.status_code!=204:raise SystemExit(1)
    elif args.action=='status':
        response=session.get(base+'/repos/'+repo+'/pages',timeout=20)
        pages=response.json() if response.status_code==200 else {}
        response=session.get(base+'/repos/'+repo+'/actions/runs',params={'per_page':3},timeout=20)
        runs=response.json().get('workflow_runs',[])
        print(json.dumps({'pages':{k:pages.get(k) for k in ['html_url','status','build_type','cname']},'runs':[{k:r.get(k) for k in ['id','event','status','conclusion','html_url','head_sha']} for r in runs]}))

if __name__=='__main__':main()
