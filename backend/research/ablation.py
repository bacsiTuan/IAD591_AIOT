"""Prompt A/B/C study. B/C share ONE raw response; no DB/session/Telegram writes.
Default: dry run. --execute needs call/USD limits. --replay-calls scores saved A/B JSONL.
An old prompt bundle is explicit: {format: cars|slots, prompt:{system,user,schema}, provenance:{...}}.
"""
import argparse,asyncio,csv,hashlib,json,math,random,time
from collections import Counter
from copy import deepcopy
from pathlib import Path
from openai import AsyncOpenAI,Timeout
from research.benchmark import MODELS,cost,prepare_dataset,score,sha,summarize
from app.config import get_settings
from app.prompts import SYSTEM_PROMPT,USER_PROMPT,RESPONSE_SCHEMA
from app.services.vision import analyze_image,normalize_plate,normalize_slots,region_request

def load_prompt(path):
    bundle=json.loads(path.read_text(encoding='utf-8-sig'))
    if bundle.get('format') not in {'cars','slots'}:raise ValueError('Old prompt format must be cars or slots')
    p=bundle.get('prompt',{})
    if set(p)!={'system','user','schema'} or not isinstance(p['system'],str) or not isinstance(p['user'],str):raise ValueError('Invalid prompt bundle')
    if not isinstance(p['schema'],dict) or not {'name','strict','schema'}<=set(p['schema']):raise ValueError('Missing structured-output schema')
    provenance=bundle.setdefault('provenance',{'authenticity':'provided_unverified'})
    if provenance.get('authenticity') not in {'archived_git','reconstructed','provided_unverified'}:raise ValueError('Declare prompt provenance explicitly')
    if provenance['authenticity']=='archived_git':
        from research.prompt_archive import archive
        original=archive(provenance['commit'],provenance['path'])
        if original['prompt']!=p or original['format']!=bundle['format'] or original['provenance']['source_sha256']!=provenance['source_sha256']:
            raise ValueError('Archived prompt was modified or its Git provenance differs')
    return bundle

def minimal_adapter(raw,layout,format='cars'):
    ids=[r['slot'] for r in layout['slots']]
    slots={n:dict(slot=n,occupied=False,plate=None,confidence=0.,blocker=None,invalid=format=='slots') for n in ids}
    issues=[];seen=set()
    def target(item):
        n=item.get('slot')
        if type(n) is float and math.isfinite(n) and n.is_integer():n=int(n)
        if type(n) is not int or n not in slots:
            issues.append({'issue':'unassigned_prediction','reported_slot':n});return None
        return n
    entries=raw.get('slots' if format=='slots' else 'cars')
    if not isinstance(entries,list):raise ValueError('Model output list missing')
    for item in entries:
        if not isinstance(item,dict):raise ValueError('Malformed detection')
        n=target(item)
        if n is None:continue
        if n in seen:
            slots[n]['invalid']=True;issues.append({'issue':'collision_not_resolved','slot':n});continue
        seen.add(n)
        occupied=item.get('occupied') if format=='slots' else True
        if type(occupied) is not bool:
            slots[n]['invalid']=True;issues.append({'issue':'invalid_occupancy','slot':n});continue
        plate=item.get('plate')
        if plate is not None and not isinstance(plate,str):raise ValueError('Plate is not text/null')
        slots[n].update(occupied=occupied,plate=normalize_plate(plate),confidence=item.get('confidence',0),
                        blocker=item.get('blocker') if format=='slots' else None,invalid=False)
        if not occupied and plate:
            slots[n]['invalid']=True;issues.append({'issue':'plate_in_empty_slot','slot':n})
    if format=='cars':
        for item in raw.get('obstacles',[]) or []:
            n=target(item)
            if n is not None:
                text=item.get('description') or 'unspecified obstacle'
                slots[n]['blocker']=str(text) if not slots[n]['blocker'] else slots[n]['blocker']+', '+str(text)
    else:
        for n in ids:
            if n not in seen:issues.append({'issue':'missing_slot_entry','slot':n})
    return list(slots.values()),issues

def request_fingerprint(image,layout,prompt=None):
    system,user,schema=SYSTEM_PROMPT,USER_PROMPT,RESPONSE_SCHEMA;model_image=image;annotated=None
    if layout['configured']:system,user,schema,annotated,model_image=region_request(image,layout)
    if prompt:system,user,schema=prompt['system'],prompt['user'],prompt['schema']
    return {'original_jpeg_sha256':hashlib.sha256(image).hexdigest(),
        'model_image_sha256':hashlib.sha256(model_image).hexdigest(),
        'annotated_image_sha256':hashlib.sha256(annotated).hexdigest() if annotated else None,
        'prompt_sha256':hashlib.sha256(json.dumps([system,user,schema],sort_keys=True,ensure_ascii=False).encode()).hexdigest()}

def evaluate_source(source,label,layout,old_format):
    branches=['A'] if source['branch']=='A' else ['B','C'];rows=[]
    for branch in branches:
        started=time.perf_counter();raw=source.get('raw');issues=[];rules=[]
        result=dict(image=source['image'],repeat=source['repeat'],model=branch,branch=branch,
            actual_model=source['model'],source_response_id=(raw or {}).get('_inference',{}).get('response_id'),
            shared_call_key=source['call_key'],acquisition=source['acquisition'],cost_usd=source.get('pipeline_cost_usd'))
        try:
            if source['status']!='ok' or not isinstance(raw,dict):raise ValueError('No successful raw response')
            if branch=='C':slots=normalize_slots(raw,layout['slots'] if layout['configured'] else None,diagnostics=rules)
            else:slots,issues=minimal_adapter(raw,layout,old_format if branch=='A' else 'cars')
            measured=score(label,slots)
            if any(i['issue']=='unassigned_prediction' for i in issues):measured['scene_correct']=False
            result.update(status='ok',slots=slots,score=measured,adapter_issues=issues,rules=rules)
        except (ValueError,TypeError,KeyError) as exc:
            failed=score(label,[]);failed.update(scene_correct=False,slot_hits=0,plate_hits=0,blocker_hits=0,slot_exact=[False]*4,slot_class_correct=[False]*4)
            stage='provenance' if source.get('provenance_error') else 'provider' if source['status']!='ok' else 'adapter_or_postprocessor'
            result.update(status='failed',slots=[],score=failed,error_type=type(exc).__name__,failure_stage=stage,adapter_issues=issues,rules=rules)
        result['processing_seconds']=time.perf_counter()-started
        result['api_latency_seconds']=source.get('api_latency_seconds',source.get('latency_seconds',0))
        result['latency_seconds']=result['api_latency_seconds']+result['processing_seconds']
        rows.append(result)
    return rows

def write_outputs(output,calls,labels,layout,bundle):
    by_image={label['image']:label for label in labels};branch_rows=[]
    for source in calls:branch_rows.extend(evaluate_source(source,by_image[source['image']],layout,bundle['format']))
    with (output/'branches.jsonl').open('w',encoding='utf-8') as f:
        for row in branch_rows:f.write(json.dumps(row,ensure_ascii=False)+'\n')
    summarize(output,branch_rows,labels,['A','B','C'])
    (output/'ranking.csv').replace(output/'branch_metrics.csv')
    grouped={(r['image'],r['repeat'],r['branch']):r for r in branch_rows};transitions=[];scene_transitions=[]
    def kind(b,c):return 'corrected' if not b and c else 'introduced' if b and not c else 'unchanged_correct' if b else 'remaining_wrong'
    for label in labels:
        for repeat in range(3):
            b=grouped.get((label['image'],repeat,'B'));c=grouped.get((label['image'],repeat,'C'))
            if b is None or c is None:continue
            valid=b['status']=='ok' and c['status']=='ok'
            scene_transitions.append(dict(image=label['image'],repeat=repeat,
                transition=kind(b['score']['scene_correct'],c['score']['scene_correct']) if valid else 'not_evaluable_failure'))
            for index in range(4):
                transitions.append(dict(image=label['image'],repeat=repeat,slot=index+1,ground_truth=label[f's{index+1}'],
                    B_correct=b['score']['slot_exact'][index],C_correct=c['score']['slot_exact'][index],
                    transition=kind(b['score']['slot_exact'][index],c['score']['slot_exact'][index]) if valid else 'not_evaluable_failure',
                    B_output=json.dumps(b['slots'][index] if b['slots'] else None),C_output=json.dumps(c['slots'][index] if c['slots'] else None),
                    source_response_id=c['source_response_id'],rules=json.dumps(c['rules']),adapter_issues=json.dumps(b['adapter_issues'])))
    if transitions:
        with (output/'transitions.csv').open('w',newline='',encoding='utf-8-sig') as f:
            w=csv.DictWriter(f,fieldnames=list(transitions[0]));w.writeheader();w.writerows(transitions)
    def tally(rows):
        primary=[r for r in rows if r['repeat']==0];counts=Counter(r['transition'] for r in primary)
        wrong=counts['corrected']+counts['remaining_wrong'];right=counts['introduced']+counts['unchanged_correct']
        return dict(counts=counts,total=len(primary),corrected_fraction_of_initial_errors=counts['corrected']/wrong if wrong else None,
            introduced_fraction_of_initial_correct=counts['introduced']/right if right else None,
            net_corrected=counts['corrected']-counts['introduced'],unit='repeat 0 only; failures separately recorded')
    metrics=json.loads((output/'metrics.json').read_text(encoding='utf-8'))
    metrics['study']='prompt_ablation';metrics['branches']=metrics.pop('models')
    for item in metrics['branches']:
        item['branch']=item.pop('model')
        selected=[r for r in branch_rows if r['branch']==item['branch']]
        item['api_failures']=sum(r.get('failure_stage')=='provider' for r in selected)
        item['processing_failures']=sum(r.get('failure_stage')=='adapter_or_postprocessor' for r in selected)
        item['provenance_failures']=sum(r.get('failure_stage')=='provenance' for r in selected)
    metrics.update(slot_transitions=tally(transitions),scene_transitions=tally(scene_transitions),old_prompt_provenance=bundle['provenance'],
        incremental_study_cost_usd=sum(r.get('incremental_cost_usd') or 0 for r in calls),
        cost_unknown=any(r.get('incremental_cost_usd') is None for r in calls),
        B_C_share_raw_response=True,latency_basis='API plus measured branch processing; excludes camera/upload; C requires no extra API call')
    (output/'metrics.json').write_text(json.dumps(metrics,indent=2),encoding='utf-8')
    return metrics

def validate_source(row,fingerprints,model):
    key=(row['image'],row['branch'])
    if key not in fingerprints or row['model']!=model or type(row['repeat']) is not int or not 0<=row['repeat']<3:raise ValueError('Source key/model/repeat not in frozen study')
    if row.get('image_sha256')!=fingerprints[key]['original_jpeg_sha256']:raise ValueError('Source JPEG differs')
    if row['status']=='ok':
        meta=row['raw'].get('_inference',{})
        expected={**fingerprints[key],'requested_model':model,'resolved_model':model,'api_mode':'responses','reasoning_effort':'medium','max_output_tokens':4096}
        if any(meta.get(k)!=v for k,v in expected.items()):raise ValueError('Raw response prompt/image/model/API parameters differ')
        if not meta.get('response_id'):raise ValueError('Response ID missing')

def key_for(image,branch,repeat):return f'{image}:{branch}:{repeat}'

async def acquire(a,labels,layout,bundle,config,fingerprints):
    a.output.mkdir(parents=True,exist_ok=True);manifest=a.output/'run.json'
    if manifest.exists() and json.loads(manifest.read_text(encoding='utf-8'))!=config:raise ValueError('Study changed; resume refused')
    manifest.write_text(json.dumps(config,indent=2),encoding='utf-8')
    if a.split=='test':
        lock=a.dataset/'ablation_test_run.lock.json'
        entry={'output':str(a.output.resolve()),'config':config}
        if lock.exists() and json.loads(lock.read_text(encoding='utf-8'))!=entry:raise ValueError('Held-out ablation already belongs to a different logical run')
        if not lock.exists():lock.write_text(json.dumps(entry,indent=2),encoding='utf-8')
    log=a.output/'calls.jsonl';calls=[]
    if log.exists():calls=[json.loads(line) for line in log.read_text(encoding='utf-8').splitlines() if line]
    done=set();response_ids={};recorded={}
    def check_draw(row):
        if row.get('status')!='ok':return
        id=row['raw']['_inference']['response_id'];key=key_for(row['image'],row['branch'],row['repeat'])
        if id in response_ids and response_ids[id]!=key:raise ValueError('One provider response was reused as multiple independent draws')
        response_ids[id]=key
    for row in calls:
        validate_source(row,fingerprints,a.model)
        check_draw(row)
        if row['call_key'] in done:raise ValueError('Duplicate recorded call')
        done.add(row['call_key'])
        recorded[row['call_key']]=row
    candidates={}
    if a.reuse_new_run:
        original=json.loads((a.reuse_new_run/'run.json').read_text(encoding='utf-8'))
        for field in ['dataset_sha256','pipeline_sha256','api_mode','reasoning_effort','max_output_tokens','split']:
            if original.get(field)!=config[field]:raise ValueError(f'Model-ranking run differs: {field}')
        for line in (a.reuse_new_run/'calls.jsonl').read_text(encoding='utf-8').splitlines():
            row=json.loads(line)
            if row['model']!=a.model:continue
            row={**row,'branch':'B'};validate_source(row,fingerprints,a.model)
            check_draw(row)
            key=key_for(row['image'],'B',row['repeat'])
            if key in candidates:raise ValueError('Duplicate response in source ranking run')
            if key in recorded and recorded[key].get('raw')!=row.get('raw'):raise ValueError('A previously reused response changed in its source run')
            row['source_run_manifest_sha256']=sha(a.reuse_new_run/'run.json')
            row['source_run_path']=str(a.reuse_new_run.resolve())
            candidates[key]=row
    if a.replay_calls:
        for line in a.replay_calls.read_text(encoding='utf-8').splitlines():
            row=json.loads(line);validate_source(row,fingerprints,a.model);key=key_for(row['image'],row['branch'],row['repeat'])
            check_draw(row)
            if key in candidates:raise ValueError('Duplicate replay key')
            candidates[key]=row
    spent=sum(r.get('incremental_cost_usd') or 0 for r in calls);new_calls=0;client=None
    if a.execute:
        if any(r.get('incremental_cost_usd') is None for r in calls):raise ValueError('Prior billable usage unknown; review before more API calls')
        client=AsyncOpenAI(api_key=get_settings().openai_api_key,timeout=Timeout(240,connect=20),max_retries=0)
    tasks=[(label,branch,repeat) for label in labels for branch in ['A','B'] for repeat in range(3)]
    random.Random(591).shuffle(tasks)
    try:
        for label,branch,repeat in tasks:
            image=label['image'];key=key_for(image,branch,repeat)
            if key in done:continue
            candidate=candidates.get(key)
            if candidate:
                row=deepcopy(candidate);row['acquisition']='replayed' if a.replay_calls else 'reused_model_ranking'
                usage=(row.get('raw') or {}).get('_inference',{}).get('usage') or (row.get('failure_metadata') or {}).get('usage')
                row['incremental_cost_usd']=0;row['pipeline_cost_usd']=cost(usage,a.model)
                if row.get('status')=='failed' and a.replay_calls:row['pipeline_cost_usd']=cost((row.get('failure_metadata') or {}).get('usage'),a.model)
            elif not a.execute:continue
            else:
                if new_calls>=a.max_calls or spent>=a.max_usd:continue
                row=dict(image=image,branch=branch,repeat=repeat,model=a.model,image_sha256=fingerprints[(image,branch)]['original_jpeg_sha256'],acquisition='api')
                started=time.perf_counter()
                try:
                    _,raw=await analyze_image((a.dataset/'images'/image).read_bytes(),'image/jpeg',model=a.model,layout=layout,client=client,
                        api_mode='responses',reasoning_effort='medium',max_output_tokens=4096,
                        prompt_override=bundle['prompt'] if branch=='A' else None,postprocess=False)
                    row.update(status='ok',raw=raw,pipeline_cost_usd=cost(raw['_inference']['usage'],a.model),api_latency_seconds=raw['_inference']['api_latency_seconds'])
                except Exception as exc:
                    failure=getattr(exc,'metadata',None)
                    row.update(status='failed',failure_metadata=failure,error_type=type(exc).__name__,pipeline_cost_usd=cost((failure or {}).get('usage'),a.model))
                row['latency_seconds']=time.perf_counter()-started;row['incremental_cost_usd']=row['pipeline_cost_usd'];new_calls+=1
            row['call_key']=key
            provenance_error=None
            try:validate_source(row,fingerprints,a.model)
            except ValueError as exc:
                provenance_error=str(exc);row['status']='failed';row['provenance_error']=provenance_error
            if provenance_error is None:
                try:check_draw(row)
                except ValueError as exc:
                    provenance_error=str(exc);row['status']='failed';row['provenance_error']=provenance_error
            if row.get('api_latency_seconds') is None:row['api_latency_seconds']=(row.get('raw') or {}).get('_inference',{}).get('api_latency_seconds',row.get('latency_seconds',0))
            with log.open('a',encoding='utf-8') as f:f.write(json.dumps(row,ensure_ascii=False)+'\n')
            calls.append(row);done.add(key);spent+=row.get('incremental_cost_usd') or 0
            print(json.dumps(dict(image=image,branch=branch,repeat=repeat,acquisition=row['acquisition'],new_paid_calls=new_calls,new_study_cost_usd=spent)),flush=True)
            if provenance_error:raise ValueError(provenance_error+'; charged/raw attempt retained in calls.jsonl')
            if a.execute and row.get('incremental_cost_usd') is None:break
    finally:
        if client:await client.close()
    if calls:return write_outputs(a.output,calls,labels,layout,bundle)
    return {'complete':False,'acquired_calls':0}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--dataset',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--split',choices=['dev','test'],default='dev');p.add_argument('--model',choices=list(MODELS),default='gpt-5.4-mini-2026-03-17')
    p.add_argument('--old-prompt',type=Path,required=True);p.add_argument('--reuse-new-run',type=Path)
    modes=p.add_mutually_exclusive_group();modes.add_argument('--execute',action='store_true');modes.add_argument('--replay-calls',type=Path);modes.add_argument('--seal',action='store_true');modes.add_argument('--reuse-only',action='store_true')
    p.add_argument('--max-calls',type=int);p.add_argument('--max-usd',type=float);a=p.parse_args()
    try:
        labels,layout,hashes,pipeline=prepare_dataset(a.dataset,a.split);bundle=load_prompt(a.old_prompt)
        config=dict(study='prompt-ablation-v2',split=a.split,model=a.model,repeats=3,api_mode='responses',reasoning_effort='medium',max_output_tokens=4096,
            dataset_sha256=hashes,pipeline_sha256=pipeline,old_prompt_sha256=sha(a.old_prompt),old_prompt_provenance=bundle['provenance'],
            implementation_sha256={name:sha(Path(__file__).resolve().parent/name) for name in ['ablation.py','benchmark.py']},
            reuse_new_run_manifest_sha256=sha(a.reuse_new_run/'run.json') if a.reuse_new_run else None,
            execution_mode='offline_replay' if a.replay_calls else 'api_or_verified_reuse',
            prices_per_million=MODELS[a.model][:3],price_checked_at='2026-12-13')
        # JSON normalization keeps tuples consistent on resume/seal comparisons.
        config=json.loads(json.dumps(config))
        frozen=a.dataset/'ablation_frozen.json'
        if a.seal:
            if a.split!='test':raise ValueError('Seal the held-out test protocol after dataset freeze')
            if frozen.exists() or (a.dataset/'test_run.lock.json').exists() or (a.dataset/'ablation_test_run.lock.json').exists():raise ValueError('Seal must occur before any held-out calls; previous seal is not overwritten')
            frozen.write_text(json.dumps(config,indent=2),encoding='utf-8');print('Ablation protocol sealed; no API calls.');return
        if a.split=='test' and (not frozen.exists() or json.loads(frozen.read_text(encoding='utf-8'))!=config):raise ValueError('Ablation protocol not sealed or changed; do not tune on held-out results')
        fingerprints={(label['image'],branch):request_fingerprint((a.dataset/'images'/label['image']).read_bytes(),layout,bundle['prompt'] if branch=='A' else None)
                      for label in labels for branch in ['A','B']}
        if a.reuse_only and not a.reuse_new_run:raise ValueError('--reuse-only requires --reuse-new-run')
        print(json.dumps(dict(dry_run=not (a.execute or a.replay_calls or a.reuse_only),images=len(labels),A_calls=len(labels)*3,B_calls=len(labels)*3,C_extra_calls=0,
            old_prompt_provenance=bundle['provenance'],no_DB_or_Telegram=True,scope='A versus B changes prompt/output schema; B versus C measures product postprocessing'),indent=2))
        if a.execute and (not a.max_calls or a.max_calls<1 or not a.max_usd or not math.isfinite(a.max_usd) or a.max_usd<=0):p.error('Paid execution requires positive finite call/USD limits')
        if a.execute or a.replay_calls or a.reuse_only:
            result=asyncio.run(acquire(a,labels,layout,bundle,config,fingerprints));print(json.dumps({'complete':result['complete'],'results':str(a.output)},indent=2))
    except (ValueError,KeyError) as exc:raise SystemExit(str(exc)) from None
if __name__=='__main__':main()
