import csv,json
import pytest
from research.benchmark import canonical,cost,edit_distance,mcnemar,score
from research.lab import freeze,init,label
from research.tracker_experiment import markov_errors,scenarios

def test_metrics_distinguish_vehicle_presence_identity_and_blocker_errors():
    truth={'s1':'car:30A-66666','s2':'empty','s3':'blocker:box','s4':'car:?'}
    correct=[{'slot':1,'occupied':True,'plate':'30A66666'}, {'slot':2,'occupied':False},
             {'slot':3,'occupied':False,'blocker':'cardboard package'}, {'slot':4,'occupied':True,'plate':None}]
    result=score(truth,correct)
    assert result['scene_correct'] and result['plate_n']==1 and result['plate_hits']==1
    assert result['blocker_hits']==1 and result['false_blockers']==0
    correct[0]['plate']='30A66665';correct[1]['blocker']='shadow'
    result=score(truth,correct)
    assert not result['scene_correct'] and result['plate_edits']==1 and result['false_blockers']==1
    assert canonical('30A-666.66')=='30A66666' and edit_distance('ABC','AC')==1

def test_cost_uses_cached_tokens_and_unknown_usage_is_never_free():
    usage={'input_tokens':1000,'output_tokens':100,'input_tokens_details':{'cached_tokens':400}}
    assert cost(usage,'gpt-5.4-mini-2026-03-17')==pytest.approx((600*.75+400*.075+100*4.5)/1e6)
    assert cost(None,'gpt-5.4-mini-2026-03-17') is None
    assert cost(usage,'gpt-5.2-pro-2025-12-11') is None
    assert mcnemar([True]*6,[False]*6)['p_exact']==pytest.approx(.03125)

def test_markov_stream_has_stationary_rate_and_expected_burst_length():
    values=markov_errors(200000,.1,3,591)
    starts=sum(bad and (i==0 or not values[i-1]) for i,bad in enumerate(values))
    assert abs(sum(values)/len(values)-.1)<.006
    assert abs(sum(values)/starts-3)<.12
    assert scenarios(4,.1,3,591)==scenarios(4,.1,3,591)

def test_dataset_has_independent_split_plan_and_no_invented_labels(tmp_path):
    init(tmp_path)
    with (tmp_path/'scenes.csv').open(encoding='utf-8-sig') as f:rows=list(csv.DictReader(f))
    assert len(rows)==120 and sum(r['split']=='dev' for r in rows)==30
    assert all(sum(r['lighting']==light for r in rows)==30 for light in ['L1','L2','L3','L4'])
    with pytest.raises(SystemExit):freeze(tmp_path)
    with pytest.raises(SystemExit):label(tmp_path,'scene_001','empty|empty|empty|empty')
