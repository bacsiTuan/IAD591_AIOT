"""python -m research.tracker_experiment --output DIR --visits 100

Never connects to deployment storage or sends messages. K=0 is the original
confirmation-time baseline; K>=1 closes on miss K+1 using last_seen_at.
The Markov process emits erasures (unreadable plate or missed vehicle), NOT substitutions.
"""
import argparse,csv,hashlib,json,math,os,random,statistics,subprocess,time
from datetime import datetime,timedelta
from pathlib import Path

# Set before importing product modules. A private memory engine is also used below.
os.environ['DATABASE_URL']='sqlite://'
os.environ['TELEGRAM_BOT_TOKEN']=''
os.environ['TELEGRAM_CHAT_ID']=''
from sqlalchemy import create_engine,select
from sqlalchemy.orm import Session
from app.database import Base
from app.models import ParkingSession
from app.services.billing import calculate_fee
from app.services.tracker import process_scan

START=datetime(2026,12,13,0)
def markov_errors(length,rate,burst,seed):
    rng=random.Random(seed);bad=rng.random()<rate;out=[]
    recover=1/burst;enter=rate*recover/(1-rate)
    for _ in range(length):
        out.append(bad)
        bad=rng.random()>=recover if bad else rng.random()<enter
    return out

def scenarios(n,rate,burst,seed):
    rows=[]
    for i in range(n):
        # Identical durations and errors for every K in this parameter setting.
        duration=random.Random(seed+i).randint(20,180)
        error_seed=int(hashlib.sha256(f'{seed}:{rate}:{burst}:{i}'.encode()).hexdigest()[:12],16)
        errors=markov_errors(duration,rate,burst,error_seed)
        rows.append(dict(index=i,plate=f'30A{i:05d}',duration=duration,errors=errors))
    return rows

def wilson(success,n):
    if not n:return [None,None]
    z=1.959963984540054;p=success/n;d=1+z*z/n
    c=(p+z*z/(2*n))/d;h=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/d
    return [c-h,c+h]

def experiment(cases,k,trace):
    rows=[]
    for batch_index in range(0,len(cases),4):
        batch=cases[batch_index:batch_index+4]
        engine=create_engine('sqlite://')
        Base.metadata.create_all(engine)
        events={c['plate']:dict(false_messages=0,notification_delay=None) for c in batch}
        with Session(engine,expire_on_commit=False) as db:
            for minute in range(max(c['duration'] for c in batch)+k+2):
                slots=[]
                for slot,c in enumerate(batch,1):
                    present=minute<c['duration'];bad=present and c['errors'][minute]
                    # Alternate two erasure mechanisms, fixed across K.
                    occupied=present and (not bad or (minute+c['index'])%2==0)
                    slots.append(dict(slot=slot,occupied=occupied,plate=c['plate'] if present and not bad else None,
                                      confidence=.99 if present and not bad else 0,blocker=None))
                result=process_scan(db,slots,{'source':'markov-erasure-simulation'},START+timedelta(minutes=minute),grace_misses=k)
                for event in result.entered:
                    c=next(c for c in batch if c['plate']==event['plate'])
                    # Later entry after a premature closure is a false extra entry.
                    if db.scalar(select(ParkingSession.id).where(ParkingSession.plate==c['plate'],ParkingSession.status=='completed').limit(1)):
                        events[c['plate']]['false_messages']+=1
                for event in result.left:
                    c=next(c for c in batch if c['plate']==event['plate'])
                    if minute<c['duration']:events[c['plate']]['false_messages']+=1
                    else:events[c['plate']]['notification_delay']=minute-c['duration']
                trace.write(json.dumps({'batch':batch_index//4,'minute':minute,'k':k,'slots':slots,
                    'events':{key:getattr(result,key) for key in ('entered','still_parked','left','unreadable')},
                    'notification_texts_not_sent':result.notifications},default=str)+'\n')
            for c in batch:
                sessions=db.scalars(select(ParkingSession).where(ParkingSession.plate==c['plate']).order_by(ParkingSession.id)).all()
                closed=[s for s in sessions if s.exited_at]
                amount=sum(float(s.amount or 0) for s in sessions)
                expected=float(calculate_fee(c['duration']))
                rows.append(dict(visit=c['index']+1,plate=c['plate'],true_minutes=c['duration'],expected_fee=expected,
                    recorded_fee=amount,fee_correct=abs(amount-expected)<.001,session_count=len(sessions),
                    entry_error_minutes=(sessions[0].entered_at-START).total_seconds()/60 if sessions else None,
                    exit_error_minutes=(closed[-1].exited_at-START).total_seconds()/60-c['duration'] if closed else None,
                    bad_scans=sum(c['errors']),scans=c['duration'],**events[c['plate']]))
        engine.dispose()
    return rows

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True);parser.add_argument('--visits',type=int,default=100)
    parser.add_argument('--seed',type=int,default=591);parser.add_argument('--ks',type=int,nargs='+',default=[0,1,2,3])
    parser.add_argument('--rates',type=float,nargs='+',default=[.02,.05,.1,.2])
    parser.add_argument('--bursts',type=float,nargs='+',default=[1,2,3,5])
    args=parser.parse_args()
    if not 1<=args.visits<=10000 or any(k<0 or k>10 for k in args.ks) or any(not 0<p<1 for p in args.rates) or any(b<1 for b in args.bursts):
        parser.error('Invalid matrix parameters')
    args.output.mkdir(parents=True,exist_ok=True)
    if (args.output/'summary.json').exists():parser.error('Output already contains results; choose a new directory')
    commit=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()
    sources={name:hashlib.sha256((Path(__file__).resolve().parents[1]/name).read_bytes()).hexdigest()
             for name in ['app/services/tracker.py','app/services/billing.py', 'research/tracker_experiment.py']}
    manifest=dict(phase='development',working_tree_dirty=bool(subprocess.check_output(['git','status','--porcelain'],text=True)),seed=args.seed,visits_per_setting=args.visits,ks=args.ks,rates=args.rates,bursts=args.bursts,
        commit=commit,source_sha256=sources,scan_interval_seconds=60,clock='synthetic UTC',database='private SQLite memory',
        fault_model='Gilbert-Elliott perfect good state / complete erasure bad state; stationary initial distribution',
        k_definition='tolerate K consecutive missing plate readings; close on K+1',
        exit_estimator='K=0 legacy confirmation time; K>=1 last recognized time',
        limitations=['Synthetic erasures, not measured camera faults or substitutions','K=0 also changes exit estimator; it is a historical baseline, not an isolated K ablation',
                      'Ground-truth exit occurs on the first absent frame; last_seen therefore has at least 1-minute negative sampling bias'])
    (args.output/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    for name in sources:
        dest=args.output/'source'/name;dest.parent.mkdir(parents=True,exist_ok=True)
        dest.write_bytes((Path(__file__).resolve().parents[1]/name).read_bytes())
    summaries=[];started=time.monotonic()
    with (args.output/'visits.csv').open('w',newline='',encoding='utf-8') as f:
        writer=None
        for rate in args.rates:
            for burst in args.bursts:
                cases=scenarios(args.visits,rate,burst,args.seed)
                for k in args.ks:
                    trace_path=args.output/f'trace_p{rate:g}_b{burst:g}_k{k}.jsonl'
                    with trace_path.open('w',encoding='utf-8') as trace: rows=experiment(cases,k,trace)
                    for row in rows:
                        row.update(error_rate=rate,mean_burst=burst,k=k)
                        if writer is None:writer=csv.DictWriter(f,fieldnames=list(row));writer.writeheader()
                        writer.writerow(row)
                    f.flush()
                    correct=sum(r['fee_correct'] for r in rows);errors=[abs(r['exit_error_minutes']) for r in rows if r['exit_error_minutes'] is not None]
                    item=dict(error_rate=rate,mean_burst=burst,k=k,visits=len(rows),fee_correct=correct,fee_accuracy=correct/len(rows),
                        fee_wilson95=wilson(correct,len(rows)),mean_sessions=statistics.mean(r['session_count'] for r in rows),
                        mean_abs_exit_error_minutes=statistics.mean(errors) if errors else None,
                        false_entry_exit_messages=sum(r['false_messages'] for r in rows),
                        observed_bad_rate=sum(r['bad_scans'] for r in rows)/sum(r['scans'] for r in rows))
                    summaries.append(item)
                    print(json.dumps(item),flush=True)
                    (args.output/'summary.partial.json').write_text(json.dumps(summaries,indent=2),encoding='utf-8')
    (args.output/'summary.json').write_text(json.dumps({'elapsed_seconds':time.monotonic()-started,'settings':summaries},indent=2),encoding='utf-8')
    print(f'COMPLETE: {len(summaries)} settings, {len(summaries)*args.visits} synthetic visits. No live DB/API/messages.',flush=True)

if __name__=='__main__':main()
