"""Single-host additive DNS configuration using the existing databrew domain helper.
Credentials remain in memory. Never modifies or deletes an existing DNS record.
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import requests

HOST='politube.databrew.co.kr'
TARGET='raspos.github.io'
REPO='raspos/politube-100-watch'

def existing_helper():
    sys.dont_write_bytecode=True
    path=Path.home()/'OneDrive'/'바탕 화면'/'_Projects'/'databrew-control'/'scripts/domains.py'
    spec=importlib.util.spec_from_file_location('databrew_domains',path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module

def github():
    env={**os.environ,'GIT_TERMINAL_PROMPT':'0','GCM_INTERACTIVE':'Never'}
    result=subprocess.run(['git','credential','fill'],input='protocol=https\nhost=github.com\n\n',text=True,capture_output=True,env=env,timeout=30)
    if result.returncode:raise SystemExit('Git authentication unavailable')
    fields=dict(s.split('=',1) for s in result.stdout.splitlines() if '=' in s)
    session=requests.Session()
    session.headers.update({'Authorization':'Bearer '+fields['password'],'Accept':'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28'})
    return session

def main():
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=['check','apply','https','status']);args=parser.parse_args()
    helper=existing_helper();env=helper.load_env()
    token=env.get('CLOUDFLARE_API_TOKEN');zone=env.get('CLOUDFLARE_ZONE_ID')
    if not token or not zone:raise SystemExit('Cloudflare credentials unavailable')
    api='https://api.cloudflare.com/client/v4/zones/'+zone
    code,body=helper.api(api,token)
    if code!=200 or body.get('result',{}).get('name')!='databrew.co.kr':raise SystemExit('Zone verification failed: HTTP '+str(code))
    code,body=helper.api(api+'/dns_records?name='+HOST,token)
    if code!=200 or not body.get('success'):raise SystemExit('DNS read failed: HTTP '+str(code))
    records=body['result']
    matching=[r for r in records if r['type']=='CNAME' and r['content'].rstrip('.')==TARGET and not r['proxied'] and r['ttl']==1]
    print(json.dumps({'zone_verified':True,'host':HOST,'existing_records':len(records),'matching_records':len(matching)}))
    if args.action=='check':return
    if records and len(matching)!=len(records):raise SystemExit('Existing DNS differs; preserved without modification')
    if args.action=='apply' and not records:
        code,body=helper.api(api+'/dns_records',token,'POST',{'type':'CNAME','name':HOST,'content':TARGET,'proxied':False,'ttl':1})
        if not body.get('success'):raise SystemExit('DNS create failed: HTTP '+str(code))
        r=body['result'];print(json.dumps({k:r[k] for k in ['type','name','content','proxied','ttl']}))
        # Preserve the existing helper's DNS-first provisioning order.
        print('DNS created. Await public propagation before assigning Pages hostname.')
        return
    session=github();base='https://api.github.com/repos/'+REPO+'/pages'
    if args.action=='apply':
        doh=requests.get('https://cloudflare-dns.com/dns-query',params={'name':HOST,'type':'CNAME'},headers={'Accept':'application/dns-json'},timeout=20)
        answers=[a.get('data','').rstrip('.') for a in doh.json().get('Answer',[]) if a.get('type')==5]
        if TARGET not in answers:raise SystemExit('DNS propagation pending; Pages hostname unchanged')
        response=session.put(base,json={'cname':HOST},timeout=20)
        if response.status_code not in [200,204]:raise SystemExit('Pages hostname failed: HTTP '+str(response.status_code))
        print('Pages hostname configured')
    if args.action in ['apply','https']:
        response=session.put(base,json={'https_enforced':True},timeout=20)
        print(json.dumps({'enforce_https_status':response.status_code,'enforce_https_success':response.status_code in [200,204]}))
    response=session.get(base,timeout=20)
    if response.status_code!=200:raise SystemExit('Pages read failed: HTTP '+str(response.status_code))
    obj=response.json();print(json.dumps({k:obj.get(k) for k in ['html_url','cname','https_enforced','https_certificate','status']}))

if __name__=='__main__':main()
