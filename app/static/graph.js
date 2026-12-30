(() => {
  'use strict';
  const $ = id => document.getElementById(id), svg=$('graph'), ns='http://www.w3.org/2000/svg';
  const runs=$('runs'), status=$('status'), refresh=$('refresh'), filter=$('graph-filter'), mode=$('link-filter');
  let activeRun='', graph=null, selected=null, focus=null, positions=new Map(), view={x:0,y:0,k:1}, drag=null;
  const el=(tag,attrs={})=>{const e=document.createElementNS(ns,tag); for(const [k,v] of Object.entries(attrs)) e.setAttribute(k,v); return e;};
  const text=(tag,value,attrs={})=>{const e=el(tag,attrs); e.textContent=value; return e;};
  async function json(url,options){const r=await fetch(url,options); if(!r.ok) throw new Error((await r.json().catch(()=>({}))).detail||r.statusText); return r.status===204?null:r.json();}
  function layout(){
    positions=new Map(); const nodes=graph.nodes || [], edges=graph.edges || [];
    nodes.forEach((n,i)=>{const a=i*2.399963, r=80+20*Math.sqrt(i); positions.set(n.id,{x:600+r*Math.cos(a),y:350+r*Math.sin(a),vx:0,vy:0});});
    // Deterministic, bounded force relaxation; no external assets or continuous CPU use.
    for(let t=0;t<180;t++){
      for(let i=0;i<nodes.length;i++) for(let j=i+1;j<nodes.length;j++){
        const a=positions.get(nodes[i].id),b=positions.get(nodes[j].id); let dx=a.x-b.x,dy=a.y-b.y, d2=Math.max(100,dx*dx+dy*dy), d=Math.sqrt(d2), f=Math.min(4,3500/d2); a.vx+=dx/d*f; a.vy+=dy/d*f; b.vx-=dx/d*f; b.vy-=dy/d*f;
      }
      edges.forEach(e=>{const a=positions.get(e.source),b=positions.get(e.target); if(!a||!b||a===b)return; const dx=b.x-a.x,dy=b.y-a.y,d=Math.max(1,Math.hypot(dx,dy)),f=(d-135)*.003; a.vx+=dx/d*f; a.vy+=dy/d*f; b.vx-=dx/d*f; b.vy-=dy/d*f;});
      for(const p of positions.values()){p.vx=(p.vx+(600-p.x)*.0007)*.8;p.vy=(p.vy+(350-p.y)*.0007)*.8;p.x+=p.vx;p.y+=p.vy;}
    }
  }
  function visible(){
    const nodes=graph?.nodes||[], edges=graph?.edges||[], linked=new Set(); edges.forEach(e=>{linked.add(e.source);linked.add(e.target)});
    const q=filter.value.trim().toLowerCase();
    return nodes.filter(n=>(!focus||focus.has(n.id)) && (!q||String(n.label).toLowerCase().includes(q)) && (mode.value==='connected'?linked.has(n.id):mode.value==='unlinked'?!linked.has(n.id):true));
  }
  function transform(){const g=svg.querySelector('#viewport'); if(g)g.setAttribute('transform',`translate(${view.x} ${view.y}) scale(${view.k})`);}
  function render(){
    if(!graph)return; const nodes=visible(), ids=new Set(nodes.map(n=>n.id)), edges=(graph.edges||[]).filter(e=>ids.has(e.source)&&ids.has(e.target));
    const all=graph.nodes||[], allEdges=graph.edges||[], modern=graph.schema_version===2;
    const counts=ns=>`${ns.filter(n=>n.kind==='switch').length} collected, ${ns.filter(n=>n.kind==='neighbor' && n.resolution==='neighbor-only').length} neighbor-only, ${ns.filter(n=>n.resolution==='unresolved').length} unresolved`;
    const observations=es=>es.reduce((sum,e)=>sum+(e.observations||[]).length,0);
    $('graph-summary').textContent=modern?`Shown: ${counts(nodes)}; ${edges.length} link records, ${observations(edges)} observations. Total: ${counts(all)}; ${allEdges.length} link records, ${observations(allEdges)} observations.`:`Legacy graph: ${nodes.length} nodes shown of ${all.length}; ${edges.length} relationship records shown of ${allEdges.length}. Identity and observation counts unavailable.`;
    $('links-summary').textContent=modern?`${edges.length} link records in view, from ${observations(edges)} observations; unpaired records are not confirmed links.`:`${edges.length} legacy relationship records in view; observation counts unavailable.`; const list=$('links-list');list.replaceChildren();const names=new Map(all.map(n=>[n.id,n.label]));
    edges.forEach(e=>{const li=document.createElement('li'),o=(e.observations||[])[0];li.textContent=o && o.report_id===e.source ? `${names.get(e.source)||e.source} [${o.local_port||'?'}] ↔ ${names.get(e.target)||e.target} [${o.remote_port||'?'}]` : `${names.get(e.source)||e.source} ↔ ${names.get(e.target)||e.target}: ${e.label||'Observed relationship'} (legacy orientation not independently available)`;list.append(li)});
    const warning=$('conflict-warning'), conflicts=TopologyConflicts.detect(graph);warning.replaceChildren();warning.className=conflicts && conflicts.length?'has-conflicts':'';
    if(conflicts===null){warning.textContent='Port conflict analysis unavailable for this legacy graph; endpoint orientation and evidence may be incomplete.';}
    else if(conflicts.length){const p=document.createElement('p');p.textContent=`Potential port conflicts across the entire run: ${conflicts.length}. Multiple observations do not establish which connection is correct; shared media, logical links/LAG, stale or one-sided data, and identity ambiguity can explain them. No records were removed.`;warning.append(p);const ul=document.createElement('ul');conflicts.forEach(c=>{const li=document.createElement('li');li.textContent=`${c.device} [${c.port}] → ${c.claims.map(x=>`${x.peer} [${x.port}] (reports ${[...new Set(x.evidence)].join(', ')})`).join('; ')}`;ul.append(li)});warning.append(ul);}
    else warning.textContent='No potential port conflicts detected among complete, report-backed endpoint observations; this does not verify cabling.';
    svg.replaceChildren(); const layer=el('g',{id:'viewport'});svg.append(layer);
    edges.forEach(e=>{const a=positions.get(e.source),b=positions.get(e.target); if(!a||!b)return;const line=el('line',{x1:a.x,y1:a.y,x2:b.x,y2:b.y,class:'edge'});line.append(text('title',e.label||'Observed relationship'));layer.append(line);});
    nodes.forEach(n=>{const p=positions.get(n.id); if(!p)return;const g=el('g',{class:`node ${n.kind||''} ${n.resolution||''}${selected===n.id?' selected':''}`,transform:`translate(${p.x} ${p.y})`,tabindex:'0',role:'button','aria-label':`Select ${n.label}`});g.dataset.id=n.id;g.append(el('circle',{r:32}),text('text',n.label.length>18?n.label.slice(0,16)+'…':n.label,{'text-anchor':'middle',y:4}),text('title',n.label));g.addEventListener('click',()=>{if(!drag?.moved)select(n.id)});g.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();select(n.id)}});layer.append(g);});
    if(!nodes.length)layer.append(text('text','No matching devices.',{x:30,y:50,class:'empty'})); transform();
    const node=(graph.nodes||[]).find(n=>n.id===selected);$('selection').textContent=node?`Selected: ${node.label}`:'No device selected.';$('focus').disabled=!node;$('expand').disabled=!focus;$('show-all').disabled=!focus;$('open-report').disabled=!node?.report_id;
  }
  function select(id){selected=id;render();}
  function fit(){const pts=visible().map(n=>positions.get(n.id)).filter(Boolean);if(!pts.length){view={x:0,y:0,k:1};transform();return;}const xs=pts.map(p=>p.x),ys=pts.map(p=>p.y),minx=Math.min(...xs)-70,maxx=Math.max(...xs)+70,miny=Math.min(...ys)-70,maxy=Math.max(...ys)+70,k=Math.min(3,1200/(maxx-minx),700/(maxy-miny));view={k,x:(1200-(maxx-minx)*k)/2-minx*k,y:(700-(maxy-miny)*k)/2-miny*k};transform();}
  function expand(){if(!focus)return;const next=new Set(focus);(graph.edges||[]).forEach(e=>{if(focus.has(e.source)||focus.has(e.target)){next.add(e.source);next.add(e.target)}});focus=next;render();fit();}
  $('focus').addEventListener('click',()=>{focus=new Set([selected]);expand();});$('expand').addEventListener('click',expand);$('show-all').addEventListener('click',()=>{focus=null;render();fit();});
  filter.addEventListener('input',()=>{render();fit();});mode.addEventListener('change',()=>{render();fit();});$('fit').addEventListener('click',fit);$('reset').addEventListener('click',()=>{filter.value='';mode.value='all';focus=null;selected=null;layout();render();fit();});
  function point(e){const p=svg.createSVGPoint();p.x=e.clientX;p.y=e.clientY;return p.matrixTransform(svg.getScreenCTM().inverse());}
  svg.addEventListener('wheel',e=>{e.preventDefault();const p=point(e),k=Math.max(.1,Math.min(8,view.k*Math.exp(-e.deltaY*.001)));view.x=p.x-(p.x-view.x)*k/view.k;view.y=p.y-(p.y-view.y)*k/view.k;view.k=k;transform();},{passive:false});
  svg.addEventListener('pointerdown',e=>{if(e.button!==0)return;const g=e.target.closest('.node');const p=point(e);drag={id:g?.dataset.id,start:p,last:p,moved:false};svg.setPointerCapture(e.pointerId);});
  svg.addEventListener('pointermove',e=>{if(!drag)return;const p=point(e),dx=p.x-drag.last.x,dy=p.y-drag.last.y;if(Math.hypot(p.x-drag.start.x,p.y-drag.start.y)>3)drag.moved=true;if(drag.id){const pos=positions.get(drag.id);pos.x+=dx/view.k;pos.y+=dy/view.k;render();}else{view.x+=dx;view.y+=dy;transform();}drag.last=p;});
  svg.addEventListener('pointerup',e=>{if(!drag)return;const state=drag; if(state.id&&!state.moved)select(state.id);drag=null;});svg.addEventListener('pointercancel',()=>{drag=null});
  function appendSafeReport(container,rendered){const parsed=new DOMParser().parseFromString(rendered,'text/html'),allowed=new Set(['H1','H2','P','PRE']);for(const source of parsed.body.children){if(!allowed.has(source.tagName))continue;const target=document.createElement(source.tagName.toLowerCase());target.textContent=source.textContent;container.append(target);}}
  async function loadReport(id){const dialog=$('report-dialog'),report=$('report');dialog.showModal();report.textContent='Loading report…';try{const data=await json(`/api/runs/${encodeURIComponent(activeRun)}/reports/${encodeURIComponent(id)}`);report.replaceChildren();const a=document.createElement('a');a.href=`/api/runs/${encodeURIComponent(activeRun)}/reports/${encodeURIComponent(id)}/download`;a.textContent='Download Markdown';report.append(a);const content=document.createElement('div');appendSafeReport(content,data.html);report.append(content);}catch(e){report.textContent=`Report unavailable: ${e.message}`;}}
  $('open-report').addEventListener('click',()=>{const n=graph.nodes.find(n=>n.id===selected);if(n?.report_id)loadReport(n.report_id)});$('close-report').addEventListener('click',()=>$('report-dialog').close());
  async function loadGraph(id){if(!id)return;const data=await json(`/api/runs/${encodeURIComponent(id)}/graph`);graph=data;activeRun=id;runs.value=id;filter.value='';mode.value='all';focus=null;selected=null;layout();render();fit();}
  async function loadRuns(selectedRun){const entries=await json('/api/runs');runs.replaceChildren();if(!entries.length){runs.append(new Option('No runs available',''));activeRun='';graph=null;svg.replaceChildren();return;}entries.forEach(e=>runs.append(new Option(e.id,e.id)));await loadGraph(selectedRun||activeRun||entries[0].id);}
  runs.addEventListener('change',()=>{const id=runs.value;loadGraph(id).catch(e=>{runs.value=activeRun;status.textContent=`Graph unavailable: ${e.message}`})});
  let pollTimer,lastCompleted;
  async function pollRefresh(){clearTimeout(pollTimer);try{const job=await json('/api/collect/status');if(job.state==='running'){refresh.disabled=true;status.textContent='Collecting network data…';}else{refresh.disabled=false;if(job.state==='completed'&&job.run_id!==lastCompleted){await loadRuns(job.run_id);lastCompleted=job.run_id;const counts={};(job.devices||[]).forEach(d=>{counts[d.state]=(counts[d.state]||0)+1});status.textContent=`Refresh complete. ${Object.entries(counts).map(([s,c])=>`${s}: ${c}`).join('; ')}. Categories reflect collector outcomes, not proof a device is offline.`;}else if(job.state==='failed')status.textContent=job.error;}}catch(e){status.textContent=`Refresh status unavailable: ${e.message}; retrying…`;}finally{pollTimer=setTimeout(pollRefresh,2000);}}
  refresh.addEventListener('click',async()=>{if(!window.confirm('Authorize read-only collection from the configured management targets?'))return;refresh.disabled=true;clearTimeout(pollTimer);try{await json('/api/collect',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({confirmation:'I AUTHORIZE READ ONLY COLLECTION'})});await pollRefresh();}catch(e){refresh.disabled=false;status.textContent=`Unable to start refresh: ${e.message}`;if(e.message==='collection already running')await pollRefresh();}});
  loadRuns().then(pollRefresh).catch(e=>{status.textContent=`Unable to load runs: ${e.message}`;pollRefresh()});
})();