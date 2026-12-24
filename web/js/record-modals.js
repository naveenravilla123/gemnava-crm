/* Gemnava CRM — modal system, record forms, delete and share actions. */

function renderModal() {
  const modalRoot = document.getElementById('modal-root');
  if (!modalRoot) return;
  if (!state.modal) {
    modalRoot.innerHTML = '';
    document.body.classList.remove('modal-open');
    return;
  }
  const m = state.modal;
  document.body.classList.add('modal-open');
  const sizeClass = m.size === 'lg' ? 'modal-lg' : (m.size === 'sm' ? 'modal-sm' : '');
  modalRoot.innerHTML = `<div class="modal-backdrop" data-action="modal-backdrop">
    <div class="modal-card ${sizeClass}" role="dialog" aria-modal="true" aria-label="${attr(m.title)}">
      <div class="modal-head">
        <div>
          <h2>${esc(m.title)}</h2>
          ${m.subtitle ? `<p>${esc(m.subtitle)}</p>` : ''}
        </div>
        <button type="button" class="icon-btn" data-action="close-modal" aria-label="Close dialog">${icon('x')}</button>
      </div>
      <div class="modal-body">${m.body}</div>
    </div>
  </div>`;
  modalRoot.querySelectorAll('select[name="type"]').forEach((select) => syncFieldConditional(select));
  const first = modalRoot.querySelector('.modal-body input:not([type="checkbox"]):not([disabled]), .modal-body select, .modal-body textarea');
  if (first) {
    setTimeout(() => { try { first.focus(); } catch (err) { /* ignore */ } }, 40);
  }
}

function openModal(modal) {
  state.modal = modal;
  renderModal();
}

function closeModal() {
  state.modal = null;
  document.body.classList.remove('modal-open');
  const modalRoot = document.getElementById('modal-root');
  if (modalRoot) modalRoot.innerHTML = '';
}

function recordInputHtml(field, value, lookupOptions) {
  const id = `rf_${field.api_name}`;
  const name = attr(field.api_name);
  const req = field.required ? 'required' : '';
  const raw = value === null || value === undefined ? '' : value;

  if (field.type === 'textarea') {
    return `<textarea class="input" id="${id}" name="${name}" ${req} placeholder="Add ${attr(field.label.toLowerCase())}...">${esc(raw)}</textarea>`;
  }
  if (field.type === 'checkbox') {
    return `<label class="checkbox-field" for="${id}"><input type="checkbox" id="${id}" name="${name}" ${value === true ? 'checked' : ''} ${req}><span>${esc(field.label)}</span></label>`;
  }
  if (field.type === 'picklist') {
    const options = (field.picklist_values || []).map((option) =>
      `<option value="${attr(option)}" ${raw === option ? 'selected' : ''}>${esc(option)}</option>`).join('');
    return `<select class="input" id="${id}" name="${name}" ${req}>
      <option value="">${field.required ? 'Select an option' : '— None —'}</option>${options}
    </select>`;
  }
  if (field.type === 'multipicklist') {
    const selected = Array.isArray(raw) ? raw : String(raw || '').split(';').filter(Boolean);
    const options = (field.picklist_values || []).map((option) =>
      `<option value="${attr(option)}" ${selected.includes(option) ? 'selected' : ''}>${esc(option)}</option>`).join('');
    return `<select class="input" id="${id}" name="${name}" multiple size="4" ${req}>${options}</select>`;
  }
  if (LOOKUP_TYPES.includes(field.type)) {
    const options = (lookupOptions && lookupOptions[field.reference_to]) || [];
    const missing = raw && !options.some((option) => option.id === raw)
      ? `<option value="${attr(raw)}" selected>Current record</option>` : '';
    return `<select class="input" id="${id}" name="${name}" ${req}>
      <option value="">${field.required ? `Select ${esc(field.label)}` : '— None —'}</option>${missing}
      ${options.map((option) => `<option value="${attr(option.id)}" ${raw === option.id ? 'selected' : ''}>${esc(option.label)}</option>`).join('')}
    </select>`;
  }
  if (field.type === 'number' || field.type === 'integer' || field.type === 'decimal' || field.type === 'currency' || field.type === 'percent') {
    const limits = field.type === 'percent' ? 'min="0" max="100"' : '';
    const step = field.type === 'integer' ? '1' : 'any';
    return `<input class="input" id="${id}" type="number" step="${step}" name="${name}" value="${attr(raw)}" ${limits} ${req} placeholder="0">`;
  }
  if (field.type === 'date') {
    return `<input class="input" id="${id}" type="date" name="${name}" value="${attr(raw)}" ${req}>`;
  }
  if (field.type === 'datetime') {
    const value = raw ? String(raw).slice(0, 16) : '';
    return `<input class="input" id="${id}" type="datetime-local" name="${name}" value="${attr(value)}" ${req}>`;
  }
  if (field.type === 'email') {
    return `<input class="input" id="${id}" type="email" name="${name}" value="${attr(raw)}" ${req} placeholder="name@example.com">`;
  }
  if (field.type === 'url') {
    return `<input class="input" id="${id}" type="url" name="${name}" value="${attr(raw)}" ${req} placeholder="https://example.com">`;
  }
  if (field.type === 'phone') {
    return `<input class="input" id="${id}" type="tel" name="${name}" value="${attr(raw)}" ${req} placeholder="+1 (555) 010-0100">`;
  }
  return `<input class="input" id="${id}" type="text" name="${name}" value="${attr(raw)}" maxlength="255" ${req} placeholder="Add ${attr(field.label.toLowerCase())}">`;
}

function recordFormFieldHtml(field, value, lookupOptions) {
  const wide = (field.type === 'textarea' || field.type === 'multipicklist') ? 'span-2' : '';
  if (field.type === 'checkbox') {
    return `<div class="form-field ${wide}">${recordInputHtml(field, value, lookupOptions)}</div>`;
  }
  const req = field.required ? ' <span class="req">*</span>' : '';
  return `<div class="form-field ${wide}">
    <label class="form-label" for="rf_${attr(field.api_name)}">${esc(field.label)}${req}</label>
    ${recordInputHtml(field, value, lookupOptions)}
  </div>`;
}

function layoutOrderedFields(obj, layout, predicate) {
  const fields = obj.fields || [];
  const map = Object.fromEntries(fields.map((field) => [field.api_name, field]));
  const order = [];
  const seen = new Set();
  ((layout && layout.sections) || []).forEach((section) => (section.fields || []).forEach((apiName) => {
    if (map[apiName] && !seen.has(apiName)) { seen.add(apiName); order.push(map[apiName]); }
  }));
  fields.forEach((field) => { if (!seen.has(field.api_name) && !order.some((item) => item.api_name === field.api_name)) order.push(field); });
  return order.filter(predicate);
}

function openRecordModal(mode, obj, record, lookupOptions) {
  const isCreate = mode === 'create';
  const layoutSource = isCreate ? (state.list && state.list.data) : (state.detail && state.detail.data);
  const editable = layoutOrderedFields(obj, layoutSource && layoutSource.layout, (field) => field.can_edit);
  const blocking = isCreate ? (obj.fields || []).filter((field) => field.required && !field.can_edit) : [];
  const title = isCreate ? `New ${obj.label.toLowerCase()}` : `Edit ${obj.label.toLowerCase()}`;
  const subtitle = isCreate ? 'Fields marked with * are required. You will own the new record.' : (record ? record.title : '');
  let body;

  if (blocking.length) {
    body = `<div class="notice notice-warn modal-warning">${icon('alert')}<span>You cannot create this record because required fields are read-only for you: <strong>${blocking.map((field) => esc(field.label)).join(', ')}</strong>. Ask an administrator to grant field access.</span></div>
      <div class="modal-footer"><button type="button" class="btn btn-secondary" data-action="close-modal">Close</button></div>`;
  } else if (!editable.length) {
    body = `<p class="muted">You ${isCreate ? 'do not have permission to edit any fields on this object' : 'have read-only access to all fields on this record'}.</p>
      <div class="modal-footer"><button type="button" class="btn btn-secondary" data-action="close-modal">Close</button></div>`;
  } else {
    const lookup = lookupOptions || {};
    const fieldsHtml = editable.map((field) => {
      let value = null;
      if (!isCreate && record) value = record.values[field.api_name];
      if (field.type === 'checkbox' && value === null) value = false;
      return recordFormFieldHtml(field, value, lookup);
    }).join('');
    body = `<form id="record-form" data-form="record" data-mode="${mode}" data-object="${attr(obj.api_name)}" data-record-id="${isCreate || !record ? '' : attr(record.id)}" autocomplete="off">
      <div id="record-form-error" class="form-error" hidden></div>
      <div class="form-grid">${fieldsHtml}</div>
      <div class="modal-footer">
        <button type="button" class="btn btn-secondary" data-action="close-modal">Cancel</button>
        <button type="submit" class="btn btn-primary">${isCreate ? 'Create' : 'Save changes'}</button>
      </div>
    </form>`;
  }

  openModal({ type: 'record', title, subtitle, body, size: editable.length > 4 ? 'lg' : 'md' });
}

async function handleRecordSubmit(form) {
  const mode = form.dataset.mode;
  const apiName = form.dataset.object;
  const recordId = form.dataset.recordId;
  const errorEl = document.getElementById('record-form-error');
  const button = form.querySelector('button[type="submit"]');
  const source = mode === 'create' ? (state.list && state.list.data) : (state.detail && state.detail.data);
  const obj = source && source.object;
  if (!obj) return;

  const payload = {};
  (obj.fields || []).filter((field) => field.can_edit).forEach((field) => {
    const el = form.elements.namedItem(field.api_name);
    if (!el) return;
    if (field.type === 'checkbox') payload[field.api_name] = el.checked;
    else if (field.type === 'multipicklist') payload[field.api_name] = Array.from(el.selectedOptions || []).map((option) => option.value);
    else payload[field.api_name] = el.value;
  });

  if (errorEl) { errorEl.hidden = true; errorEl.textContent = ''; }
  const original = button.textContent;
  button.disabled = true;
  button.textContent = 'Saving...';
  try {
    if (mode === 'create') {
      const res = await api(`/api/objects/${encodeURIComponent(apiName)}/records`, { method: 'POST', body: payload });
      closeModal();
      state.pendingToast = { message: `${obj.label} created.` };
      const target = `#/r/${encodeURIComponent(res.id)}`;
      if (location.hash === target) await route(); else location.hash = target;
    } else {
      await api(`/api/records/${encodeURIComponent(recordId)}`, { method: 'PATCH', body: payload });
      closeModal();
      state.pendingToast = { message: `${obj.label} updated.` };
      await route();
    }
  } catch (err) {
    if (errorEl) {
      errorEl.textContent = err.message || 'Could not save this record.';
      errorEl.hidden = false;
    }
    button.disabled = false;
    button.textContent = original;
  }
}

function openDeleteModal() {
  const data = state.detail && state.detail.data;
  if (!data) return;
  const obj = data.object;
  const record = data.record;
  openModal({
    type: 'delete',
    size: 'sm',
    title: `Delete ${obj.label.toLowerCase()}?`,
    body: `<div class="danger-copy">You are about to delete <strong>${esc(record.title)}</strong>. This action cannot be undone. Any manual shares on this record are removed too.</div>
      <div class="modal-footer">
        <button type="button" class="btn btn-secondary" data-action="close-modal">Cancel</button>
        <button type="button" class="btn btn-danger" data-action="confirm-delete">${icon('trash')} Delete record</button>
      </div>`,
  });
}

async function confirmDelete(button) {
  const data = state.detail && state.detail.data;
  if (!data) return;
  const obj = data.object;
  const record = data.record;
  button.disabled = true;
  button.textContent = 'Deleting...';
  try {
    await api(`/api/records/${encodeURIComponent(record.id)}`, { method: 'DELETE' });
    closeModal();
    state.pendingToast = { message: `${obj.label} deleted.` };
    const target = `#/o/${encodeURIComponent(obj.api_name)}`;
    if (location.hash === target) await route(); else location.hash = target;
  } catch (err) {
    button.disabled = false;
    button.innerHTML = `${icon('trash')} Delete record`;
    showToast(err.message || 'Could not delete this record.', 'error');
  }
}

async function handleShareSubmit(form) {
  const recordId = form.dataset.recordId;
  const errorEl = document.getElementById('share-error');
  const button = form.querySelector('button[type="submit"]');
  if (errorEl) { errorEl.hidden = true; errorEl.textContent = ''; }
  button.disabled = true;
  try {
    await api(`/api/records/${encodeURIComponent(recordId)}/share`, {
      method: 'POST',
      body: {
        user_id: form.elements.namedItem('user_id').value,
        access: form.elements.namedItem('access').value,
      },
    });
    state.pendingToast = { message: 'Record shared.' };
    await route();
  } catch (err) {
    if (errorEl) {
      errorEl.textContent = err.message || 'Could not share this record.';
      errorEl.hidden = false;
    }
    button.disabled = false;
  }
}

async function removeShare(userId) {
  const data = state.detail && state.detail.data;
  if (!data) return;
  const share = (data.shares || []).find((item) => item.user_id === userId);
  try {
    await api(`/api/records/${encodeURIComponent(data.record.id)}/share/${encodeURIComponent(userId)}`, { method: 'DELETE' });
    state.pendingToast = { message: `Share for ${share ? share.name : 'user'} removed.` };
    await route();
  } catch (err) {
    showToast(err.message || 'Could not remove this share.', 'error');
  }
}
