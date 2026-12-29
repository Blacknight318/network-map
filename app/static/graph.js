(() => {
  const runs = document.querySelector('#runs');
  const svg = document.querySelector('#graph');
  const report = document.querySelector('#report');
  const status = document.querySelector('#status');
  const refresh = document.querySelector('#refresh');
  const ns = 'http://www.w3.org/2000/svg';
  let activeRun = '';
  const element = (tag, attrs = {}) => { const e = document.createElementNS(ns, tag); Object.entries(attrs).forEach(([k,v]) => e.setAttribute(k, v)); return e; };
  const text = (tag, value, attrs = {}) => { const e = element(tag, attrs); e.textContent = value; return e; };

  async function json(url, options) { const r = await fetch(url, options); if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText); return r.status === 204 ? null : r.json(); }
  function clearGraph() { svg.replaceChildren(); }
  function renderGraph(graph) {
    clearGraph();
    const nodes = graph.nodes || [];
    if (!nodes.length) { svg.append(text('text', 'No switch reports in this run.', {x: 30, y: 50, class: 'empty'})); return; }
    const positions = new Map(); const cx=450, cy=270, radius=Math.min(190, 50 + nodes.length * 12);
    nodes.forEach((node, i) => positions.set(node.id, {x: cx + radius * Math.cos((2*Math.PI*i/nodes.length)-Math.PI/2), y: cy + radius * Math.sin((2*Math.PI*i/nodes.length)-Math.PI/2)}));
    (graph.edges || []).forEach(edge => { const a=positions.get(edge.source), b=positions.get(edge.target); if (!a || !b) return; svg.append(element('line', {x1:a.x,y1:a.y,x2:b.x,y2:b.y,class:'edge'})); });
    nodes.forEach(node => {
      const p=positions.get(node.id), group=element('g', {class:'node '+node.kind, tabindex: node.report_id ? '0':'-1', role: node.report_id ? 'button':'img', 'aria-label':node.label});
      group.append(element('circle', {cx:p.x,cy:p.y,r:44})); group.append(text('text', node.label, {x:p.x,y:p.y+4,'text-anchor':'middle'}));
      if (node.report_id) { const open=()=>loadReport(node.report_id); group.addEventListener('click',open); group.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();open();}}); }
      svg.append(group);
    });
  }
  function appendSafeReport(container, rendered) {
    const parsed = new DOMParser().parseFromString(rendered, 'text/html');
    const allowed = new Set(['H1', 'H2', 'P', 'PRE']);
    for (const source of parsed.body.children) {
      if (!allowed.has(source.tagName)) continue;
      const target = document.createElement(source.tagName.toLowerCase());
      target.textContent = source.textContent; // Never import attributes or parsed markup.
      container.append(target);
    }
  }
  async function loadReport(nodeId) {
    try { status.textContent='Loading report…'; const data=await json(`/api/runs/${encodeURIComponent(activeRun)}/reports/${encodeURIComponent(nodeId)}`); report.replaceChildren(); const actions=document.createElement('div'); actions.className='report-actions'; const download=document.createElement('a'); download.href=`/api/runs/${encodeURIComponent(activeRun)}/reports/${encodeURIComponent(nodeId)}/download`; download.textContent='Download Markdown'; actions.append(download); report.append(actions); const content=document.createElement('div'); appendSafeReport(content, data.html); report.append(content); status.textContent=''; }
    catch(err) { report.textContent=`Report unavailable: ${err.message}`; status.textContent=''; }
  }
  async function loadGraph(runId) { if (!runId) return; const graph=await json(`/api/runs/${encodeURIComponent(runId)}/graph`); renderGraph(graph); activeRun=runId; runs.value=runId; report.textContent='Select a switch node to view its Markdown report.'; }
  async function loadRuns(selected) { const entries=await json('/api/runs'); runs.replaceChildren(); if (!entries.length) { runs.append(new Option('No runs available','')); activeRun=''; clearGraph(); return; } entries.forEach(entry=>runs.append(new Option(entry.id,entry.id))); const id=selected || activeRun || entries[0].id; await loadGraph(id); }
  runs.addEventListener('change',()=>{const selected=runs.value; loadGraph(selected).catch(e=>{runs.value=activeRun;status.textContent=`Graph unavailable: ${e.message}`;});});
  let pollTimer, lastCompleted;
  async function pollRefresh() {
    clearTimeout(pollTimer);
    try {
      const job=await json('/api/collect/status');
      if (job.state==='running') { refresh.disabled=true; status.textContent='Collecting network data…'; }
      else {
        refresh.disabled=false;
        if (job.state==='completed' && job.run_id !== lastCompleted) { await loadRuns(job.run_id); lastCompleted=job.run_id; const failed=job.devices.filter(d=>d.state!=='reachable').length; status.textContent=failed ? `Refresh complete; ${failed} device(s) failed.` : 'Refresh complete.'; }
        else if (job.state==='failed') status.textContent=job.error;
      }
    } catch (err) { status.textContent=`Refresh status unavailable: ${err.message}; retrying…`; }
    finally { pollTimer=setTimeout(pollRefresh, 2000); }
  }
  refresh.addEventListener('click', async ()=>{
    if (!window.confirm('Authorize read-only collection from the configured management targets?')) return;
    refresh.disabled=true; clearTimeout(pollTimer);
    try { await json('/api/collect',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({confirmation:'I AUTHORIZE READ ONLY COLLECTION'})}); await pollRefresh(); }
    catch(e) { refresh.disabled=false; status.textContent=`Unable to start refresh: ${e.message}`; if (e.message==='collection already running') await pollRefresh(); }
  });
  loadRuns().then(pollRefresh).catch(err=>{status.textContent=`Unable to load runs: ${err.message}`; pollRefresh();});
})();
