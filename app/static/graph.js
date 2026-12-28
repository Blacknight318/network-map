(() => {
  const runs = document.querySelector('#runs');
  const svg = document.querySelector('#graph');
  const report = document.querySelector('#report');
  const status = document.querySelector('#status');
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
  async function loadGraph() { if (!activeRun) return; status.textContent='Loading graph…'; try { renderGraph(await json(`/api/runs/${encodeURIComponent(activeRun)}/graph`)); status.textContent=''; } catch(err) { clearGraph(); status.textContent=`Graph unavailable: ${err.message}`; } }
  async function loadRuns() { const entries=await json('/api/runs'); runs.replaceChildren(); if (!entries.length) { runs.append(new Option('No runs available','')); activeRun=''; clearGraph(); return; } entries.forEach(entry=>runs.append(new Option(entry.id,entry.id))); activeRun=runs.value; await loadGraph(); }
  runs.addEventListener('change',()=>{activeRun=runs.value; report.replaceChildren(); const prompt=document.createElement('p'); prompt.textContent='Select a switch node to view its Markdown report.'; report.append(prompt);loadGraph();});
  document.querySelector('#refresh').addEventListener('click',()=>loadRuns().catch(e=>status.textContent=e.message));
  document.querySelector('#credentials').addEventListener('submit', async event => { event.preventDefault(); const form=new FormData(event.currentTarget); const payload=Object.fromEntries(form.entries()); const message=document.querySelector('#credential-status'); try { await json('/api/credentials',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)}); event.currentTarget.reset(); message.textContent='Encrypted profile saved.'; } catch(err) { message.textContent=`Unable to save: ${err.message}`; } });
  loadRuns().catch(err=>status.textContent=`Unable to load runs: ${err.message}`);
})();
