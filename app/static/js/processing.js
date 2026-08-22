(() => {
  const root = document.querySelector('.processing-panel');
  if (!root) return;
  const jobId = root.dataset.jobId;
  const phases = ['rendering', 'detecting', 'ocr', 'validating'];
  const labels = { rendering: 'Rendering source pages', detecting: 'Detecting voter-card slots', ocr: 'Reading voter fields', validating: 'Reconciling coverage and totals', queued: 'Waiting to start' };
  let stopped = false;
  const set = (id, value) => { const node = document.querySelector(id); if (node) node.textContent = value; };
  function paintPhase(phase) {
    const current = phases.indexOf(phase);
    document.querySelectorAll('.stepper li').forEach((item, index) => {
      item.classList.toggle('complete', index < current);
      item.classList.toggle('active', index === current);
    });
  }
  async function poll() {
    if (stopped) return;
    try {
      const response = await fetch(`/api/jobs/${jobId}`, { cache: 'no-store' });
      const data = await response.json();
      set('#percent', `${Number(data.progress || 0).toFixed(1)}%`);
      document.querySelector('#progress-bar').style.width = `${data.progress || 0}%`;
      set('#phase-label', data.error_message || labels[data.phase] || data.phase || data.status);
      set('#current-page', `${data.current_page || 0} / ${data.total_pages || '—'}`);
      set('#pages-complete', `${data.pages_processed || 0} / ${data.total_pages || '—'}`);
      set('#voters-saved', data.voters_extracted || 0);
      set('#review-count', data.needs_review_count || 0);
      set('#coverage-value', `${Number(data.coverage_percent || 0).toFixed(1)}%`);
      set('#coverage-detail', `${data.accounted_slots || 0} of ${data.expected_slots || 0} detected card slots accounted for · ${data.ocr_failed_slots || 0} OCR failures retained`);
      set('#process-message', `${labels[data.phase] || data.phase || data.status}. Live status refreshes automatically.`);
      if (data.rss_mb != null) set('#process-message', `${labels[data.phase] || data.phase || data.status}. Memory ${Number(data.rss_mb).toFixed(1)} MB · live status refreshes automatically.`);
      paintPhase(data.phase);
      if (['verified', 'completed', 'review_required'].includes(data.status)) { stopped = true; location.assign(`/jobs/${jobId}`); return; }
      if (['failed', 'failed_resource_limit'].includes(data.status)) {
        stopped = true;
        document.querySelector('#failure-actions').hidden = false;
        set('#failure-message', data.error_message || 'The worker stopped before processing completed.');
      }
    } catch (_) { set('#process-message', 'Connection interrupted. Retrying…'); }
    if (!stopped) setTimeout(poll, 1500);
  }
  document.querySelector('#retry-job')?.addEventListener('click', async event => {
    const button = event.currentTarget;
    button.disabled = true; button.textContent = 'Restarting…';
    try {
      const response = await fetch(`/api/jobs/${jobId}/retry`, { method: 'POST' });
      if (!response.ok) throw new Error((await response.json()).detail || 'Retry could not start');
      location.reload();
    } catch (error) {
      button.disabled = false; button.textContent = 'Retry this PDF';
      set('#failure-message', error.message);
    }
  });
  poll();
})();
