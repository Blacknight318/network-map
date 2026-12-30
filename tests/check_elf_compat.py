#!/usr/bin/env python3
"""Check every ELF file's architecture and imported GLIBC versions."""
import pathlib, re, subprocess, sys
root = pathlib.Path(sys.argv[1]); maximum = (2, 36); found = 0; failures = []
for path in sorted(root.rglob('*')):
    if not path.is_file() or path.is_symlink():
        continue
    with path.open('rb') as f:
        if f.read(4) != b'\x7fELF':
            continue
    found += 1
    header = subprocess.check_output(['readelf', '-h', str(path)], text=True)
    if not re.search(r'Machine:\s+Advanced Micro Devices X86-64', header):
        failures.append(f'{path}: not x86-64')
    data = subprocess.check_output(['readelf', '--version-info', '--wide', str(path)], text=True)
    needs = data.split('Version needs section', 1)[-1] if 'Version needs section' in data else ''
    versions = [tuple(map(int, v.split('.'))) for v in re.findall(r'Name:\s+GLIBC_(\d+(?:\.\d+)+)', needs)]
    top = max(versions, default=())
    print(f'{path.relative_to(root)}: GLIBC_{".".join(map(str, top)) if top else "none"}')
    if top > maximum:
        failures.append(f'{path}: requires GLIBC_{".".join(map(str, top))}')
if not found:
    failures.append('no ELF files found')
print(f'Checked {found} ELF files; limit GLIBC_2.36')
if failures:
    print('\n'.join(failures), file=sys.stderr)
    sys.exit(1)
