import asyncio,csv,json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest
from research.ablation import (minimal_adapter,evaluate_source,write_outputs,request_fingerprint,
    validate_source,load_prompt,acquire,key_for)
from research.benchmark import prepare_dataset
from research.prompt_archive import archive,extract

MODEL='gpt-5.4-mini-2026-03-17'
def layout():return {'configured':False,'mode':'fixed','slots':[{'slot':i,'name':f'P{i}','points':None} for i in range(1,5)]}
def car(n,plate,x,confidence=.9):return dict(slot=n,plate=plate,x_center=x,confidence=confidence)
def source(image,raw,branch='B',repeat=0):
    return dict(image=image,branch=branch,repeat=repeat,model=MODEL,status='ok',raw=raw,call_key=key_for(image,branch,repeat),
                acquisition='fixture_replay',pipeline_cost_usd=.01,incremental_cost_usd=0,api_latency_seconds=2)
def label(image='scene.jpg',**slots):
    return dict(image=image,lighting='L1',split='dev',**{f's{i}':slots.get(f's{i}','empty') for i in range(1,5)})

def test_minimal_adapter_never_falls_back_to_x_or_deduplicates_identity():
    raw={'cars':[car(0,'A',.37),car(1,'B',.1),car(1,'C',.4)]}
    slots,issues=minimal_adapter(raw,layout())
    assert slots[0]['invalid'] and not slots[1]['occupied']
    assert {r['issue'] for r in issues}=={'collision_not_resolved','unassigned_prediction'}
    raw={'cars':[car(1,'A',.1),car(2,'A',.4)]}
    slots,_=minimal_adapter(raw,layout());assert slots[0]['plate']==slots[1]['plate']=='A'

def test_same_raw_response_exposes_corrections_and_new_errors(tmp_path):
    labels=[label('correct.jpg',s2='car:A'),label('introduced.jpg',s1='car:A',s2='car:B')]
    raw1={'cars':[car(0,'A',.37)],'_inference':{'response_id':'same-B-C-1'}}
    raw2={'cars':[car(1,'A',.12,.1),car(2,'A',.37,.9)],'_inference':{'response_id':'same-B-C-2'}}
    calls=[source(labels[i]['image'],deepcopy(raw),branch,repeat) for i,raw in enumerate([raw1,raw2]) for branch in ['A','B'] for repeat in range(3)]
    original=deepcopy(calls)
    result=write_outputs(tmp_path,calls,labels,layout(),{'format':'cars','provenance':{'authenticity':'provided_unverified'}})
    assert calls==original and result['B_C_share_raw_response']
    assert result['slot_transitions']['counts']['corrected']==1
    assert result['slot_transitions']['counts']['introduced']==1
    assert result['complete'] and result['incremental_study_cost_usd']==0
    rows=[json.loads(line) for line in (tmp_path/'branches.jsonl').read_text().splitlines()]
    assert next(r for r in rows if r['branch']=='C' and r['image']=='correct.jpg')['rules'][0]['rule']=='coordinate_fallback'
    assert all(r['source_response_id'].startswith('same-B-C') for r in rows)

def test_source_reuse_rejects_different_image_prompt_or_parameters():
    fp=request_fingerprint(b'image',layout());fingerprints={('scene.jpg','B'):fp}
    raw={'cars':[],'_inference':{**fp,'requested_model':MODEL,'resolved_model':MODEL,'api_mode':'responses',
        'reasoning_effort':'medium','max_output_tokens':4096,'response_id':'r1'}}
    row=source('scene.jpg',raw);row['image_sha256']=fp['original_jpeg_sha256']
    validate_source(row,fingerprints,MODEL)
    for field,value in [('prompt_sha256','wrong'),('model_image_sha256','wrong'),('reasoning_effort','low')]:
        changed=deepcopy(row);changed['raw']['_inference'][field]=value
        with pytest.raises(ValueError):validate_source(changed,fingerprints,MODEL)

def test_archived_prompt_is_genuine_git_but_not_claimed_as_missing_ordered_prompt(tmp_path):
    bundle=archive('42f6202');path=tmp_path/'old.json';path.write_text(json.dumps(bundle),encoding='utf-8')
    assert bundle['format']=='cars' and 'not the earlier ordered-slot' in bundle['provenance']['limitation']
    assert load_prompt(path)==bundle
    bundle['prompt']['system']='changed';path.write_text(json.dumps(bundle),encoding='utf-8')
    with pytest.raises(ValueError):load_prompt(path)
    with pytest.raises(KeyError):extract('raise RuntimeError("never execute")')

def test_slots_schema_adapter_preserves_missing_and_duplicate_slots_as_errors():
    raw={'slots':[dict(slot=1,occupied=False,plate=None),dict(slot=1,occupied=True,plate='A')]}
    rows,issues=minimal_adapter(raw,layout(),'slots')
    assert all(r['invalid'] for r in rows)

def test_paid_acquisition_uses_only_A_and_B_calls_and_resumes_without_more_calls(tmp_path,monkeypatch):
    dataset=tmp_path/'data';dataset.mkdir();(dataset/'images').mkdir();(dataset/'images'/'scene.jpg').write_bytes(b'image')
    labels=[label()];bundle={'format':'cars','prompt':{'system':'old','user':'old','schema':{}},'provenance':{'authenticity':'provided_unverified'}}
    fingerprints={('scene.jpg',branch):request_fingerprint(b'image',layout(),bundle['prompt'] if branch=='A' else None) for branch in ['A','B']}
    calls=[]
    async def fake(image,content_type,**kw):
        branch='A' if kw['prompt_override'] else 'B';calls.append(branch)
        assert kw['postprocess'] is False
        raw={'cars':[],'_inference':{**fingerprints[('scene.jpg',branch)],'requested_model':MODEL,'resolved_model':MODEL,
            'api_mode':'responses','reasoning_effort':'medium','max_output_tokens':4096,'response_id':f'{branch}-{len(calls)}',
            'usage':{'input_tokens':100,'output_tokens':10},'api_latency_seconds':.1}}
        return [],raw
    class Client:
        async def close(self):pass
    monkeypatch.setattr('research.ablation.analyze_image',fake);monkeypatch.setattr('research.ablation.AsyncOpenAI',lambda **kw:Client())
    a=SimpleNamespace(dataset=dataset,output=tmp_path/'results',split='dev',model=MODEL,execute=True,replay_calls=None,
                      reuse_new_run=None,max_calls=6,max_usd=1)
    config={'fixture':True}
    result=asyncio.run(acquire(a,labels,layout(),bundle,config,fingerprints))
    assert result['complete'] and calls.count('A')==calls.count('B')==3 and len(calls)==6
    again=asyncio.run(acquire(a,labels,layout(),bundle,config,fingerprints))
    assert again['complete'] and len(calls)==6
    assert result['branches'][1]['mean_cost_usd']==result['branches'][2]['mean_cost_usd']

def test_verified_ranking_reuse_is_free_and_rejects_duplicate_draws(tmp_path,monkeypatch):
    dataset=tmp_path/'data';dataset.mkdir();(dataset/'images').mkdir();(dataset/'images'/'scene.jpg').write_bytes(b'image')
    labels=[label()];bundle={'format':'cars','provenance':{'authenticity':'provided_unverified'}}
    fp=request_fingerprint(b'image',layout());fingerprints={('scene.jpg','B'):fp}
    ranking=tmp_path/'ranking';ranking.mkdir()
    config={'dataset_sha256':{'image':'fixture'},'pipeline_sha256':{'vision':'fixture'},'api_mode':'responses',
            'reasoning_effort':'medium','max_output_tokens':4096,'split':'dev'}
    (ranking/'run.json').write_text(json.dumps(config))
    rows=[]
    for repeat in range(3):
        rows.append(dict(image='scene.jpg',model=MODEL,repeat=repeat,status='ok',image_sha256=fp['original_jpeg_sha256'],
            raw={'cars':[],'_inference':{**fp,'requested_model':MODEL,'resolved_model':MODEL,'api_mode':'responses',
                'reasoning_effort':'medium','max_output_tokens':4096,'response_id':f'B-{repeat}','api_latency_seconds':.2,
                'usage':{'input_tokens':100,'output_tokens':10}}}))
    (ranking/'calls.jsonl').write_text('\n'.join(json.dumps(r) for r in rows))
    def forbidden(**kw):raise AssertionError('Reuse must not initialize a provider client')
    monkeypatch.setattr('research.ablation.AsyncOpenAI',forbidden)
    a=SimpleNamespace(dataset=dataset,output=tmp_path/'result',split='dev',model=MODEL,execute=False,replay_calls=None,
        reuse_new_run=ranking,max_calls=None,max_usd=None)
    result=asyncio.run(acquire(a,labels,layout(),bundle,config,fingerprints))
    assert not result['complete'] and result['incremental_study_cost_usd']==0
    assert result['branches'][0]['scene_accuracy'] is None and result['branches'][0]['primary_attempted_images']==0
    assert not result['paired_tests_available']
    assert result['slot_transitions']['counts']['unchanged_correct']==4
    calls=[json.loads(r) for r in (a.output/'calls.jsonl').read_text().splitlines()]
    assert len(calls)==3 and all(r['source_run_manifest_sha256'] for r in calls)
    rows[1]['raw']['_inference']['response_id']='B-0'
    (ranking/'calls.jsonl').write_text('\n'.join(json.dumps(r) for r in rows))
    a.output=tmp_path/'bad-result'
    with pytest.raises(ValueError,match='multiple independent draws'):asyncio.run(acquire(a,labels,layout(),bundle,config,fingerprints))

def test_unknown_billable_usage_stops_and_resume_cannot_silently_retry(tmp_path,monkeypatch):
    dataset=tmp_path/'data';dataset.mkdir();(dataset/'images').mkdir();(dataset/'images'/'scene.jpg').write_bytes(b'image')
    labels=[label()];bundle={'format':'cars','prompt':{'system':'old','user':'old','schema':{}},'provenance':{'authenticity':'provided_unverified'}}
    fingerprints={('scene.jpg',branch):request_fingerprint(b'image',layout(),bundle['prompt'] if branch=='A' else None) for branch in ['A','B']}
    count=[]
    async def fake(image,content_type,**kw):
        branch='A' if kw['prompt_override'] else 'B';count.append(branch)
        return [],{'cars':[],'_inference':{**fingerprints[('scene.jpg',branch)],'requested_model':MODEL,'resolved_model':MODEL,
            'api_mode':'responses','reasoning_effort':'medium','max_output_tokens':4096,'response_id':'unknown-usage','usage':None}}
    class Client:
        async def close(self):pass
    monkeypatch.setattr('research.ablation.analyze_image',fake);monkeypatch.setattr('research.ablation.AsyncOpenAI',lambda **kw:Client())
    a=SimpleNamespace(dataset=dataset,output=tmp_path/'results',split='dev',model=MODEL,execute=True,replay_calls=None,
        reuse_new_run=None,max_calls=100,max_usd=1)
    result=asyncio.run(acquire(a,labels,layout(),bundle,{'fixture':True},fingerprints))
    assert len(count)==1 and not result['complete'] and result['cost_unknown']
    with pytest.raises(ValueError,match='unknown'):asyncio.run(acquire(a,labels,layout(),bundle,{'fixture':True},fingerprints))
    assert len(count)==1

def test_heldout_protocol_seal_blocks_changed_prompt_and_incomplete_data(tmp_path,monkeypatch):
    from research.lab import freeze
    from research.ablation import main
    dataset=tmp_path/'dataset';dataset.mkdir();(dataset/'images').mkdir()
    rows=[]
    for n in range(120):
        image=f'scene_{n:03d}.jpg';(dataset/'images'/image).write_bytes(f'fixture-only-{n}'.encode())
        rows.append({**label(image),'split':'dev' if n<30 else 'test'})
    with (dataset/'labels.csv').open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    (dataset/'layout.json').write_text(json.dumps(layout()));freeze(dataset)
    bundle={'format':'cars','prompt':{'system':'old','user':'old','schema':{'name':'fixture','strict':True,'schema':{}}},
            'provenance':{'authenticity':'provided_unverified'}}
    old=tmp_path/'old.json';old.write_text(json.dumps(bundle))
    args=['ablation','--dataset',str(dataset),'--output',str(tmp_path/'output'),'--split','test','--old-prompt',str(old)]
    def forbidden(**kw):raise AssertionError('Sealing and dry runs must never initialize provider clients')
    monkeypatch.setattr('research.ablation.AsyncOpenAI',forbidden)
    monkeypatch.setattr('sys.argv',args+['--seal']);main()
    assert (dataset/'ablation_frozen.json').exists()
    monkeypatch.setattr('sys.argv',args);main()
    bundle['prompt']['user']='tuned after test';old.write_text(json.dumps(bundle))
    with pytest.raises(SystemExit,match='not sealed or changed'):main()
