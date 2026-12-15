"""Compare, install or roll back this mobile release. Default action is read-only."""
import base64, hashlib, json, pathlib, subprocess, sys, zlib

paths = ("api/mobile.py", "api/sales.py", "www/mobile/index.py", "www/mobile/index.html")
def version(ref, name):
    return subprocess.check_output(["git","show",ref+":"+name]).replace(b"\r\n",b"\n")

action = sys.argv[1] if len(sys.argv)>1 else "check"
assert action in ("check","install","rollback","verify")
base = "8eb53ae1e8"
head = "1274e15403baa3acdbc0a71887852c5b7e08e411"
backup = "20261214_183354"
if sys.argv[2:] == ["grid"]:
    paths = ("www/mobile/index.html",)
    base, head = head, "6aeccca06005162af9bce9c41e84c651081dc7cd"
    backup = "20261214_200602"
elif sys.argv[2:] == ["compact"]:
    paths = ("www/mobile/index.html",)
    base, head = "6aeccca06005162af9bce9c41e84c651081dc7cd", "1b2ece69bfa073b34a3a489c9083c72134ba0818"
    backup = "20261215_144326"
elif sys.argv[2:]:
    raise SystemExit("Unknown release")
payload = {name:[version(base,name).decode(),version(head,name).decode()] for name in paths}
remote = """
import json, base64, hashlib, os, shutil, tempfile, zlib
from pathlib import Path
site = Path('../../sites/erp.solua.one/private')
snap = site/'deployment_snapshots'/(backup[:8]+'-mobile-'+head[:12])
def norm(b):
    return b.replace(b'\\r\\n',b'\\n').decode()
def atomic(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        f.write(data)
    shutil.copymode(path,f.name)
    os.replace(f.name,path)

changes = {}
for name,(old,new) in payload.items():
    path = Path(name)
    data = path.read_bytes()
    if norm(data) != (new if action in ('rollback','verify') else old):
        raise SystemExit('Unexpected production drift: '+name)
    if action == 'verify':
        result = data
        manifest = json.loads((snap/'version.json').read_text())
        assert manifest['commit']==head and hashlib.sha256(data).hexdigest()==manifest['files'][name]
    elif action == 'rollback':
        result = (snap/name).read_bytes()
        assert norm(result)==old
    else:
        import difflib
        lines = data.splitlines(True)
        out = new.splitlines(True)
        matcher = difflib.SequenceMatcher(None,old.splitlines(True),out,autojunk=False)
        for op,i,j,k,l in reversed(matcher.get_opcodes()):
            if op!='equal':
                nl = b'\\r\\n' if lines[min(i,len(lines)-1)].endswith(b'\\r\\n') else b'\\n'
                lines[i:j]=[x.encode().replace(b'\\n',nl) for x in out[k:l]]
        result = b''.join(lines)
        assert norm(result)==new
    if name.endswith('.py'):
        compile(result,name,'exec')
    changes[path]=(data,result)
if action=='install':
    backups=list((site/'backups').glob(backup+'-erp_solua_one-*'))
    assert len(backups)==4 and all(b.is_file() and b.stat().st_size for b in backups)
    snap.mkdir(mode=0o700,parents=True,exist_ok=False)
    for path,(data,result) in changes.items():
        (snap/path).parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(path,snap/path)
        assert (snap/path).read_bytes()==data
    (snap/'version.json').write_text(json.dumps(dict(commit=head,files={str(k):hashlib.sha256(v[1]).hexdigest() for k,v in changes.items()})))
if action in ('install','rollback'):
    done=[]
    try:
        for path,(data,result) in changes.items():
            assert path.read_bytes()==data
            atomic(path,result)
            done.append(path)
            assert path.read_bytes()==result
    except BaseException:
        for path in done:
            atomic(path,changes[path][0])
        raise
print(action,head,snap)
"""
packed=base64.b64encode(zlib.compress(json.dumps(payload).encode()))
code=f"import base64,json,zlib\nbackup={backup!r}\nhead={head!r}\naction={action!r}\npayload=json.loads(zlib.decompress(base64.b64decode({packed!r})))\n"+remote
subprocess.run(["ssh","qq","cd /home/frappe/frappe-bench/apps/solua_home && sudo -u frappe python3 -"],input=code.encode(),check=True)
