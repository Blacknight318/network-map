# Build natively on each target OS: python -m PyInstaller --clean --noconfirm network-map.spec
from PyInstaller.utils.hooks import collect_submodules

analysis = Analysis(
    ['run.py'],
    datas=[('app/static', 'app/static'), ('app/templates', 'app/templates')],
    hiddenimports=collect_submodules('uvicorn'),
)
pyz = PYZ(analysis.pure)
exe = EXE(pyz, analysis.scripts, [], exclude_binaries=True, name='network-map', console=True)
coll = COLLECT(exe, analysis.binaries, analysis.datas, name='network-map')
