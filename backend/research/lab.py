"""Dataset capture and research recording. Run from backend: python -m research.lab --help"""
import argparse,csv,hashlib,io,json,re,time
from datetime import datetime,timezone
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from PIL import Image

ROOT=Path(__file__).resolve().parents[3]
DEFAULT=ROOT/'output'/'Group1_SmartParking_ResearchTests'/'dataset'
BASE='https://iota-api-ctxt6.ondigitalocean.app/ai-iot'
FIELDS=['image','s1','s2','s3','s4','lighting','split']

def request(path,body=None,method='GET',binary=False):
    token_file=Path(__file__).resolve().parents[1]/'.env.camera'
    token=next((s.partition('=')[2].strip().strip('\"\'') for s in token_file.read_text(encoding='utf-8').splitlines() if s.startswith('CAMERA_WS_TOKEN=')),None)
    if not token:raise SystemExit('Camera token missing in backend/.env.camera')
    headers={'X-Camera-Token':token,'Content-Type':'application/json'}
    data=json.dumps(body).encode() if body is not None else None
    try:
        with urlopen(Request(BASE+path,data=data,method=method,headers=headers),timeout=45) as r:
            return r.read() if binary else json.load(r)
    except HTTPError as e:
        # Print only stable API detail, never request headers or token.
        try:detail=json.load(e).get('detail','Request failed')
        except Exception:detail='Request failed'
        raise SystemExit(f'HTTP {e.code}: {detail}') from None

def write_json(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(data,indent=2,ensure_ascii=False),encoding='utf-8')

def init(folder):
    folder.mkdir(parents=True,exist_ok=True)
    plan=folder/'scenes.csv'
    if plan.exists():raise SystemExit('Dataset already initialized; existing files were kept')
    with plan.open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.DictWriter(f,fieldnames=['scene','lighting','split','instruction']);w.writeheader()
        for group in range(4):
            for i in range(30):
                n=group*30+i+1
                w.writerow(dict(scene=f'scene_{n:03d}',lighting=f'L{group+1}',split='dev' if i<(8 if group<2 else 7) else 'test',
                    instruction=['Normal light','Low light','Side light / glare','Normal light + partial occlusion'][group]+'; rearrange the physical scene before capture'))
    with (folder/'labels.csv').open('w',newline='',encoding='utf-8-sig') as f:csv.DictWriter(f,fieldnames=FIELDS).writeheader()
    write_json(folder/'dataset.json',{'created_at':datetime.now(timezone.utc).isoformat(),'planned_scenes':120,'dev':30,'test':90,
        'labels':'human ground truth required; never copied from model output','lighting_note':'L4 is an occlusion scenario, not a lighting level'})
    print(f'Created {plan} and labels.csv. No images or ground truth were invented.')

def scene_info(folder,scene):
    if not re.fullmatch(r'scene_\d{3}',scene):raise SystemExit('Scene ID must be scene_001, etc.')
    with (folder/'scenes.csv').open(encoding='utf-8-sig',newline='') as f:
        row=next((r for r in csv.DictReader(f) if r['scene']==scene),None)
    if row is None:raise SystemExit('Scene not present in scenes.csv')
    return row

def capture(folder,scene):
    info=scene_info(folder,scene);image=folder/'images'/f'{scene}.jpg'
    if image.exists():raise SystemExit('Scene already captured. Use a new scene ID; do not overwrite evidence.')
    control=request('/api/cameras/garage-1/control')
    if control['settings']['auto_capture']:raise SystemExit('Turn OFF Automatic capture in Devices while collecting independent scenes; then retry.')
    if not control['connected']:raise SystemExit('Camera offline')
    layout=request('/api/parking/layout')
    if layout.get('mode')!='fixed' or sorted(s['slot'] for s in layout['slots'])!=[1,2,3,4]:raise SystemExit('This protocol needs fixed spaces with IDs 1, 2, 3, 4')
    frozen=folder/'layout.json'
    if frozen.exists() and json.loads(frozen.read_text(encoding='utf-8'))!=layout:raise SystemExit('Layout changed. Start a separate dataset or restore calibration.')
    if request('/api/cameras/garage-1/state').get('pending'):raise SystemExit('Camera busy; wait and retry explicitly')
    shot=request('/api/cameras/garage-1/snapshot',{},'POST');rid=shot['request_id'];deadline=time.monotonic()+45
    while time.monotonic()<deadline:
        state=request('/api/cameras/garage-1/state');latest=state.get('latest_image') or {}
        if latest.get('request_id')==rid:
            data=request('/api/cameras/garage-1/latest.jpg?request_id='+rid,binary=True)
            with Image.open(io.BytesIO(data)) as im:im.load();dimensions=list(im.size)
            image.parent.mkdir(parents=True,exist_ok=True);image.write_bytes(data)
            if not frozen.exists():write_json(frozen,layout)
            write_json(folder/'metadata'/f'{scene}.json',{'scene':scene,'request_id':rid,'source':'ESP32 photo-only capture',
                'image':image.name,'sha256':hashlib.sha256(data).hexdigest(),'dimensions':dimensions,
                'received_at':latest.get('received_at'),'camera_settings':control['settings'],**info})
            print(f'Saved ORIGINAL JPEG: {image} ({dimensions[0]}x{dimensions[1]}). No AI call. Now label its 4 spaces.');return
        last=state.get('last_capture') or {}
        if last.get('request_id')==rid and last.get('status') in ('error','timeout'):raise SystemExit('Photo failed; no automatic retry')
        time.sleep(1)
    raise SystemExit('Photo completion not confirmed. No retry was issued.')

def label(folder,scene,slots):
    info=scene_info(folder,scene)
    if not (folder/'images'/f'{scene}.jpg').is_file():raise SystemExit('Capture the original JPEG before labelling')
    values=slots.split('|')
    if len(values)!=4 or any(not (v=='empty' or re.fullmatch(r'car:(\?|[A-Za-z0-9. -]+)',v) or re.fullmatch(r'blocker:.+',v)) for v in values):
        raise SystemExit('Use 4 labels separated by | : empty, car:30A66666, car:?, blocker:box')
    path=folder/'labels.csv'
    with path.open(encoding='utf-8-sig',newline='') as f:rows=list(csv.DictReader(f))
    if any(r['image']==f'{scene}.jpg' for r in rows):raise SystemExit('Label exists. Correct explicitly in labels.csv before freezing; original label was not overwritten.')
    with path.open('a',newline='',encoding='utf-8') as f:
        csv.DictWriter(f,fieldnames=FIELDS).writerow(dict(image=f'{scene}.jpg',**dict(zip(['s1','s2','s3','s4'],values)),lighting=info['lighting'],split=info['split']))
    print(f'Human labels saved for {scene}; split={info["split"]}, condition={info["lighting"]}')

def export_run(folder,id):
    runs=request('/api/research/runs');run=next((r for r in runs if r['id']==id),None)
    if not run:raise SystemExit('Run unavailable; only the latest 30 runs are listed')
    dest=folder/'recordings'/id;write_json(dest/'run.json',run);offset=0;count=0
    while True:
        scans=request(f'/api/research/runs/{id}/scans?limit=100&offset={offset}')
        if not scans:break
        for scan in scans:
            data=request(f'/api/research/scans/{scan["id"]}/image.jpg',binary=True)
            if hashlib.sha256(data).hexdigest()!=scan['details']['original_jpeg_sha256']:raise SystemExit('JPEG hash mismatch')
            write_json(dest/'scans'/f'{scan["id"]}.json',scan)
            (dest/'scans'/f'{scan["id"]}.jpg').write_bytes(data);count+=1
        offset+=len(scans)
    print(f'Exported {count} scans with original JPEGs, model data, tokens, events and delivery results to {dest}')

def freeze(folder):
    with (folder/'labels.csv').open(encoding='utf-8-sig',newline='') as f:rows=list(csv.DictReader(f))
    if len(rows)!=120 or len({r['image'] for r in rows})!=120 or sum(r['split']=='dev' for r in rows)!=30 or sum(r['split']=='test' for r in rows)!=90:
        raise SystemExit('Freeze requires 120 independently captured and human-labelled scenes: 30 dev + 90 test')
    if any(any(not r[f's{i}'] for i in range(1,5)) for r in rows):raise SystemExit('Missing labels')
    def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
    files={name:digest(folder/name) for name in ['labels.csv','layout.json']+[f'images/{r["image"]}' for r in rows]}
    root=Path(__file__).resolve().parents[1]/'app'
    pipeline={name:digest(root/name) for name in ['services/vision.py','prompts.py']}
    path=folder/'frozen.json'
    if path.exists():raise SystemExit('Already frozen. Do not overwrite or tune using held-out results.')
    write_json(path,{'files':files,'pipeline':pipeline});print(f'Frozen original hashes, human labels, layout and shared vision pipeline: {path}')

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--dir',type=Path,default=DEFAULT)
    sub=p.add_subparsers(dest='command',required=True)
    sub.add_parser('init');sub.add_parser('status');sub.add_parser('freeze')
    c=sub.add_parser('capture');c.add_argument('scene')
    l=sub.add_parser('label');l.add_argument('scene');l.add_argument('--slots',required=True)
    r=sub.add_parser('record-start');r.add_argument('--name',required=True);r.add_argument('--setup',required=True);r.add_argument('--max-scans',type=int,default=500)
    s=sub.add_parser('record-stop');s.add_argument('id')
    e=sub.add_parser('export');e.add_argument('id')
    a=p.parse_args()
    if a.command=='init':init(a.dir)
    elif a.command=='freeze':freeze(a.dir)
    elif a.command=='capture':capture(a.dir,a.scene)
    elif a.command=='label':label(a.dir,a.scene,a.slots)
    elif a.command=='status':
        state=request('/api/cameras/garage-1/control')
        print(json.dumps({'connected':state['connected'],'auto_capture':state['settings']['auto_capture'],'interval_seconds':state['settings']['interval_seconds'],
                         'capture_mode':state['settings']['capture_mode'],'recordings':request('/api/research/runs')},indent=2,ensure_ascii=False))
    elif a.command=='record-start':print(json.dumps(request('/api/research/runs',dict(name=a.name,camera_setup=a.setup,max_scans=a.max_scans),'POST'),indent=2,ensure_ascii=False))
    elif a.command=='record-stop':print(json.dumps(request(f'/api/research/runs/{a.id}/stop',{},'POST'),indent=2,ensure_ascii=False))
    elif a.command=='export':export_run(a.dir,a.id)

if __name__=='__main__':main()
