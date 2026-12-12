"""Archive historical prompt literals from Git without executing historical Python."""
import argparse,ast,hashlib,json,subprocess
from pathlib import Path

def literal(node,names):
    if isinstance(node,ast.Constant):return node.value
    if isinstance(node,ast.Name) and node.id in names:return names[node.id]
    if isinstance(node,ast.Dict):return {literal(k,names):literal(v,names) for k,v in zip(node.keys,node.values)}
    if isinstance(node,(ast.List,ast.Tuple)):return [literal(v,names) for v in node.elts]
    if isinstance(node,ast.JoinedStr):
        if any(isinstance(v,ast.FormattedValue) and (v.format_spec is not None or v.conversion!=-1) for v in node.values):raise ValueError('Unsupported formatted prompt literal')
        return ''.join(str(literal(v.value,names)) if isinstance(v,ast.FormattedValue) else str(literal(v,names)) for v in node.values)
    if isinstance(node,ast.BinOp) and isinstance(node.op,ast.Add):return literal(node.left,names)+literal(node.right,names)
    raise ValueError('Prompt source contains unsupported expression; no code was executed')

def extract(source):
    names={'SLOT_COUNT':4}
    for node in ast.parse(source).body:
        if isinstance(node,ast.Assign) and len(node.targets)==1 and isinstance(node.targets[0],ast.Name):
            try:names[node.targets[0].id]=literal(node.value,names)
            except ValueError:continue
    return {'system':names['SYSTEM_PROMPT'],'user':names['USER_PROMPT'],'schema':names['RESPONSE_SCHEMA']}

def archive(commit,path='backend/app/prompts.py'):
    repo=Path(__file__).resolve().parents[2]
    commit=subprocess.check_output(['git','rev-parse','--verify',f'{commit}^{{commit}}'],cwd=repo,text=True).strip()
    blob=subprocess.check_output(['git','show',f'{commit}:{path}'],cwd=repo)
    prompt=extract(blob.decode('utf-8-sig'))
    fmt='slots' if 'slots' in prompt['schema']['schema'].get('properties',{}) else 'cars'
    return {'format':fmt,'prompt':prompt,'provenance':{'authenticity':'archived_git','commit':commit,'path':path,
        'source_sha256':hashlib.sha256(blob).hexdigest(),
        'limitation':'This archived prompt is cars-based, not the earlier ordered-slot prompt mentioned in the paper.' if fmt=='cars' else None}}

def audit():
    repo=Path(__file__).resolve().parents[2]
    commits=subprocess.check_output(['git','log','--all','--reverse','--format=%H','--','backend/app/prompts.py'],cwd=repo,text=True).splitlines()
    result=[]
    for commit in commits:
        data=archive(commit);result.append({'commit':commit,'format':data['format'],'source_sha256':data['provenance']['source_sha256']})
    # Inspect dangling blobs only for literal prompt definitions; never print blob text.
    dangling=[]
    fsck=subprocess.run(['git','fsck','--unreachable','--no-reflogs'],cwd=repo,text=True,capture_output=True,check=True)
    for line in fsck.stdout.splitlines():
        parts=line.split()
        if len(parts)==3 and parts[1]=='blob':
            blob=subprocess.check_output(['git','cat-file','blob',parts[2]],cwd=repo)
            if len(blob)>500000 or b'SYSTEM_PROMPT' not in blob:continue
            try:
                prompt=extract(blob.decode('utf-8-sig'));props=prompt['schema']['schema'].get('properties',{})
                dangling.append({'blob':parts[2],'format':'slots' if 'slots' in props else 'cars','sha256':hashlib.sha256(blob).hexdigest()})
            except (ValueError,KeyError,SyntaxError,UnicodeError):continue
    return {'reachable_versions':result,'dangling_prompt_blobs':dangling,
        'ordered_slot_prompt_found':any(r['format']=='slots' for r in result+dangling)}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--commit',default='42f6202');p.add_argument('--output',type=Path);p.add_argument('--audit',action='store_true');a=p.parse_args()
    data=audit() if a.audit else archive(a.commit)
    if a.output:
        a.output.parent.mkdir(parents=True,exist_ok=True)
        if a.output.exists():raise SystemExit('Archive output exists; not overwritten')
        a.output.write_text(json.dumps(data,indent=2,ensure_ascii=False),encoding='utf-8')
    print(json.dumps(data if a.audit else data['provenance'],indent=2))
if __name__=='__main__':main()
