"""Source identity shared by early process startup and native archive compatibility."""
import hashlib,json,os,re

_HEX64=re.compile(r'^[0-9a-f]{64}$')
_CACHE={}


def identity(root):
    preset=os.getenv('PSL_BUILD_IDENTITY','').strip().lower()
    if _HEX64.match(preset):
        return preset
    key=str(root.resolve())
    if key in _CACHE:
        return _CACHE[key]
    baked=root/'.build-identity'
    if baked.is_file():
        val=baked.read_text(encoding='utf-8').strip().lower()
        if _HEX64.match(val):
            _CACHE[key]=val
            return val
    files={}
    for directory in ['apps','adapters','config','legacy_ui','contracts']:
        for path in sorted((root/directory).rglob('*')):
            if path==root/'contracts/implementation-coverage.json':continue
            if path.is_file() and path.suffix in ['.py','.json','.html']:
                files[path.relative_to(root).as_posix()]=hashlib.sha256(path.read_bytes()).hexdigest()
    files['requirements.lock']=hashlib.sha256((root/'requirements.lock').read_bytes()).hexdigest()
    digest=hashlib.sha256(json.dumps(files,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
    _CACHE[key]=digest
    return digest
