"""Build the source artifact from explicitly selected, Git-tracked files."""
from pathlib import Path
import subprocess
import sys
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
ROOT_FILES = (
    '.env.example', 'README.md', 'requirements.txt', 'requirements-build.txt',
    'requirements-test.txt', 'network-map.spec', 'run.py',
    'tools/package_source.py',
)


def package(destination):
    tracked = subprocess.check_output(
        ['git', 'ls-files', '-z', '--', 'app', 'tests'], cwd=ROOT
    ).decode('utf-8').split('\0')
    names = sorted(set(ROOT_FILES) | set(filter(None, tracked)))
    for name in names:
        path = ROOT / name
        if not path.is_file() or any(p.is_symlink() for p in (path, *path.parents)):
            raise RuntimeError(f'Missing or symlinked source: {name}')
    with ZipFile(destination, 'w', ZIP_DEFLATED) as archive:
        for name in names:
            archive.write(ROOT / name, name)


if __name__ == '__main__':
    package(sys.argv[1] if len(sys.argv) > 1 else ROOT / 'network-map-source.zip')
