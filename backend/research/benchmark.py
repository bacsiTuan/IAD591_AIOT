"""Compare saved, human-labelled images without touching parking DB or Telegram.
Default is a dry run. Paid execution requires --execute and explicit call/USD limits.
Test split is locked to one logical run (resume in the same output directory).
"""
import argparse,asyncio,csv,hashlib,itertools,json,math,os,random,statistics,time
from pathlib import Path
os.environ['DATABASE_URL']='sqlite://'
os.environ['TELEGRAM_BOT_TOKEN']=''
os.environ['TELEGRAM_CHAT_ID']=''
from openai import AsyncOpenAI,Timeout
from app.config import get_settings
from app.services.vision import analyze_image

MODELS={
 'gpt-5.2-pro-2025-12-11':(21,None,168,'gpt-5.2-pro'),
 'gpt-5.4-2026-03-05':(2.5,.25,15,'gpt-5.4'),
 'gpt-5.4-mini-2026-03-17':(.75,.075,4.5,'gpt-5.4-mini'),
 'gpt-5.4-nano-2026-03-17':(.2,.02,1.25,'gpt-5.4-nano'),
}
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def canonical(value):return ''.join(c for c in (value or '').upper() if c.isalnum())
def edit_distance(a,b):
    row=list(range(len(b)+1))
    for i,x in enumerate(a,1):
        nxt=[i]
        for j,y in enumerate(b,1):nxt.append(min(nxt[-1]+1,row[j]+1,row[j-1]+(x!=y)))
        row=nxt
    return row[-1]
def wilson(s,n):
    if not n:return [None,None]
    z=1.959963984540054;p=s/n;d=1+z*z/n
    return [(p+z*z/(2*n)-z*math.sqrt(p*(1-p)/n+z*z/(4*n*n)))/d,
            (p+z*z/(2*n)+z*math.sqrt(p*(1-p)/n+z*z/(4*n*n)))/d]
def score(label,slots):
    by_id={s['slot']:s for s in slots};classes=[];exact=[];plate_hits=plate_n=chars=edits=blocker_n=blocker_hits=false_blockers=0
    for i in range(1,5):
        truth=label[f's{i}'];r=by_id.get(i,{})
        category='car' if truth.startswith('car:') else 'blocker' if truth.startswith('blocker:') else 'empty'
        predicted='invalid' if r.get('invalid') else 'car' if r.get('occupied') else 'blocker' if r.get('blocker') else 'empty'
        classes.append(category==predicted)
        match=category==predicted
        if truth.startswith('car:'):
            value=truth.partition(':')[2]
            if value=='?':match=match and not r.get('plate')
            else:
                expected=canonical(value);got=canonical(r.get('plate')) if r.get('occupied') and not r.get('invalid') else ''
                plate_n+=1;plate_hits+=expected==got;chars+=len(expected);edits+=edit_distance(expected,got)
                match=match and expected==got
        exact.append(match)
        blocker_n+=category=='blocker';blocker_hits+=category=='blocker' and bool(r.get('blocker'))
        false_blockers+=category!='blocker' and bool(r.get('blocker'))
    return dict(scene_correct=all(exact),slot_exact=exact,slot_class_correct=classes,slot_hits=sum(classes),slot_n=4,plate_hits=plate_hits,plate_n=plate_n,
                plate_chars=chars,plate_edits=edits,blocker_n=blocker_n,blocker_hits=blocker_hits,false_blockers=false_blockers)
def cost(usage,model):
    if not usage:return None
    inp=usage.get('input_tokens',usage.get('prompt_tokens'));out=usage.get('output_tokens',usage.get('completion_tokens'))
    if inp is None or out is None:return None
    details=usage.get('input_tokens_details',usage.get('prompt_tokens_details')) or {};cached=details.get('cached_tokens',0)
    ir,cr,orr,_=MODELS[model]
    if cached and cr is None:return None
    return ((inp-cached)*ir+cached*(cr or 0)+out*orr)/1e6
def mcnemar(a,b):
    ab=sum(x and not y for x,y in zip(a,b));ba=sum(y and not x for x,y in zip(a,b));n=ab+ba
    return {'a_only':ab,'b_only':ba,'p_exact':min(1,2*sum(math.comb(n,i) for i in range(min(ab,ba)+1))/(2**n)) if n else 1}

def prepare_dataset(dataset,split):
    with (dataset/'labels.csv').open(encoding='utf-8-sig',newline='') as f:all_labels=list(csv.DictReader(f))
    if len({r['image'] for r in all_labels})!=len(all_labels):raise ValueError('Duplicate image labels')
    for label in all_labels:
        if Path(label['image']).name!=label['image'] or not label['image'].endswith('.jpg'):raise ValueError('Invalid image filename')
        if any(not v or not (v=='empty' or v.startswith('car:') or v.startswith('blocker:')) for v in [label[f's{i}'] for i in range(1,5)]):raise ValueError('Incomplete human labels')
    labels=[r for r in all_labels if r['split']==split]
    if not labels:raise ValueError('No human-labelled images in selected split')
    layout=json.loads((dataset/'layout.json').read_text(encoding='utf-8'))
    if layout.get('mode')!='fixed':raise ValueError('Fixed-space evaluation requires fixed mode')
    hashes={'labels.csv':sha(dataset/'labels.csv'),'layout.json':sha(dataset/'layout.json'),
            **{f'images/{r["image"]}':sha(dataset/'images'/r['image']) for r in all_labels}}
    pipeline_root=Path(__file__).resolve().parents[1]/'app'
    pipeline={s:sha(pipeline_root/s) for s in ['services/vision.py','prompts.py']}
    if split=='test':
        frozen=dataset/'frozen.json'
        if not frozen.exists() or json.loads(frozen.read_text())!={'files':hashes,'pipeline':pipeline}:raise ValueError('Test data or pipeline not frozen, or changed')
        if len(labels)!=90:raise ValueError('The planned held-out test requires 90 independent scenes')
    return labels,layout,hashes,pipeline

def summarize(output,records,labels,models):
    primary={};summary=[];primary_complete={}
    for model in models:
        all_rows=[r for r in records if r['model']==model];first={r['image']:r for r in all_rows if r['repeat']==0}
        primary_complete[model]=all(label['image'] in first for label in labels)
        primary[model]=[bool(first.get(label['image'],{}).get('score',{}).get('scene_correct',False)) for label in labels]
        scores=[first.get(label['image'],{}).get('score') or score(label,[]) for label in labels]
        # API errors are failures, not all-empty predictions. Preserve GT denominators.
        for label,s in zip(labels,scores):
            row=first.get(label['image'])
            if not row or row.get('status')!='ok':s.update(scene_correct=False,slot_hits=0,plate_hits=0,blocker_hits=0,slot_exact=[False]*4,slot_class_correct=[False]*4)
        def ratio(n,d):
            denominator=sum(s[d] for s in scores);return sum(s[n] for s in scores)/denominator if denominator else None
        success=sum(primary[model]);n=len(labels);costs=[r['cost_usd'] for r in all_rows if r.get('cost_usd') is not None]
        mean_cost=statistics.mean(costs) if len(costs)==len(all_rows) and all_rows else None
        latencies=sorted(r['latency_seconds'] for r in all_rows);stable=0
        for label in labels:
            repeats=[r for r in all_rows if r['image']==label['image']]
            # Ignore confidence: stability means identical presence, identity and blocker presence.
            keys=[[(s['slot'],bool(s.get('occupied')),canonical(s.get('plate')),bool(s.get('blocker'))) for s in r.get('slots',[])] for r in repeats if r['status']=='ok']
            stable+=len(keys)==3 and keys[0]==keys[1]==keys[2]
        ready=primary_complete[model]
        item=dict(model=model,images=n,primary_attempted_images=len(first),primary_complete=ready,attempts=len(all_rows),scene_accuracy=success/n if ready else None,wilson95=wilson(success,n) if ready else [None,None],
            slot_accuracy=ratio('slot_hits','slot_n') if ready else None,plate_exact=ratio('plate_hits','plate_n') if ready else None,cer=ratio('plate_edits','plate_chars') if ready else None,
            blocker_recall=ratio('blocker_hits','blocker_n') if ready else None,false_blockers=sum(s['false_blockers'] for s in scores) if ready else None,
            api_failures=sum(r['status']!='ok' for r in all_rows),latency_median=statistics.median(latencies) if latencies else None,
            latency_p90=latencies[max(0,math.ceil(.9*len(latencies))-1)] if latencies else None,
            mean_cost_usd=mean_cost,cost_per_correct_scan_usd=mean_cost/(success/n) if ready and mean_cost is not None and success else None,
            cost_1440_scans_usd=1440*mean_cost if mean_cost is not None else None,three_repeat_stability=stable/n if len(all_rows)==n*3 else None,
            conditions={condition:{'images':sum(l['lighting']==condition for l in labels),'attempted':sum(l['lighting']==condition and l['image'] in first for l in labels),
                'correct':sum(primary[model][i] for i,l in enumerate(labels) if l['lighting']==condition)} for condition in ['L1','L2','L3','L4']})
        summary.append(item)
    comparison_ready=all(primary_complete.values()) and all(r['mean_cost_usd'] is not None and r['attempts']==len(labels)*3 for r in summary)
    for a in summary:
        a['pareto']=(not any(b['scene_accuracy']>=a['scene_accuracy'] and b['mean_cost_usd']<=a['mean_cost_usd'] and (b['scene_accuracy']>a['scene_accuracy'] or b['mean_cost_usd']<a['mean_cost_usd']) for b in summary)) if comparison_ready else None
    pairs=[{'a':a,'b':b,**mcnemar(primary[a],primary[b])} for a,b in itertools.combinations(models,2)] if all(primary_complete.values()) else []
    previous=0
    for index,pair in enumerate(sorted(pairs,key=lambda p:p['p_exact'])):
        previous=max(previous,min(1,pair['p_exact']*(len(pairs)-index)));pair['p_holm']=previous
    result={'primary':'Repeat 0 only; images are the independent units. Other repeats measure stability. Failures are incorrect, never dropped.',
            'complete':len(records)==len(labels)*len(models)*3,'paired_tests_available':all(primary_complete.values()),'price_checked_at':'2026-12-13','price_basis':'Published Standard rates; not an invoice; no regional/long-context uplift assumed',
            'models':summary,'mcnemar_exact_holm':pairs}
    (output/'metrics.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    fields=[k for k in summary[0] if k not in ('conditions','wilson95')]
    with (output/'ranking.csv').open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore');w.writeheader();w.writerows(summary)

async def run(args,labels,layout,config):
    if not args.max_calls or not args.max_usd:raise SystemExit('--execute requires --max-calls and --max-usd. USD stop is checked after each response, not a provider spending cap.')
    args.output.mkdir(parents=True,exist_ok=True);manifest=args.output/'run.json'
    if manifest.exists() and json.loads(manifest.read_text())!=config:raise SystemExit('Run configuration changed; cannot resume')
    manifest.write_text(json.dumps(config,indent=2),encoding='utf-8')
    if args.split=='test':
        lock=args.dataset/'test_run.lock.json'
        if lock.exists() and json.loads(lock.read_text())['output']!=str(args.output.resolve()):raise SystemExit('The held-out test already belongs to another logical run; resume its output directory')
        if not lock.exists():lock.write_text(json.dumps({'output':str(args.output.resolve()),'config':config}),encoding='utf-8')
    records=[];log=args.output/'calls.jsonl'
    if log.exists():records=[json.loads(line) for line in log.read_text(encoding='utf-8').splitlines() if line]
    done={(r['image'],r['model'],r['repeat']) for r in records};spent=sum(r.get('cost_usd') or 0 for r in records)
    if any(r.get('cost_usd') is None for r in records):raise SystemExit('A previous attempt has unknown billable usage. Review it before resuming paid requests.')
    client=AsyncOpenAI(api_key=get_settings().openai_api_key,timeout=Timeout(240,connect=20),max_retries=0)
    try:
        tasks=[(label,model,repeat) for label in labels for model in args.models for repeat in range(3)]
        random.Random(591).shuffle(tasks);new_calls=0
        for label,model,repeat in tasks:
            if (label['image'],model,repeat) in done:continue
            if new_calls>=args.max_calls or spent>=args.max_usd:break
            image=args.dataset/'images'/label['image'];started=time.perf_counter()
            row={'image':label['image'],'model':model,'repeat':repeat,'image_sha256':sha(image)}
            try:
                slots,raw=await analyze_image(image.read_bytes(),'image/jpeg',model=model,layout=layout,client=client,
                    api_mode='responses',reasoning_effort='medium',max_output_tokens=4096)
                row.update(status='ok',slots=slots,raw=raw,score=score(label,slots),cost_usd=cost(raw['_inference']['usage'],model))
            except Exception as exc:
                failure=getattr(exc,'metadata',None)
                row.update(status='failed',error_type=type(exc).__name__,failure_metadata=failure,
                           cost_usd=cost((failure or {}).get('usage'),model))
            row['latency_seconds']=time.perf_counter()-started
            with log.open('a',encoding='utf-8') as f:f.write(json.dumps(row,ensure_ascii=False)+'\n')
            records.append(row);new_calls+=1;spent+=row.get('cost_usd') or 0
            print(json.dumps({'image':label['image'],'model':model,'repeat':repeat,'status':row['status'],'recorded_cost_usd':spent}),flush=True)
            if row.get('cost_usd') is None:break # unknown billable usage is not treated as free
        if records:summarize(args.output,records,labels,args.models)
    finally:await client.close()

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--dataset',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--split',choices=['dev','test'],default='dev');p.add_argument('--models',nargs='+',choices=list(MODELS),default=list(MODELS))
    p.add_argument('--execute',action='store_true');p.add_argument('--max-calls',type=int);p.add_argument('--max-usd',type=float)
    args=p.parse_args()
    try:labels,layout,hashes,pipeline=prepare_dataset(args.dataset,args.split)
    except ValueError as e:raise SystemExit(str(e)) from None
    config={'split':args.split,'models':args.models,'repeats':3,'api_mode':'responses','reasoning_effort':'medium','max_output_tokens':4096,
            'dataset_sha256':hashes,'pipeline_sha256':pipeline,
            'prices':{m:{'input':MODELS[m][0],'cached':MODELS[m][1],'output':MODELS[m][2],'source':f'https://developers.openai.com/api/docs/models/{MODELS[m][3]}'} for m in args.models},
            'prices_checked_at':'2026-12-13','originals':'Unmodified saved JPEGs. Product region_request consistently re-encodes model input and adds a second annotated image.'}
    print(json.dumps({'dry_run':not args.execute,'images':len(labels),'planned_paid_calls':len(labels)*len(args.models)*3,'models':args.models,
        'required_api':'Responses for ALL comparison models; same product prompts, schema, preprocessing and normalize_slots',
        'no_parking_or_telegram_writes':True,'limits':'Call cap + post-response USD circuit breaker; one call can exceed remaining USD limit'},indent=2))
    if args.execute:
        if not args.max_calls or not args.max_usd or args.max_calls<1 or not math.isfinite(args.max_usd) or args.max_usd<=0:p.error('Positive finite call and USD limits required')
        asyncio.run(run(args,labels,layout,config))

if __name__=='__main__':main()
