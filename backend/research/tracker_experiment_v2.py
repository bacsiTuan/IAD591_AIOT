"""Product tracker ablation: S0-S4, p=0, independent oracle, physical/ideal-scan truth.
Run: python -m research.tracker_experiment_v2 --output DIR --suite all --visits 100
All storage is private in-memory SQLite. No provider calls or Telegram delivery.
"""
import argparse,csv,gzip,hashlib,json,math,os,random,statistics,subprocess,time
from dataclasses import dataclass,field,asdict
from datetime import datetime,timedelta,date
from decimal import Decimal
from pathlib import Path
os.environ['DATABASE_URL']='sqlite://'
os.environ['TELEGRAM_BOT_TOKEN']=''
os.environ['TELEGRAM_CHAT_ID']=''
from sqlalchemy import create_engine,select,func
from sqlalchemy.orm import Session
from app.database import Base
from app.models import ParkingSession,Snapshot,Subscription
from app.services.tracker import process_scan
from research.billing_oracle import reference_fee,TARIFF_FIXTURES
from research.tracker_experiment import markov_errors,wilson

START=datetime(2026,12,13)
POLICIES={'S0':(0,'confirmation'),'S1':(0,'last_seen'),'S2':(1,'last_seen'),
          'S3':(2,'last_seen'),'S4':(3,'last_seen')}

@dataclass
class Visit:
    id:str
    plate:str
    slot:int
    entered_seconds:int
    exited_seconds:int
    monthly:bool=False
    def __post_init__(self):
        if self.entered_seconds<0 or self.exited_seconds<=self.entered_seconds or self.slot not in range(1,5):raise ValueError('Invalid physical visit')
        if self.ideal_last<self.ideal_first:raise ValueError('This cohort requires at least one ideal scan per visit')
    @property
    def ideal_first(self):return math.ceil(self.entered_seconds/60)*60
    @property
    def ideal_last(self):return (math.ceil(self.exited_seconds/60)-1)*60

@dataclass
class Scenario:
    id:str
    visits:list[Visit]
    faults:dict=field(default_factory=dict) # (tick, slot) -> erasure/missed_vehicle/substitution
    skipped:dict=field(default_factory=dict) # tick -> API/camera failure; no tracker call
    metadata:dict=field(default_factory=dict)

def substitution_aliases(visits):
    used={v.plate for v in visits};aliases={}
    for v in visits:
        alias=None
        for position in reversed(range(len(v.plate))):
            if not v.plate[position].isdigit():continue
            for delta in range(1,10):
                candidate=v.plate[:position]+str((int(v.plate[position])+delta)%10)+v.plate[position+1:]
                if candidate not in used:alias=candidate;break
            if alias:break
        if alias is None:raise ValueError('Substitution cohort needs a digit-containing plate with a unique one-character alias')
        aliases[v.id]=alias;used.add(alias)
    return aliases

def run_scenario(scenario,policy,trace=None):
    if policy not in POLICIES:raise ValueError('Unknown tracker policy')
    k,estimator=POLICIES[policy];engine=create_engine('sqlite://')
    Base.metadata.create_all(engine)
    aliases=substitution_aliases(scenario.visits)
    owner={v.plate:v.id for v in scenario.visits};owner.update({alias:id for id,alias in aliases.items()})
    events={v.id:dict(false_entries=0,false_exits=0,confirmations=[],real_entries=0,bad_pattern=[]) for v in scenario.visits}
    max_tick=max(math.ceil(v.exited_seconds/60) for v in scenario.visits)+k+5
    if scenario.skipped:max_tick=max(max_tick,max(scenario.skipped)+k+5)
    valid_scans=0;bad_scans=0;present_scans=0
    try:
        with Session(engine,expire_on_commit=False) as db:
            for v in scenario.visits:
                if v.monthly:db.add(Subscription(plate=v.plate,start_date=date(2026,12,1),end_date=date(2027,1,1),created_at=START))
            db.commit()
            for tick in range(max_tick+1):
                seconds=tick*60;now=START+timedelta(seconds=seconds)
                truth=[v for v in scenario.visits if v.entered_seconds<=seconds<v.exited_seconds]
                if len({v.slot for v in truth})!=len(truth):raise ValueError('Two true cars overlap in one bay')
                slots={n:dict(slot=n,occupied=False,plate=None,confidence=0.,blocker=None) for n in sorted({v.slot for v in scenario.visits})}
                for v in truth:
                    kind=scenario.faults.get((tick,v.slot));present_scans+=1;bad_scans+=bool(kind)
                    if tick not in scenario.skipped:events[v.id]['bad_pattern'].append(bool(kind))
                    slots[v.slot].update(occupied=kind!='missed_vehicle',plate=None if kind in ('erasure','missed_vehicle') else aliases[v.id] if kind=='substitution' else v.plate,confidence=0 if kind in ('erasure','missed_vehicle') else .99)
                skipped=scenario.skipped.get(tick)
                result=None
                if not skipped:
                    result=process_scan(db,list(slots.values()),{'source':'research-v2','scenario':scenario.id},now,
                                        grace_misses=k,exit_estimator=estimator)
                    valid_scans+=1
                    for event in result.entered:
                        id=owner[event['plate']];v=next(v for v in scenario.visits if v.id==id)
                        state=events[id]
                        if event['plate']!=v.plate or state['real_entries'] or not v.entered_seconds<=seconds<v.exited_seconds:
                            state['false_entries']+=1
                        if event['plate']==v.plate:state['real_entries']+=1
                    for event in result.left:
                        id=owner[event['plate']];v=next(v for v in scenario.visits if v.id==id)
                        events[id]['confirmations'].append(seconds)
                        if event['plate']!=v.plate or seconds<v.exited_seconds:events[id]['false_exits']+=1
                if trace is not None:
                    active=db.scalars(select(ParkingSession).where(ParkingSession.status=='active')).all()
                    trace.write(json.dumps(dict(scenario=scenario.id,policy=policy,tick=tick,at_seconds=seconds,
                        truth=[asdict(v) for v in truth],observed=list(slots.values()),skip_reason=skipped,
                        events={key:getattr(result,key) for key in ('entered','still_parked','left','unreadable')} if result else None,
                        notification_texts_not_sent=result.notifications if result else [],
                        active=[dict(plate=s.plate,missing_scans=s.missing_scans,last_seen_at=s.last_seen_at.isoformat()) for s in active]),default=str)+'\n')
            rows=[]
            for v in scenario.visits:
                owned=db.scalars(select(ParkingSession).where(ParkingSession.plate.in_([v.plate,aliases[v.id]])).order_by(ParkingSession.id)).all()
                closed=[s for s in owned if s.exited_at]
                amount=sum((s.amount or Decimal(0) for s in owned),Decimal(0))
                physical=reference_fee(v.exited_seconds-v.entered_seconds,v.monthly)
                observed=reference_fee(v.ideal_last-v.ideal_first,v.monthly)
                first=min((s.entered_at for s in owned),default=None);last=max((s.exited_at for s in closed),default=None)
                state=events[v.id];confirmation=max(state['confirmations'],default=None)
                pattern=state['bad_pattern'];burst_count=sum(bad and (i==0 or not pattern[i-1]) for i,bad in enumerate(pattern))
                rows.append(dict(scenario=scenario.id,visit=v.id,plate=v.plate,substitution_plate=aliases[v.id],slot=v.slot,policy=policy,k=k,exit_estimator=estimator,
                    true_entered_seconds=v.entered_seconds,true_exited_seconds=v.exited_seconds,ideal_first_seconds=v.ideal_first,
                    ideal_last_seconds=v.ideal_last,expected_fee_observational=float(observed),expected_fee_physical=float(physical),
                    recorded_fee=float(amount),fee_observational_correct=bool(owned) and amount==observed,
                    fee_physical_correct=bool(owned) and amount==physical,
                    fee_observational_error=float(amount-observed),fee_physical_error=float(amount-physical),
                    session_count=len(owned),open_sessions=sum(s.status=='active' for s in owned),
                    identity_error_sessions=sum(s.plate!=v.plate for s in owned),
                    entry_error_seconds=(first-START).total_seconds()-v.entered_seconds if first else None,
                    exit_error_seconds=(last-START).total_seconds()-v.exited_seconds if last else None,
                    observed_exit_error_seconds=(last-START).total_seconds()-v.ideal_last if last else None,
                    confirmation_seconds=confirmation,confirmation_delay_seconds=confirmation-v.exited_seconds if confirmation is not None else None,
                    false_entry_messages=state['false_entries'],false_exit_messages=state['false_exits'],
                    valid_scans=valid_scans,skipped_scans=len(scenario.skipped),snapshot_count=db.scalar(select(func.count()).select_from(Snapshot)),
                    bad_scans=sum(pattern),valid_present_scans=len(pattern),bad_burst_count=burst_count,
                    observed_bad_rate=sum(pattern)/len(pattern) if pattern else None,**scenario.metadata))
            return rows
    finally:engine.dispose()

def random_scenarios(n,rate,burst,seed):
    cases=[]
    for start in range(0,n,4):
        visits=[];faults={}
        for i in range(start,min(start+4,n)):
            rng=random.Random(seed+i);entered=rng.choice([0,15,30,45]);duration=rng.randint(20,180)*60+rng.choice([0,15,30,45])
            v=Visit(f'V{i:04d}',f'30A{i:05d}',i-start+1,entered,entered+duration);visits.append(v)
            ticks=list(range(math.ceil(v.entered_seconds/60),math.ceil(v.exited_seconds/60)))
            error_seed=int(hashlib.sha256(f'{seed}:{rate}:{burst}:{i}'.encode()).hexdigest()[:12],16)
            bad=markov_errors(len(ticks),rate,burst,error_seed) if rate else [False]*len(ticks)
            for tick,failed in zip(ticks,bad):
                if failed:faults[(tick,v.slot)]='erasure' if (tick+i)%2==0 else 'missed_vehicle'
        cases.append(Scenario(f'random-{start//4}',visits,faults,metadata={'error_rate':rate,'mean_burst':burst if rate else None,'seed':seed,'suite':'zero' if not rate else 'matrix'}))
    return cases

def scripted_scenarios():
    cases=[Scenario('F0-control',[Visit('A','30A66666',1,0,2400)],metadata={'suite':'scripted','fault':'F0'})]
    for kind,code in [('erasure','F1'),('missed_vehicle','F2'),('substitution','F3')]:
        for count in ([1,2,3] if kind=='substitution' else [1,2,3,5]):
            for first in [10,28]:
                cases.append(Scenario(f'{code}-{count}-at-{first}',[Visit('A','30A66666',1,0,2400)],
                    {(tick,1):kind for tick in range(first,first+count)},metadata={'suite':'scripted','fault':code,'burst_length':count}))
    for count in [1,2]:
        for end in [30,60,61]:
            cases.append(Scenario(f'F4-{count}-end-{end}',[Visit('A','30A66666',1,0,end*60)],
                {(tick,1):'erasure' for tick in range(end-count,end)},metadata={'suite':'scripted','fault':'F4','burst_length':count}))
    for gap in [0,60]:
        cases.append(Scenario(f'F5-replacement-gap-{gap}',[Visit('A','30A66666',1,0,1800),Visit('B','37K7777',1,1800+gap,3600)],
            metadata={'suite':'scripted','fault':'F5'}))
    cases.append(Scenario('F6-outage',[Visit('A','30A66666',1,0,2400)],skipped={t:'api_timeout' for t in [10,11,12,40,41,42]},metadata={'suite':'scripted','fault':'F6'}))
    cases.append(Scenario('monthly',[Visit('A','30A66666',1,0,5400,True)],metadata={'suite':'scripted','fault':'monthly'}))
    return cases

def boundary_scenarios():
    return [Scenario(f'boundary-{seconds}-phase-{phase}',[Visit('A','30A66666',1,phase,phase+seconds)],
        metadata={'suite':'boundaries','fault':'F0','phase_seconds':phase})
        for seconds,_ in TARIFF_FIXTURES if seconds>=240 for phase in [0,15,30,45]]

def tariff_checks():
    from app.services.billing import calculate_fee,minutes_between
    rows=[]
    for seconds,expected in TARIFF_FIXTURES:
        for monthly in [False,True]:
            target=Decimal('0.00' if monthly else expected)
            actual=calculate_fee(minutes_between(START,START+timedelta(seconds=seconds)),subscribed=monthly)
            rows.append(dict(seconds=seconds,monthly=monthly,expected=float(target),oracle=float(reference_fee(seconds,monthly)),
                actual=float(actual),passed=actual==target==reference_fee(seconds,monthly)))
    return rows

def aggregate(rows):
    def mean(field,absolute=False):
        values=[abs(r[field]) if absolute else r[field] for r in rows if r[field] is not None]
        return statistics.mean(values) if values else None
    n=len(rows);obs=sum(r['fee_observational_correct'] for r in rows);physical=sum(r['fee_physical_correct'] for r in rows)
    return dict(visits=n,fee_observational_accuracy=obs/n,fee_observational_wilson95=wilson(obs,n),
        fee_physical_accuracy=physical/n,fee_physical_wilson95=wilson(physical,n),
        fee_observational_mae=mean('fee_observational_error',True),fee_physical_mae=mean('fee_physical_error',True),
        mean_sessions=mean('session_count'),mean_entry_error_seconds=mean('entry_error_seconds'),
        mean_exit_error_seconds=mean('exit_error_seconds'),mean_abs_exit_error_seconds=mean('exit_error_seconds',True),
        mean_confirmation_delay_seconds=mean('confirmation_delay_seconds'),
        false_entry_messages=sum(r['false_entry_messages'] for r in rows),false_exit_messages=sum(r['false_exit_messages'] for r in rows),
        identity_error_sessions=sum(r['identity_error_sessions'] for r in rows),open_sessions=sum(r['open_sessions'] for r in rows),
        observed_bad_rate=sum(r['bad_scans'] for r in rows)/sum(r['valid_present_scans'] for r in rows) if sum(r['valid_present_scans'] for r in rows) else None,
        realized_mean_bad_burst=sum(r['bad_scans'] for r in rows)/sum(r['bad_burst_count'] for r in rows) if sum(r['bad_burst_count'] for r in rows) else None)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--suite',choices=['all','zero','matrix','scripted','boundaries'],default='all')
    p.add_argument('--phase',choices=['development','confirmation'],default='development')
    p.add_argument('--quiet',action='store_true',help='Keep full metrics in files; print only completion')
    p.add_argument('--visits',type=int,default=100);p.add_argument('--seeds',type=int,nargs='+',default=[591])
    p.add_argument('--policies',nargs='+',choices=list(POLICIES),default=list(POLICIES))
    p.add_argument('--rates',type=float,nargs='+',default=[0,.02,.05,.1,.2]);p.add_argument('--bursts',type=float,nargs='+',default=[1,2,3,5])
    a=p.parse_args()
    if not 1<=a.visits<=10000 or any(not math.isfinite(x) or not 0<=x<1 for x in a.rates) or any(not math.isfinite(x) or x<1 for x in a.bursts):p.error('Invalid matrix parameters')
    if len(set(a.seeds))!=len(a.seeds) or len(set(a.policies))!=len(a.policies):p.error('Duplicate policies/seeds would inflate sample counts')
    if len(set(a.rates))!=len(a.rates) or len(set(a.bursts))!=len(a.bursts):p.error('Duplicate rates/bursts would inflate sample counts')
    if any(rate/((1-rate)*burst)>1 for rate in a.rates for burst in a.bursts):p.error('These rate/burst values cannot define a Gilbert-Elliott transition probability')
    if a.output.exists() and any(a.output.iterdir()):p.error('Output is not empty; previous results will not be overwritten')
    a.output.mkdir(parents=True,exist_ok=True)
    root=Path(__file__).resolve().parents[1]
    sources=['app/services/tracker.py','app/services/billing.py','research/billing_oracle.py','research/tracker_experiment.py','research/tracker_experiment_v2.py']
    manifest=dict(protocol='review-v2',phase=a.phase,commit=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip(),
        working_tree_dirty=bool(subprocess.check_output(['git','status','--porcelain'],text=True)),
        policies={key:POLICIES[key] for key in a.policies},suite=a.suite,visits_per_setting=a.visits,seeds=a.seeds,rates=a.rates,bursts=a.bursts,
        source_sha256={name:hashlib.sha256((root/name).read_bytes()).hexdigest() for name in sources},
        truth='ideal first/last sightings computed before fault injection; physical arrival/departure recorded separately',
        k_definition='tolerate K misses, close on K+1; readable replacement closes old identity',
        unit_of_analysis='visits within each setting; paired policy replays are not independent physical visits',
        limitations=['Synthetic fault models, not measured OV3660 errors','Notification texts are generated, never sent','Research-only explicit exit estimator; production defaults unchanged'])
    manifest['substitution_model']='One digit replaced by another; alias distinct from every true/other alias plate in that scenario. Synthetic confidence=.99, not calibrated to OV3660.'
    (a.output/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    for name in sources:
        dest=a.output/'source'/name;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes((root/name).read_bytes())
    checks=tariff_checks()
    (a.output/'tariff_checks.json').write_text(json.dumps(checks,indent=2),encoding='utf-8')
    if not all(r['passed'] for r in checks):raise AssertionError('Tariff/oracle gate failed; expected/actual retained in tariff_checks.json')
    jobs=[]
    if a.suite in ['all','zero','matrix']:
        for seed in a.seeds:
            rates=[0] if a.suite=='zero' else a.rates
            for rate in rates:
                for burst in (a.bursts if rate else [1]):
                    cases=random_scenarios(a.visits,rate,burst,seed)
                    for policy in a.policies:jobs.append((f'p{rate:g}-b{burst:g}-seed{seed}-{policy}',cases,policy,dict(suite='zero' if not rate else 'matrix',error_rate=rate,mean_burst=burst if rate else None,seed=seed,policy=policy)))
    for suite,make in [('scripted',scripted_scenarios),('boundaries',boundary_scenarios)]:
        if a.suite in ['all',suite]:
            for case in make():
                for policy in a.policies:jobs.append((f'{case.id}-{policy}',[case],policy,dict(suite=suite,scenario=case.id,policy=policy)))
    summaries=[];total_visits=0;started=time.monotonic();writer=None
    metadata_fields=list(dict.fromkeys(key for _,cases,_,_ in jobs for case in cases for key in case.metadata))
    with (a.output/'visits.csv').open('w',newline='',encoding='utf-8-sig') as f:
        for name,cases,policy,metadata in jobs:
            rows=[]
            with gzip.open(a.output/f'trace-{name}.jsonl.gz','wt',encoding='utf-8',compresslevel=1) as trace:
                for case in cases:rows.extend(run_scenario(case,policy,trace))
            if writer is None:
                fields=list(dict.fromkeys(list(rows[0])+metadata_fields));writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader()
            writer.writerows(rows);f.flush();total_visits+=len(rows)
            gate=metadata['suite']!='zero' or policy=='S0' or all(r['fee_observational_correct'] and r['session_count']==1 for r in rows)
            item={**metadata,**aggregate(rows),'correctness_gate_passed':gate};summaries.append(item)
            (a.output/'summary.partial.json').write_text(json.dumps(dict(complete=False,settings=summaries),indent=2),encoding='utf-8')
            if not a.quiet:
                print(json.dumps({key:item.get(key) for key in ['suite','scenario','error_rate','mean_burst','seed','policy','visits','fee_observational_accuracy','fee_physical_accuracy','correctness_gate_passed']}),flush=True)
            if not gate:raise AssertionError('p=0 gate failed; actual/expected rows retained in visits.csv')
    (a.output/'summary.json').write_text(json.dumps(dict(complete=True,elapsed_seconds=time.monotonic()-started,settings=summaries),indent=2),encoding='utf-8')
    print(f'COMPLETE {len(jobs)} settings / {total_visits} visit executions. No live DB, AI or Telegram.',flush=True)

if __name__=='__main__':main()
