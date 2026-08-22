(() => {
  const form = document.querySelector('#upload-form');
  if (!form) return;
  const input = document.querySelector('#pdf-file');
  const dropzone = document.querySelector('#dropzone');
  const meta = document.querySelector('#file-meta');
  const message = document.querySelector('#upload-message');
  const submit = document.querySelector('#upload-submit');
  const maxBytes = 250 * 1024 * 1024;
  let submitting = false;

  function showMessage(kind, html) {
    message.hidden = false;
    message.className = `alert alert-${kind}`;
    message.innerHTML = html;
  }
  function clearMessage() { message.hidden = true; message.textContent = ''; }
  function validate(file) {
    clearMessage();
    if (!file) return false;
    if (!file.name.toLowerCase().endsWith('.pdf') && file.type !== 'application/pdf') {
      showMessage('danger', '<strong>Choose a PDF file.</strong> Other file types cannot be processed.');
      return false;
    }
    if (file.size > maxBytes) {
      showMessage('danger', '<strong>This PDF is larger than 250 MB.</strong> Compress it before uploading.');
      return false;
    }
    document.querySelector('#file-name').textContent = file.name;
    document.querySelector('#file-size').textContent = `${(file.size / 1024 / 1024).toFixed(1)} MB · ready to upload`;
    meta.hidden = false; submit.disabled = false; dropzone.classList.add('has-file');
    return true;
  }
  input.addEventListener('change', () => validate(input.files[0]));
  ['dragenter', 'dragover'].forEach(name => dropzone.addEventListener(name, event => { event.preventDefault(); dropzone.classList.add('dragging'); }));
  ['dragleave', 'drop'].forEach(name => dropzone.addEventListener(name, event => { event.preventDefault(); dropzone.classList.remove('dragging'); }));
  dropzone.addEventListener('drop', event => {
    if (!event.dataTransfer.files.length) return;
    input.files = event.dataTransfer.files;
    validate(input.files[0]);
  });
  document.querySelectorAll('.mode-card input').forEach(radio => radio.addEventListener('change', () => {
    document.querySelectorAll('.mode-card').forEach(card => card.classList.toggle('selected', card.contains(document.querySelector('.mode-card input:checked'))));
  }));
  document.querySelector('#clear-file').addEventListener('click', () => {
    input.value = ''; meta.hidden = true; submit.disabled = true; dropzone.classList.remove('has-file'); clearMessage();
  });

  async function upload(force = false) {
    if (submitting) return;
    if (!validate(input.files[0])) return;
    submitting = true;
    submit.disabled = true; submit.textContent = force ? 'Scanning again…' : 'Uploading…';
    try {
      const body = new FormData(form);
      if (force) body.set('force', 'true');
      const response = await fetch('/api/upload', { method: 'POST', body });
      const data = await response.json();
      if (response.ok) { location.assign(data.processing_url); return; }
      if (response.status === 409 && data.detail?.job_id) {
        const done = ['verified', 'completed', 'review_required'].includes(data.detail.status);
        const target = done ? data.detail.result_url : data.detail.processing_url;
        showMessage('warning', `<div><strong>This PDF has already been scanned.</strong><p>Open the existing audit, or bypass this check and scan it again.</p><div class="alert-actions"><a class="button button-primary button-small" href="${target}">Open existing audit</a><button class="button button-secondary button-small" type="button" id="scan-again">Scan again anyway</button></div></div>`);
        document.querySelector('#scan-again').addEventListener('click', () => { submitting = false; upload(true); }, { once: true });
        return;
      }
      showMessage('danger', `<strong>Upload failed.</strong> ${typeof data.detail === 'string' ? data.detail : 'Please try again.'}`);
    } catch (error) {
      showMessage('danger', `<strong>Upload failed.</strong> ${error.message}`);
    } finally {
      submitting = false;
      submit.disabled = false; submit.textContent = 'Start processing';
    }
  }
  form.addEventListener('submit', event => { event.preventDefault(); upload(false); });
})();
