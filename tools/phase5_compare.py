"""Compare fixed evidence policies on one untouched source-reviewed sample."""
import math
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.ai_quotes import IncompleteModelResult, PROFILES, call_model
from pipeline.common import DATA, digest, load, now, save
from pipeline.quote_evidence import PROMPT, SCHEMA, assess
from tools.phase5_sources import CACHE, earlier_ids

UPPER={'model':'gpt-6.2-sol','input':2,'output':10,'key':'OPENAI_API_KEY','effort':'low'}
PHASE='phase5-venue-facets-v1'


def metric(success,total):
    if not total:
        return {'numerator':0,'denominator':0,'rate':None,'wilson_95':None}
    p=success/total
    z=1.959963984540054
    denominator=1+z*z/total
    center=(p+z*z/(2*total))/denominator
    error=z*math.sqrt((p*(1-p)+z*z/(4*total))/total)/denominator
    return {'numerator':success,'denominator':total,'rate':p,
            'wilson_95':[max(0,center-error),min(1,center+error)]}


def checked(name, batch):
    args={'purpose':'phase5_'+name,'instructions':PROMPT,'schema':SCHEMA,'budget':.96}
    if name!='gemini':
        args['profile']=UPPER
    if name in ('confirm','referral'):
        args['instructions'] += '\n추출기의 판단은 가설이다. 누가 어느 방송에서 말했는지 출처로 독립 검증하고 근거가 없으면 뒤집어라.'
    try:
        return call_model('gemini' if name=='gemini' else 'openai',batch,**args)
    except IncompleteModelResult as e:
        rows=list(e.accepted)
        remaining=[row for row in batch if row['case_id'] not in {r['case_id'] for r in rows}]
        if not remaining or len(batch)==1:
            return rows
        partition=max(1,len(remaining)//2)
        for start in range(0,len(remaining),partition):
            rows.extend(checked(name,remaining[start:start+partition]))
        return rows


def stage(name, inputs):
    file=CACHE/('answers-'+name+'.json')
    entries=load(file,{})
    current=[c for c in inputs if c['case_id'] not in entries]
    for index in range(0,len(current),4):
        entries.update({r['case_id']:r for r in checked(name,current[index:index+4])})
        save(file,entries)
        print(name,len(entries),'/',len(inputs),flush=True)
    return entries


def compact(case):
    return {k:case[k] for k in ('case_id','quote_text','context','published_at','channels')}


def same_actor(first,second):
    return all(first.get(key)==second.get(key) for key in ('speaker_name','speaker_role','channel_id'))


def freeze(samples,labels):
    proof=DATA/'review/phase5_holdout.json'
    index={a['case_id']:a for a in samples}
    current=[index[ref['case_id']] for ref in labels]
    prior=earlier_ids()
    assert len({row['article_id'] for row in current})==len(current)
    assert not {row['article_id'] for row in current}&prior
    payload={'version':PHASE,'reference_kind':'AI source review; no human review','rows':[
        {**ref,'article_id':case['article_id'],'source_url':case['original_url'],'source_name':case['outlet'],
         'published_at':case['published_at'],'original_body_sha256':case['body_sha256'],
         'literal_digest':digest(case['quote_text'])}
        for ref,case in zip(labels,current)]}
    if proof.exists():
        if load(proof)['rows']!=payload['rows']:
            raise ValueError('holdout labels changed after freezing')
    else:
        payload['frozen_at']=now()
        save(proof,payload)
    return current


def run():
    ref=load(CACHE/'reference.json')
    if not ref:
        raise SystemExit('Freeze a source-reviewed reference before contacting measured models')
    source=load(CACHE/'candidates.json')
    cases=freeze(source,ref)
    by_id={r['case_id']:r for r in ref}
    positive=sum(r['eligible'] is True for r in ref)
    assert positive>0 and len(cases)>positive
    base=[compact(c) for c in cases]
    gemini=stage('gemini',base)
    upper=stage('upper',base)
    picked=[c for c in cases if assess(c,gemini.get(c['case_id'],{}))['eligible']]
    confirm=stage('confirm',[{**compact(c),'proposed_extraction':{
        k:gemini[c['case_id']].get(k) for k in ('speaker_name','speaker_role','channel_id','medium')}}
        for c in picked])
    observations = {name:[] for name in ('gemini','gemini_upper_verify','upper','rule_upper','cheap_screen_upper')}
    rule_pass=cheap_pass=0
    for case in cases:
        cid=case['case_id']
        first=gemini.get(cid,{})
        blind=upper.get(cid,{})
        second=confirm.get(cid,{})
        first_ok=assess(case,first)['eligible']
        blind_ok=assess(case,blind)['eligible']
        rule=case['possible_venue'] and case['direct_marker'] and not case['possible_alternative']
        cheap=first.get('direct') is True and first.get('medium') in ('tracked_broadcast','unclear')
        rule_pass+=bool(rule)
        cheap_pass+=bool(cheap)
        output = {'gemini':(first_ok,first),
                  'gemini_upper_verify':(first_ok and assess(case,second)['eligible'] and same_actor(first,second),second),
                  'upper':(blind_ok,blind),'rule_upper':(rule and blind_ok,blind),
                  'cheap_screen_upper':(cheap and blind_ok,blind)}
        for name,(proposed,answer) in output.items():
            gold=by_id[cid]
            correct=bool(proposed and gold['eligible'] and same_actor(answer,gold))
            observations[name].append((bool(proposed),correct))
    ledger=load(DATA/'processed/ai_usage.json',[])
    spends={stage:sum(r.get('actual_usd') or 0 for r in ledger if r.get('purpose')=='phase5_'+stage)
            for stage in ('gemini','upper','confirm')}
    estimated_costs={
        'gemini':spends['gemini'],'gemini_upper_verify':spends['gemini']+spends['confirm'],'upper':spends['upper'],
        'rule_upper':spends['upper']*rule_pass/len(cases),
        'cheap_screen_upper':spends['gemini']+spends['upper']*cheap_pass/len(cases),
    }
    results={}
    for name,observed in observations.items():
        proposals=sum(p for p,_ in observed)
        hits=sum(ok for _,ok in observed)
        results[name]={'precision':metric(hits,proposals),'recall':metric(hits,positive),
                       'model_cost_usd':estimated_costs[name],
                       'cost_per_true_eligible_usd':estimated_costs[name]/hits if hits else None,
                       'cost_basis':'prorated observed upper-model cost' if name in ('rule_upper','cheap_screen_upper') else 'observed comparison cost'}
    report={'version':PHASE,'checked_at':now(),'articles':len(cases),'positives':positive,'negatives':len(cases)-positive,
            'press_count':len({c['outlet'] for c in cases}),'reference':'AI original-source review; human review not performed',
            'models':{'gemini':PROFILES['gemini']['model'],'upper':UPPER['model']},
            'returned_cases':{'gemini':len(gemini),'upper':len(upper),'confirm':len(confirm)},
            'rule_routed':rule_pass,'cheap_routed':cheap_pass,'results':results,'total_comparison_cost_usd':sum(spends.values()),
            'automatic_release':False,'limit':'Focused source-reviewed set; small denominators and Wilson intervals, no population claim.'}
    save(DATA/'review/phase5_model_comparison.json',report)
    print('Measured articles',len(cases),'positive',positive,'cost USD',round(sum(spends.values()),6))


def exploratory_routing():
    """Report a post hoc routing check separately from the frozen comparison."""
    report_path=DATA/'review/phase5_model_comparison.json'
    report=load(report_path)
    reference=load(CACHE/'reference.json')
    cases=freeze(load(CACHE/'candidates.json'),reference)
    labels={row['case_id']:row for row in reference}
    gemini=load(CACHE/'answers-gemini.json')
    route=[]
    for case in cases:
        a=gemini.get(case['case_id'],{})
        if (a.get('direct') is True and a.get('medium')=='tracked_broadcast' and not a.get('relay')
                and a.get('channel_id') and a.get('speaker_name')):
            route.append({**compact(case),'proposed_extraction':{k:a[k] for k in ('speaker_name','speaker_role','channel_id','medium')}})
    verified=stage('referral',route)
    accepted=correct=0
    for case in cases:
        identity=case['case_id']
        final=verified.get(identity,{})
        if not assess(case,final)['eligible'] or not same_actor(final,gemini.get(identity,{})):
            continue
        accepted+=1
        correct+=bool(labels[identity]['eligible'] and same_actor(final,labels[identity]))
    expense=sum(row.get('actual_usd') or 0 for row in load(DATA/'processed/ai_usage.json',[]) if row.get('purpose')=='phase5_referral')
    report['exploratory_gemini_referral_upper']={
        'label':'Post hoc routing on the same fixed holdout; not an independent estimate of this routing.',
        'referred':len(route),'returned':len(verified),'precision':metric(correct,accepted),
        'recall':metric(correct,report['positives']),'additional_cost_usd':expense,
        'path_cost_usd':report['results']['gemini']['model_cost_usd']+expense,
        'released':0,
    }
    save(report_path,report)
    print('Exploratory referrals',len(route),'recovered',correct,'/',accepted,'additional USD',round(expense,6))


if __name__=='__main__':
    exploratory_routing() if '--exploratory-routing' in sys.argv else run()
