"""Copy only the existing GAEMI news API keys into repository Secrets, encrypted in memory."""
import base64
import json
from pathlib import Path
import re
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cache/admin-deps'))
from nacl import public
from configure_domain import github,REPO

def main():
    source=Path.home()/'OneDrive'/'바탕 화면'/'_Projects'/'gaemi-index'/'.env'
    values={}
    for line in source.read_text(encoding='utf-8-sig').splitlines():
        match=re.match(r'\s*(?:export\s+)?(NAVER_CLIENT_ID|NAVER_CLIENT_SECRET)\s*=\s*(.*)',line)
        if match:values[match[1]]=match[2].strip().strip(chr(34)+chr(39))
    if not all(values.get(k) for k in ['NAVER_CLIENT_ID','NAVER_CLIENT_SECRET']):raise SystemExit('Existing news credentials unavailable')
    session=github();base='https://api.github.com/repos/'+REPO+'/actions/secrets'
    response=session.get(base+'/public-key',timeout=20)
    if response.status_code!=200:raise SystemExit('Secret public key unavailable: HTTP '+str(response.status_code))
    key=response.json();box=public.SealedBox(public.PublicKey(base64.b64decode(key['key'])))
    for name in ['NAVER_CLIENT_ID','NAVER_CLIENT_SECRET']:
        encrypted=base64.b64encode(box.encrypt(values[name].encode())).decode()
        response=session.put(base+'/'+name,json={'key_id':key['key_id'],'encrypted_value':encrypted},timeout=20)
        if response.status_code not in [201,204]:raise SystemExit('Secret setup failed for '+name+': HTTP '+str(response.status_code))
        print(json.dumps({'secret_name':name,'configured':True}))

if __name__=='__main__':main()
