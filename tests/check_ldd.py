import pathlib, subprocess, sys
root = pathlib.Path(sys.argv[1]); errors=[]; count=0
for p in root.rglob('*'):
    if not p.is_file() or p.is_symlink(): continue
    with p.open('rb') as f:
        if f.read(4) != b'\x7fELF': continue
    count+=1
    result=subprocess.run(['ldd',str(p.resolve())],capture_output=True,text=True)
    text=result.stdout+result.stderr
    if 'not found' in text: errors.append((str(p),text))
print('ldd checked',count,'ELF files; missing:',len(errors))
for p,t in errors: print(p,t)
if errors: sys.exit(1)
