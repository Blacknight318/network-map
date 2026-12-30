import json, pathlib, subprocess, time, urllib.request
exe=pathlib.Path('/work/verified/network-map/network-map')
p=subprocess.Popen([str(exe)],cwd='/tmp',stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
try:
 for i in range(100):
  try:
   with urllib.request.urlopen('http://127.0.0.1:8789/health',timeout=1) as r: health=json.load(r)
   break
  except OSError:
   if p.poll() is not None: raise RuntimeError('server exited')
   time.sleep(.1)
 else: raise RuntimeError('server timeout')
 assert health.get('status')=='ok',health
 with urllib.request.urlopen('http://127.0.0.1:8789/',timeout=3) as r: assert r.status==200 and b'<html' in r.read().lower()
 print('PASS /health',health,'and / HTML 200')
finally:
 p.terminate();p.wait(timeout=10)
