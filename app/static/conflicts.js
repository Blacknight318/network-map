/* Evidence-only conflict detection; does not infer physical cabling. */
(function(root) {
  'use strict';
  function port(value) {
    const p=String(value||'').replace(/\s+/g,'').toLowerCase();
    const names=[['twentyfivegigabitethernet','twe'],['twentyfivegige','twe'],['tengigabitethernet','te'],['fortygigabitethernet','fo'],['hundredgigabitethernet','hu'],['gigabitethernet','gi'],['fastethernet','fa'],['ethernet','eth'],['port-channel','po']];
    for(const [long,short] of names) if(p.startsWith(long)) return short+p.slice(long.length);
    return p;
  }
  function detect(graph) {
    if(graph.schema_version!==2) return null;
    const nodes=new Map((graph.nodes||[]).map(n=>[n.id,n])), groups=new Map();
    for(const e of graph.edges||[]) {
      const obs=e.observations||[]; if(!obs.length) continue;
      // Graph construction orients source and target to the first observation.
      const first=obs[0], a=nodes.get(e.source), b=nodes.get(e.target);
      if(!a||!b||first.report_id!==e.source) continue;
      for(const [self,local,peer,remote] of [[a,first.local_port,b,first.remote_port],[b,first.remote_port,a,first.local_port]]) {
        if(self.kind!=='switch'||!port(local)||!port(remote)) continue;
        const key=JSON.stringify([self.id,port(local)]);
        // Observation-local unresolved IDs are not proof of different devices.
        const peerId=peer.kind==='switch'?'id:'+peer.id:'name:'+String(peer.label||'').trim().replace(/\.$/,'').toLowerCase();
        const claim=JSON.stringify([peerId,port(remote)]);
        if(!groups.has(key)) groups.set(key,{device:self.label,port:local,claims:new Map()});
        const g=groups.get(key);
        if(!g.claims.has(claim)) g.claims.set(claim,{peer:peer.label,port:remote,evidence:[]});
        g.claims.get(claim).evidence.push(...obs.map(o=>`${o.report_id}:${o.line}`));
      }
    }
    return [...groups.values()].filter(g=>g.claims.size>1).map(g=>({device:g.device,port:g.port,claims:[...g.claims.values()]}));
  }
  const api={detect,port}; if(typeof module!=='undefined'&&module.exports) module.exports=api; else root.TopologyConflicts=api;
})(typeof globalThis!=='undefined'?globalThis:this);
