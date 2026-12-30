document.getElementById('mac-form').addEventListener('submit', async event => {
  event.preventDefault();
  const output = document.getElementById('mac-result');
  const run = document.getElementById('runs').value;
  if (!run) { output.textContent = 'Select a run first.'; return; }
  try {
    const response = await fetch(`/api/runs/${encodeURIComponent(run)}/mac?address=${encodeURIComponent(document.getElementById('mac-address').value)}`);
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || 'Search failed');
    output.textContent = JSON.stringify(data, null, 2);
  } catch (error) { output.textContent = error.message; }
});
