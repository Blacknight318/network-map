import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from app.graph import build_graph, _port

ROOT = Path(__file__).resolve().parents[1]

class PortConflictTest(unittest.TestCase):
    def test_synthetic_report_to_browser_analysis(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d/'access.md').write_text('# SPASP-ACCESS1\nDevice ID: DCO-DIST\nInterface: GigabitEthernet1/0/15, Port ID (outgoing port): TwentyFiveGigE1/0/30\n----\nDevice ID: Sally_Port_SW1\nInterface: Gi1/0/15, Port ID (outgoing port): TenGigabitEthernet1/1/4\n')
            (d/'dist.md').write_text('# DCO-DIST\nDevice ID: SPASP-ACCESS1\nInterface: Twe1/0/30, Port ID (outgoing port): Gi1/0/15\n')
            (d/'sally.md').write_text('# Sally_Port_SW1\n')
            graph = build_graph(d, d/'topology.json')
            self.assertEqual(len(graph['edges']), 2)
            self.assertEqual(sorted(len(e['observations']) for e in graph['edges']), [1,2])
            a=next(e for e in graph['edges'] if len(e['observations'])==2)
            self.assertEqual((a['source'],a['target']),('access','dist'))
            self.assertEqual(a['label'],'GigabitEthernet1/0/15 ↔ TwentyFiveGigE1/0/30')
            js="const c=require('./app/static/conflicts.js');let g=JSON.parse(process.argv[1]);console.log(JSON.stringify(c.detect(g)))"
            conflicts=json.loads(subprocess.check_output(['node','-e',js,json.dumps(graph)],cwd=ROOT,text=True))
            self.assertEqual(len(conflicts),1)
            self.assertEqual(conflicts[0]['device'],'SPASP-ACCESS1')
            self.assertEqual({x['peer'] for x in conflicts[0]['claims']},{'DCO-DIST','Sally_Port_SW1'})
            self.assertEqual(_port('TwentyFiveGigE1/0/30'),_port('Twe1/0/30'))

    def test_one_sided_duplicate_lag_missing_and_legacy(self):
        js=r'''const assert=require('assert'),c=require('./app/static/conflicts.js');
const nodes=[{id:'a',label:'A',kind:'switch'},{id:'b',label:'B',kind:'switch'},{id:'c',label:'C',kind:'switch'}];
const e=(target,local,remote)=>({source:'a',target,observations:[{report_id:'a',line:1,local_port:local,remote_port:remote}]});
let g={schema_version:2,nodes,edges:[e('b','Port-channel1','Po2'),e('b','Po1','Port-channel2'),e('c','Gi1/0/1',''),e('c','Gi1/0/2','Te1/1/1')]};
assert.equal(c.detect(g).length,0);g.edges.push(e('c','Po1','Po4'));assert.equal(c.detect(g).length,1);assert.equal(g.edges.length,5);assert.equal(c.detect({nodes,edges:[]}),null);'''
        subprocess.run(['node','-e',js],cwd=ROOT,check=True)
