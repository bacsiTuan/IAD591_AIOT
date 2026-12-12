import io,json
from datetime import timedelta
import pytest
from research.billing_oracle import reference_fee
from research.tracker_experiment_v2 import (POLICIES,Visit,Scenario,START,run_scenario,random_scenarios,
    scripted_scenarios,tariff_checks,aggregate)

def one(case,policy):return run_scenario(case,policy)[0]

def test_independent_tariff_and_second_boundaries():
    rows=tariff_checks()
    assert len(rows)==38 and all(r['passed'] for r in rows)
    assert reference_fee(1799)==.5 and reference_fee(1800)==1
    assert reference_fee(3600)==1 and reference_fee(3660)==1.5
    assert reference_fee(5400)==2 and reference_fee(359)==0
    with pytest.raises(ValueError):reference_fee(-1)

def test_exit_fix_is_separate_from_grace_and_two_truths_are_not_conflated():
    case=Scenario('boundary',[Visit('A','30A66666',1,0,1800)])
    old=one(case,'S0');fixed=one(case,'S1');grace=one(case,'S3')
    assert old['recorded_fee']==1 and old['expected_fee_observational']==.5
    assert not old['fee_observational_correct'] and old['fee_physical_correct']
    assert fixed['fee_observational_correct'] and not fixed['fee_physical_correct']
    assert fixed['recorded_fee']==grace['recorded_fee']==.5
    assert fixed['confirmation_delay_seconds']==0 and grace['confirmation_delay_seconds']==120
    assert fixed['exit_error_seconds']==grace['exit_error_seconds']==-60

def test_zero_faults_all_last_seen_policies_match_unchanging_ideal_reference():
    cases=random_scenarios(8,0,1,591)
    for policy in ['S1','S2','S3','S4']:
        rows=[r for case in cases for r in run_scenario(case,policy)]
        assert all(r['fee_observational_correct'] and r['session_count']==1 for r in rows)

def test_terminal_erasure_does_not_use_future_recovery_or_shift_ground_truth():
    case=next(c for c in scripted_scenarios() if c.id=='F4-2-end-30')
    row=one(case,'S3')
    assert row['ideal_last_seconds']==29*60
    assert row['observed_exit_error_seconds']==-120
    assert row['confirmation_delay_seconds']==0 # misses at 28,29 then actual departure at 30
    assert row['false_exit_messages']==0 and row['session_count']==1
    assert row['exit_error_seconds']==-180

def test_burst_erasure_and_substitution_are_distinct():
    cases=scripted_scenarios()
    two=one(next(c for c in cases if c.id=='F1-2-at-10'),'S3')
    three=one(next(c for c in cases if c.id=='F1-3-at-10'),'S3')
    wrong=one(next(c for c in cases if c.id=='F3-1-at-10'),'S3')
    assert two['session_count']==1 and two['false_entry_messages']==0
    assert three['session_count']==2 and three['false_exit_messages']==1
    assert wrong['identity_error_sessions']==1 and wrong['session_count']==3
    assert wrong['false_entry_messages']>0 and wrong['false_exit_messages']>0

def test_real_replacement_does_not_merge_and_missing_api_does_not_count_as_empty():
    cases=scripted_scenarios()
    rows=run_scenario(next(c for c in cases if c.id=='F5-replacement-gap-0'),'S3')
    assert len(rows)==2 and all(r['session_count']==1 and r['identity_error_sessions']==0 for r in rows)
    trace=io.StringIO();case=next(c for c in cases if c.id=='F6-outage')
    row=run_scenario(case,'S3',trace)[0]
    frames=[json.loads(line) for line in trace.getvalue().splitlines()]
    for tick in [40,41,42]:
        frame=next(f for f in frames if f['tick']==tick)
        assert frame['events'] is None and frame['active'][0]['missing_scans']==0
    assert row['snapshot_count']==row['valid_scans'] and row['skipped_scans']==6
    assert row['confirmation_delay_seconds']==300 and row['open_sessions']==0

def test_policy_default_preserves_production_behavior_and_override_is_explicit(db):
    from app.services.tracker import process_scan
    present=[dict(slot=1,occupied=True,plate='A',confidence=1,blocker=None)]
    empty=[dict(slot=1,occupied=False,plate=None,confidence=0,blocker=None)]
    process_scan(db,present,{},START,grace_misses=0,exit_estimator='last_seen')
    result=process_scan(db,empty,{},START+timedelta(minutes=30),grace_misses=0,exit_estimator='last_seen')
    assert result.left[0]['duration_minutes']==0
    with pytest.raises(ValueError):process_scan(db,empty,{},START,grace_misses=0,exit_estimator='invented')
