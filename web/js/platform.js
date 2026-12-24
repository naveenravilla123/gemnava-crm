/* Gemnava CRM — apps, Customer 360, data exchange, templates, audit, jobs, and record actions. */

function appView(route, data) {
  const app = data && data.app;
  if (!app) return loadingView();
  const objects = (data && data.objects) || [];
  const tabs = app.tabs || [];
  const landing = tabs.find((tab) => tab.object_api === app.landing) || tabs[0];
  const tabCards = tabs.filter((tab) => tab.object_api).map((tab) => {
    const obj = objects.find((item) => item.api_name === tab.object_api) || {};
    return `<a class="object-tile ${obj.kind === 'custom' ? 'is-custom' : ''}" href="#/o/${encodeURIComponent(tab.object_api)}">
      <span class="object-tile-icon">${icon(tab.object_api === 'Account' ? 'account' : (tab.object_api === 'Contact' ? 'contact' : (tab.object_api === 'Case' ? 'case' : 'cube')))}</span>
      <span class="object-tile-meta">
        <span class="object-tile-name">${esc(tab.label)}</span>
        <span class="object-tile-count">${esc(tab.object_api)}${obj.label ? ` · ${esc(obj.label)}` : ''}</span>
      </span>
      ${icon('chevron-right', 'icon-arrow')}
    </a>`;
  }).join('');
  return `
    <section class="home-hero" style="--hero-accent:${attr(app.color || '#0e7490')}">
      <div>
        <p class="eyebrow">App</p>
        <h1>${esc(app.label)}</h1>
        <p>${esc(app.description || 'Open a tab to see its records.')}</p>
      </div>
      <div class="hero-chips">
        <a class="btn btn-primary" href="#/o/${encodeURIComponent(landing ? landing.object_api : '')}">Open ${esc(landing ? landing.label : 'workspace')}</a>
      </div>
    </section>
    <section class="card home-card">
      <div class="card-head"><div><h2 class="card-title">Tabs</h2><p class="card-sub">Only tabs allowed for your profile are shown.</p></div></div>
      <div class="object-grid">${tabCards || '<div class="empty-inline">No tabs are available in this app.</div>'}</div>
    </section>`;
}

function c360TabsHtml() {
  const c360 = state.c360;
  if (!c360) return '';
  const tabs = c360.data.tabs || [];
  const active = tabs.find((tab) => tab.key === c360.tab) || tabs[0];
  const tabButtons = tabs.map((tab) =>
    `<button type="button" class="sec-tab ${active && tab.key === active.key ? 'active' : ''}" data-action="c360-tab" data-tab="${attr(tab.key)}">${esc(tab.label)}</button>`).join('');
  return `<div class="security-tabs">${tabButtons}</div>${active ? c360TabBody(active) : ''}`;
}

function c360TabBody(tab) {
  const arrays = Object.entries(tab).filter(([, value]) => Array.isArray(value) && value.length && typeof value[0] === 'object');
  if (!arrays.length) return '<div class="empty-inline" style="margin-top:16px">No records to show in this tab.</div>';
  return `<div class="c360-sections">${arrays.map(([name, rows]) => {
    const label = name.replace(/_/g, ' ').replace(/\b\w/g, (ch) => ch.toUpperCase());
    return `<div class="c360-section">
      <h3 class="side-title">${esc(label)} <span class="muted">(${rows.length})</span></h3>
      <div class="table-wrap"><table class="data-table compact">
        <thead><tr><th>Record</th><th>Details</th></tr></thead>
        <tbody>${rows.slice(0, 12).map((row) => {
          const title = row.title || row.Name || row.Subject || row.id || 'Record';
          const bits = [];
          const values = row.values || row;
          Object.entries(values).slice(0, 4).forEach(([key, value]) => {
            if (value === null || value === undefined || value === '' || typeof value === 'object') return;
            bits.push(`${key}: ${value}`);
          });
          return `<tr><td>${row.id ? `<a class="record-link" href="#/r/${encodeURIComponent(row.id)}">${esc(title)}</a>` : esc(title)}</td><td class="muted">${esc(bits.join(' · '))}</td></tr>`;
        }).join('')}</tbody>
      </table></div>
    </div>`;
  }).join('')}</div>`;
}

function c360View(data) {
  if (!data) return loadingView();
  return `
    <a class="back-link" href="#/r/${encodeURIComponent(data.account_id)}">${icon('arrow-left')} Back to account</a>
    <div class="detail-head">
      <div class="detail-title-row">
        <div class="page-icon">${icon('account')}</div>
        <div>
          <h1 class="detail-title">${esc(data.title)}</h1>
          <p class="page-sub">Customer 360 · tabs follow installed apps: ${(data.installed_apps || []).join(', ') || 'none'}</p>
        </div>
      </div>
    </div>
    <section class="card detail-main" id="c360-body">${c360TabsHtml()}</section>`;
}

function rerenderC360() {
  const host = document.getElementById('c360-body');
  if (host) host.innerHTML = c360TabsHtml();
}

/* ---------- Platform actions ---------- */

async function switchTenant(tenantId) {
  try {
    await api('/api/session/tenant', { method: 'POST', body: { tenant_id: tenantId } });
    const me = await api('/api/me');
    applySessionData(me);
    state.objects = [];
    state.list = null;
    state.detail = null;
    state.appData = null;
    state.c360 = null;
    state.setup = freshSetup();
    await loadNavObjects();
    history.replaceState(null, '', location.pathname + '#/home');
    await route();
    showToast(`Switched to ${(state.org && state.org.name) || 'business'}.`);
  } catch (err) {
    showToast(err.message || 'Could not switch business.', 'error');
  }
}

async function openApp(apiName) {
  setActiveApp(apiName);
  if (apiName) location.hash = `#/app/${encodeURIComponent(apiName)}`;
  else { history.replaceState(null, '', '#/home'); await route(); }
}

function downloadText(filename, text, mime) {
  const blob = new Blob([text], { type: mime || 'text/plain;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function exportRecordsCsv() {
  const data = state.list && state.list.data;
  if (!data) return;
  try {
    const res = await api(`/api/objects/${encodeURIComponent(data.object.api_name)}/export?format=csv`);
    downloadText(res.filename || `${data.object.api_name}.csv`, res.csv, 'text/csv;charset=utf-8');
    showToast(`Exported ${res.count} records.`);
  } catch (err) {
    showToast(err.message || 'Could not export records.', 'error');
  }
}

function openImportModal(apiName) {
  const data = state.list && state.list.data;
  const obj = data && data.object;
  const preset = apiName || (obj && obj.api_name) || 'Account';
  const options = (state.objects || []).map((item) =>
    `<option value="${attr(item.api_name)}" ${item.api_name === preset ? 'selected' : ''}>${esc(item.label)} (${esc(item.api_name)})</option>`).join('');
  openModal({
    type: 'import', size: 'lg', title: 'Import records',
    subtitle: 'Paste CSV text or JSON rows. A dry run checks rows without saving.',
    body: `<form id="import-form" data-form="import" autocomplete="off">
      <div id="import-form-error" class="form-error" hidden></div>
      <div class="form-grid">
        <div class="form-field"><label class="form-label" for="imp_object">Object</label>
          <select class="input" id="imp_object" name="object_api">${options}</select></div>
        <div class="form-field"><label class="form-label" for="imp_mode">Mode</label>
          <select class="input" id="imp_mode" name="mode"><option value="create">Create only</option><option value="upsert">Create or update</option></select></div>
        <div class="form-field"><label class="form-label" for="imp_key">External key field (for upsert)</label>
          <input class="input" id="imp_key" name="external_key" placeholder="e.g. ExternalKey__c"></div>
        <div class="form-field"><label class="form-label" for="imp_format">Format</label>
          <select class="input" id="imp_format" name="format"><option value="csv">CSV</option><option value="json">JSON</option></select></div>
        <div class="form-field span-2"><label class="form-label" for="imp_data">File content</label>
          <textarea class="input mono" id="imp_data" name="data" rows="7" placeholder="Name,Industry&#10;Acme,Retail" required></textarea>
          <p class="help-text">Generated and read-only fields are skipped. Dry run is the default.</p></div>
      </div>
      <div class="modal-footer">
        <button type="button" class="btn btn-secondary" data-action="close-modal">Cancel</button>
        <button type="submit" class="btn btn-secondary" name="dry" value="1">Dry run</button>
        <button type="submit" class="btn btn-primary" name="dry" value="0" data-import-real>Import now</button>
      </div>
      <div id="import-result" class="import-result"></div>
    </form>`,
  });
  state.modal.importReal = false;
}

async function handleImportSubmit(form, submitter) {
  const errorEl = document.getElementById('import-form-error');
  const resultEl = document.getElementById('import-result');
  const raw = form.elements.namedItem('data').value;
  const format = form.elements.namedItem('format').value;
  const mode = form.elements.namedItem('mode').value;
  const objectApi = form.elements.namedItem('object_api').value;
  const externalKey = form.elements.namedItem('external_key').value.trim();
  const dryRun = !(submitter && submitter.value === '0');
  let data = raw;
  if (format === 'json') {
    try { data = JSON.parse(raw); } catch (err) { data = raw; }
  }
  const body = { format, mode, dry_run: dryRun, data };
  if (externalKey) body.external_key = externalKey;
  if (errorEl) { errorEl.hidden = true; errorEl.textContent = ''; }
  if (resultEl) resultEl.innerHTML = '<p class="muted">Checking rows...</p>';
  try {
    const res = await api(`/api/objects/${encodeURIComponent(objectApi)}/import`, { method: 'POST', body });
    const rows = (res.results || []).map((row) =>
      `<tr><td>${esc(row.row)}</td><td><span class="pill ${row.status === 'error' ? 'pill-red' : 'pill-green'}">${esc(row.status)}</span></td><td>${esc(row.error || row.id || '')}</td></tr>`).join('');
    if (resultEl) resultEl.innerHTML = `<div class="notice ${res.errors ? 'notice-warn' : 'notice-info'}" style="margin-top:14px">${icon('database')}<span>${esc(res.dry_run ? 'Dry run' : 'Import')} result: ${res.created} created, ${res.updated} updated, ${res.errors} errors of ${res.total} rows.</span></div>
      <div class="table-wrap"><table class="data-table compact"><thead><tr><th>Row</th><th>Status</th><th>Detail</th></tr></thead><tbody>${rows}</tbody></table></div>`;
    if (!dryRun && res.created + res.updated > 0) {
      state.pendingToast = { message: `Import saved: ${res.created} created, ${res.updated} updated.` };
      await loadNavObjects();
      if (state.list && state.list.data && state.list.data.object.api_name === objectApi) state.list = null;
    }
  } catch (err) {
    if (errorEl) { errorEl.textContent = err.message || 'Could not import rows.'; errorEl.hidden = false; }
    if (resultEl) resultEl.innerHTML = '';
  }
}

/* ---------- Record business actions ---------- */

async function runRecordAction(key) {
  const data = state.detail && state.detail.data;
  if (!data) return;
  const obj = data.object;
  const record = data.record;
  try {
    if (key === 'customer-360') {
      location.hash = `#/c360/${encodeURIComponent(record.id)}`;
      return;
    }
    if (key === 'convert-lead') {
      openModal({
        type: 'action', size: 'md', title: 'Convert lead', subtitle: record.title,
        body: `<form id="action-form" data-form="action" data-key="convert-lead" data-record-id="${attr(record.id)}" autocomplete="off">
          <div id="action-form-error" class="form-error" hidden></div>
          <div class="form-grid">
            <div class="form-field"><label class="form-label" for="conv_account">Account name</label>
              <input class="input" id="conv_account" name="account_name" value="${attr(record.values.Company || record.title)}"></div>
            <div class="form-field"><label class="form-label" for="conv_opp">Opportunity name</label>
              <input class="input" id="conv_opp" name="opportunity_name" placeholder="Optional"></div>
            <div class="form-field"><label class="form-label" for="conv_amount">Amount</label>
              <input class="input" id="conv_amount" name="amount" type="number" step="any" placeholder="0"></div>
            <div class="form-field"><label class="form-label" for="conv_close">Close date</label>
              <input class="input" id="conv_close" name="close_date" type="date"></div>
            <div class="form-field span-2"><label class="checkbox-field" for="conv_opp_create"><input type="checkbox" id="conv_opp_create" name="create_opportunity" checked><span>Create an opportunity</span></label></div>
          </div>
          <div class="modal-footer"><button type="button" class="btn btn-secondary" data-action="close-modal">Cancel</button>
          <button type="submit" class="btn btn-primary">Convert lead</button></div>
        </form>`,
      });
      return;
    }
    if (key === 'quote-submit' || key === 'quote-approve' || key === 'quote-accept' || key === 'quote-order') {
      const action = key.replace('quote-', '');
      const res = await api(`/api/quotes/${encodeURIComponent(record.id)}/${action}`, { method: 'POST', body: {} });
      showToast(action === 'order' ? `Order ${res.already_created ? 'already exists' : 'created'}${res.order_id ? '' : ''}.` : `Quote ${action} complete.`);
      state.pendingToast = { message: `Quote updated: ${action}.` };
      await route();
      return;
    }
    if (key === 'ship-item') {
      openModal({
        type: 'action', size: 'sm', title: 'Ship quantity', subtitle: record.title,
        body: `<form id="action-form" data-form="action" data-key="ship-item" data-record-id="${attr(record.id)}" autocomplete="off">
          <div id="action-form-error" class="form-error" hidden></div>
          <div class="form-grid">
            <div class="form-field span-2"><label class="form-label" for="ship_qty">Quantity to ship</label>
              <input class="input" id="ship_qty" name="quantity" type="number" min="1" step="1" value="1" required></div>
            <div class="form-field span-2"><label class="form-label" for="ship_serials">Serial numbers (optional)</label>
              <input class="input" id="ship_serials" name="serials" placeholder="SN-001, SN-002"><p class="help-text">One serial per unit for serial-tracked products.</p></div>
          </div>
          <div class="modal-footer"><button type="button" class="btn btn-secondary" data-action="close-modal">Cancel</button>
          <button type="submit" class="btn btn-primary">Ship</button></div>
        </form>`,
      });
      return;
    }
    if (key === 'case-comment' || key === 'case-assign') {
      const isComment = key === 'case-comment';
      openModal({
        type: 'action', size: 'md', title: isComment ? 'Add comment' : 'Route and assign case', subtitle: record.title,
        body: `<form id="action-form" data-form="action" data-key="${attr(key)}" data-record-id="${attr(record.id)}" autocomplete="off">
          <div id="action-form-error" class="form-error" hidden></div>
          <div class="form-grid">
            ${isComment ? `<div class="form-field span-2"><label class="form-label" for="case_body">Comment</label>
              <textarea class="input" id="case_body" name="body" rows="4" required></textarea></div>`
            : `<div class="form-field"><label class="form-label" for="case_queue">Queue</label>
              <select class="input" id="case_queue" name="queue"><option>Support</option><option>Field Service</option><option>Billing</option></select></div>
              <div class="form-field"><label class="form-label" for="case_assigned">Assign to</label>
              <select class="input" id="case_assigned" name="assigned_to"><option value="">Unassigned</option>
              ${(state.detail.data.share_candidates || []).map((user) => `<option value="${attr(user.id)}">${esc(user.name)}</option>`).join('')}</select></div>`}
          </div>
          <div class="modal-footer"><button type="button" class="btn btn-secondary" data-action="close-modal">Cancel</button>
          <button type="submit" class="btn btn-primary">${isComment ? 'Add comment' : 'Save routing'}</button></div>
        </form>`,
      });
      return;
    }
    if (key === 'case-resolve' || key === 'case-reopen') {
      const action = key.replace('case-', '');
      await api(`/api/cases/${encodeURIComponent(record.id)}/${action}`, { method: 'POST', body: {} });
      state.pendingToast = { message: action === 'resolve' ? 'Case closed.' : 'Case reopened.' };
      await route();
      return;
    }
    if (key === 'segment-preview') {
      const res = await api(`/api/marketing/segments/${encodeURIComponent(record.id)}/preview`, { method: 'POST', body: {} });
      const rows = (res.preview || res.records || res.contacts || []).slice(0, 20).map((item) =>
        `<tr><td>${esc(item.title || item.Name || item.Email || item.id || item)}</td><td>${esc(item.Email || item.email || '')}</td></tr>`).join('');
      openModal({
        type: 'action', size: 'md', title: 'Segment audience preview', subtitle: record.title,
        body: `<div class="notice notice-info" style="margin-top:0">${icon('users')}<span>${esc(res.count != null ? `${res.count} matching recipients` : 'Audience preview')}</span></div>
          <div class="table-wrap"><table class="data-table compact"><thead><tr><th>Recipient</th><th>Email</th></tr></thead><tbody>${rows || '<tr><td colspan="2" class="muted">No matching recipients.</td></tr>'}</tbody></table></div>
          <div class="modal-footer"><button type="button" class="btn btn-secondary" data-action="close-modal">Close</button></div>`,
      });
      return;
    }
    if (key === 'send-run') {
      const res = await api(`/api/marketing/send-jobs/${encodeURIComponent(record.id)}/run`, { method: 'POST', body: {} });
      state.pendingToast = { message: `Send job finished${res.status ? `: ${res.status}` : ''}.` };
      await route();
      return;
    }
    if (key === 'campaign-report') {
      const res = await api(`/api/marketing/campaigns/${encodeURIComponent(record.id)}/report`);
      const metrics = Object.entries(res.metrics || res.counts || res.summary || res.report || {}).filter(([, value]) => typeof value !== 'object');
      openModal({
        type: 'action', size: 'md', title: 'Campaign report', subtitle: record.title,
        body: `<div class="stat-grid" style="margin:0 0 14px">${metrics.map(([name, value]) => `<div class="stat-card"><div class="stat-top"><span class="stat-label">${esc(name.replace(/_/g, ' '))}</span></div><div class="stat-value">${esc(String(value))}</div></div>`).join('') || '<p class="muted">No report data yet.</p>'}</div>
          <div class="modal-footer"><button type="button" class="btn btn-secondary" data-action="close-modal">Close</button></div>`,
      });
      return;
    }
  } catch (err) {
    showToast(err.message || 'Action failed.', 'error');
  }
}

async function handleActionSubmit(form, submitter) {
  const key = form.dataset.key;
  const recordId = form.dataset.recordId;
  const errorEl = document.getElementById('action-form-error');
  if (errorEl) { errorEl.hidden = true; errorEl.textContent = ''; }
  try {
    if (key === 'convert-lead') {
      const payload = {
        account_name: form.elements.namedItem('account_name').value,
        create_opportunity: form.elements.namedItem('create_opportunity').checked,
      };
      const opp = form.elements.namedItem('opportunity_name').value.trim();
      const amount = form.elements.namedItem('amount').value;
      const close = form.elements.namedItem('close_date').value;
      if (opp) payload.opportunity_name = opp;
      if (amount) payload.amount = Number(amount);
      if (close) payload.close_date = close;
      await api(`/api/leads/${encodeURIComponent(recordId)}/convert`, { method: 'POST', body: payload });
      closeModal();
      state.pendingToast = { message: 'Lead converted. Account, contact, and opportunity are ready.' };
      await route();
    } else if (key === 'ship-item') {
      const quantity = Number(form.elements.namedItem('quantity').value || 0);
      const serials = form.elements.namedItem('serials').value.split(',').map((s) => s.trim()).filter(Boolean);
      const payload = { quantity };
      if (serials.length) payload.serials = serials;
      await api(`/api/order-items/${encodeURIComponent(recordId)}/ship`, { method: 'POST', body: payload });
      closeModal();
      state.pendingToast = { message: 'Shipment recorded.' };
      await route();
    } else if (key === 'case-comment') {
      await api(`/api/cases/${encodeURIComponent(recordId)}/comments`, {
        method: 'POST', body: { body: form.elements.namedItem('body').value },
      });
      closeModal();
      state.pendingToast = { message: 'Comment added.' };
      await route();
    } else if (key === 'case-assign') {
      const payload = { queue: form.elements.namedItem('queue').value };
      const assigned = form.elements.namedItem('assigned_to').value;
      if (assigned) payload.assigned_to = assigned;
      await api(`/api/cases/${encodeURIComponent(recordId)}/assign`, { method: 'POST', body: payload });
      closeModal();
      state.pendingToast = { message: 'Case routed.' };
      await route();
    }
  } catch (err) {
    if (errorEl) { errorEl.textContent = err.message || 'Action failed.'; errorEl.hidden = false; }
  }
}

/* ---------- Setup pages: Apps, Data, Templates, Audit, Jobs ---------- */

function setupAppsView() {
  const data = state.setup.appsData;
  if (!data) return setupPage({ active: 'apps', title: 'Apps', desc: 'Build and publish app navigation for each business.', content: loadingView() });
  const rows = data.apps.map((app) => `
    <tr>
      <td><div class="object-cell"><div class="page-icon" style="background:${attr(app.color || '#0e7490')}">${icon('layers')}</div>
        <div><span class="object-cell-name">${esc(app.label)} ${app.is_system ? '<span class="badge badge-gray">System</span>' : ''}</span>
        <span class="object-cell-desc">${esc(app.description || app.api_name)}</span></div></div></td>
      <td><code>${esc(app.api_name)}</code></td>
      <td>${(app.tabs || []).map((tab) => `<span class="pill pill-gray">${esc(tab.label)}</span>`).join(' ') || '<span class="muted">None</span>'}</td>
      <td><span class="badge ${app.status === 'published' ? 'badge-teal' : (app.status === 'archived' ? 'badge-gray' : 'badge-amber')}">${esc(app.status)}</span></td>
      <td class="row-actions">
        <button type="button" class="btn btn-secondary btn-sm" data-action="edit-app" data-id="${attr(app.id)}">Edit</button>
        ${app.status !== 'published' && app.status !== 'archived' ? `<button type="button" class="btn btn-secondary btn-sm" data-action="app-publish" data-id="${attr(app.id)}">Publish</button>` : ''}
        ${app.status !== 'archived' ? `<button type="button" class="btn btn-secondary btn-sm" data-action="app-archive" data-id="${attr(app.id)}">Archive</button>` : ''}
        <button type="button" class="btn btn-secondary btn-sm" data-action="app-clone" data-id="${attr(app.id)}">Clone</button>
      </td>
    </tr>`).join('');
  return setupPage({
    active: 'apps', title: 'Apps', desc: 'Apps control tabs, navigation order, landing page, and visibility. Publish to make changes visible.',
    actions: `<button type="button" class="btn btn-primary" data-action="new-app">${icon('plus')} New app</button>`,
    content: `<section class="card"><div class="table-wrap"><table class="data-table">
      <thead><tr><th>App</th><th>API name</th><th>Tabs</th><th>Status</th><th></th></tr></thead>
      <tbody>${rows || '<tr><td colspan="5" class="muted">No apps yet.</td></tr>'}</tbody></table></div></section>`,
  });
}

function openAppModal(app) {
  const editing = !!app;
  const objects = state.objects || [];
  const currentTabs = new Set(editing ? (app.tabs || []).map((tab) => tab.object_api) : []);
  const tabsOptions = objects.map((obj) =>
    `<option value="${attr(obj.api_name)}" ${currentTabs.has(obj.api_name) ? 'selected' : ''}>${esc(obj.label)} (${esc(obj.api_name)})</option>`).join('');
  openModal({
    type: 'app', size: 'md', title: editing ? 'Edit app' : 'New app',
    subtitle: 'Choose a name, color, landing object, and tabs.',
    body: `<form id="app-form" data-form="app" data-app-id="${attr(editing ? app.id : '')}" autocomplete="off">
      <div id="app-form-error" class="form-error" hidden></div>
      <div class="form-grid">
        <div class="form-field"><label class="form-label" for="app_label">Name</label>
          <input class="input" id="app_label" name="label" required value="${attr(editing ? app.label : '')}"></div>
        <div class="form-field"><label class="form-label" for="app_api">API name</label>
          <input class="input" id="app_api" name="api_name" ${editing ? 'readonly' : 'placeholder="Leave blank to generate"'} value="${attr(editing ? app.api_name : '')}"></div>
        <div class="form-field"><label class="form-label" for="app_icon">Icon</label>
          <select class="input" id="app_icon" name="icon">${['layers', 'cube', 'trend', 'case', 'account', 'database', 'key'].map((name) => `<option value="${name}" ${editing && app.icon === name ? 'selected' : ''}>${name}</option>`).join('')}</select></div>
        <div class="form-field"><label class="form-label" for="app_color">Color</label>
          <input class="input" id="app_color" name="color" type="color" value="${attr(editing ? app.color || '#0e7490' : '#0e7490')}"></div>
        <div class="form-field span-2"><label class="form-label" for="app_desc">Description</label>
          <input class="input" id="app_desc" name="description" value="${attr(editing ? app.description || '' : '')}"></div>
        <div class="form-field span-2"><label class="form-label" for="app_tabs">Tabs</label>
          <select class="input" id="app_tabs" name="tabs" multiple size="7">${tabsOptions}</select>
          <p class="help-text">Hold Ctrl or Cmd to select more than one object.</p></div>
      </div>
      <div class="modal-footer"><button type="button" class="btn btn-secondary" data-action="close-modal">Cancel</button>
      <button type="submit" class="btn btn-primary">${editing ? 'Save draft' : 'Create app'}</button></div>
    </form>`,
  });
}

async function handleAppSubmit(form) {
  const appId = form.dataset.appId;
  const errorEl = document.getElementById('app-form-error');
  const tabs = Array.from(form.elements.namedItem('tabs').selectedOptions).map((option) => option.value);
  const payload = {
    label: form.elements.namedItem('label').value,
    description: form.elements.namedItem('description').value,
    icon: form.elements.namedItem('icon').value,
    color: form.elements.namedItem('color').value,
    tabs,
  };
  const apiName = form.elements.namedItem('api_name').value.trim();
  if (apiName) payload.api_name = apiName;
  try {
    if (appId) await api(`/api/setup/apps/${encodeURIComponent(appId)}`, { method: 'PUT', body: payload });
    else await api('/api/setup/apps', { method: 'POST', body: payload });
    closeModal();
    state.setup.appsData = await api('/api/setup/apps');
    const me = await api('/api/me');
    state.apps = me.apps || [];
    state.pendingToast = { message: appId ? 'App saved as draft. Publish it to show the changes.' : 'App created as draft. Publish it to show it in the launcher.' };
    renderApp({ route: state.route });
  } catch (err) {
    if (errorEl) { errorEl.textContent = err.message || 'Could not save the app.'; errorEl.hidden = false; }
  }
}

function setupDataView() {
  return setupPage({
    active: 'data', title: 'Data Import & Export',
    desc: 'Import and export every object from one place. Protected fields stay safe.',
    content: `<div class="setup-card-grid">
      <section class="card setup-card"><div class="setup-card-icon">${icon('database')}</div><h3>Import records</h3>
        <p>Use CSV with headers or JSON rows. Dry run first to see row-level errors. Upsert uses a unique external key field.</p>
        <button type="button" class="btn btn-primary" data-action="import-records">${icon('plus')} Open import</button></section>
      <section class="card setup-card"><div class="setup-card-icon">${icon('layers')}</div><h3>Export CSV</h3>
        <p>Open any object list and choose Export. You only get records and fields you can read. CSV cells are safe for spreadsheets.</p>
        <a class="btn btn-secondary" href="#/home">Go to objects</a></section>
      <section class="card setup-card"><div class="setup-card-icon">${icon('settings')}</div><h3>Import history</h3>
        <p>Recent imports for this business.</p>
        <button type="button" class="btn btn-secondary" data-action="refresh-data">Refresh history</button>
        <div id="import-history">${importHistoryHtml()}</div></section>
    </div>`,
  });
}

function importHistoryHtml() {
  const data = state.setup.dataData;
  if (!data) return '<p class="muted">Open refresh to load recent imports.</p>';
  const rows = (data.jobs || []).slice(0, 15).map((job) => `<tr><td>${esc(job.object_api || '')}</td><td>${esc(job.mode || '')}</td><td>${esc(String(job.created_count || 0))} / ${esc(String(job.updated_count || 0))} / ${esc(String(job.error_count || 0))}</td><td>${esc(formatDateTime(job.created_at))}</td></tr>`).join('');
  return `<div class="table-wrap" style="margin-top:12px"><table class="data-table compact"><thead><tr><th>Object</th><th>Mode</th><th>Created / Updated / Errors</th><th>When</th></tr></thead><tbody>${rows || '<tr><td colspan="4" class="muted">No imports yet.</td></tr>'}</tbody></table></div>`;
}

function setupTemplatesView() {
  const data = state.setup.packagesData;
  return setupPage({
    active: 'templates', title: 'Templates & Metadata',
    desc: 'Move apps, objects, fields, layouts, rules, and grants between businesses. Records, users, and secrets stay out.',
    content: `<div class="setup-card-grid">
      <section class="card setup-card"><div class="setup-card-icon">${icon('layers')}</div><h3>Export metadata package</h3>
        <p>Save a versioned template of this business configuration. User records, passwords, and webhook secrets are never included.</p>
        <form id="package-export-form" data-form="package-export" class="inline-form">
          <input class="input" name="name" placeholder="Template name" value="${attr((state.org && state.org.name) || 'Template')}">
          <input class="input" name="version" placeholder="Version" value="1.0">
          <button type="submit" class="btn btn-primary">Export package</button>
        </form>
        <div id="package-export-result"></div></section>
      <section class="card setup-card"><div class="setup-card-icon">${icon('cube')}</div><h3>Apply a template</h3>
        <p>Paste a package JSON. Dry run shows dependencies and conflicts before anything changes. Existing tenant changes are preserved.</p>
        <form id="package-apply-form" data-form="package-apply" class="inline-form stacked">
          <textarea class="input mono" name="package" rows="5" placeholder='Paste package JSON here' required></textarea>
          <div class="page-actions"><button type="submit" class="btn btn-secondary" name="dry" value="1">Dry run</button>
          <button type="submit" class="btn btn-primary" name="dry" value="0">Apply package</button></div>
        </form>
        <div id="package-apply-result"></div></section>
    </div>
    <section class="card"><div class="card-head"><div><h2 class="card-title">Package history</h2></div></div>
      <div id="package-history">${packageHistoryHtml(data)}</div></section>`,
  });
}

function packageHistoryHtml(data) {
  const packages = (data && data.packages) || [];
  if (!packages.length) return '<p class="muted" style="padding:16px">No packages recorded yet.</p>';
  return `<div class="table-wrap"><table class="data-table compact"><thead><tr><th>Name</th><th>Version</th><th>Direction</th><th>By</th><th>When</th><th></th></tr></thead><tbody>${packages.map((pkg) =>
    `<tr><td>${esc(pkg.name || '')}</td><td>${esc(pkg.version || '')}</td><td>${esc(pkg.direction || '')}</td><td>${esc(pkg.created_by_name || '')}</td><td>${esc(formatDateTime(pkg.created_at))}</td>
      <td>${pkg.payload ? `<button type="button" class="btn btn-secondary btn-sm" data-action="load-package" data-package-id="${attr(pkg.id)}">Use</button>` : ''}</td></tr>`).join('')}</tbody></table></div>`;
}

function setupAuditView() {
  const data = state.setup.auditData;
  const events = (data && data.events) || [];
  const rows = events.map((event) => `<tr><td>${esc(event.created_at ? formatDateTime(event.created_at) : '')}</td><td>${esc(event.actor_name || event.actor_id || '')}</td><td><code>${esc(event.action || '')}</code></td><td>${esc(event.summary || '')}</td></tr>`).join('');
  return setupPage({
    active: 'audit', title: 'Audit Log', desc: 'Security and data changes for this business. Secrets are not shown.',
    content: `<section class="card"><div class="table-wrap"><table class="data-table"><thead><tr><th>When</th><th>Actor</th><th>Action</th><th>Summary</th></tr></thead>
      <tbody>${rows || '<tr><td colspan="4" class="muted">No events yet.</td></tr>'}</tbody></table></div></section>`,
  });
}

function setupJobsView() {
  const data = state.setup.jobsData;
  const jobs = (data && data.jobs) || [];
  const rows = jobs.map((job) => `<tr><td>${esc(job.kind || '')}</td><td><span class="pill ${job.status === 'done' || job.status === 'succeeded' ? 'pill-green' : (job.status === 'failed' ? 'pill-red' : 'pill-amber')}">${esc(job.status || '')}</span></td><td>${esc(String(job.attempts || 0))}</td><td>${esc(job.last_error || '')}</td><td>${esc(job.created_at ? formatDateTime(job.created_at) : '')}</td></tr>`).join('');
  const mkt = state.setup.mktData;
  const mktHtml = mkt ? `<section class="card" style="margin-top:16px"><div class="card-head"><div><h2 class="card-title">Email provider & webhook</h2>
      <p class="card-sub">Local tests use the fake provider. A real provider is configured per tenant.</p></div></div>
      <div class="info-list" style="padding:16px">
        <div class="info-row"><span class="info-label">Provider</span><span class="info-value">${esc(mkt.provider || 'fake')}</span></div>
        <div class="info-row"><span class="info-label">Webhook path</span><span class="info-value"><code>${esc(mkt.webhook_path || '')}</code></span></div>
        <div class="info-row"><span class="info-label">Signing secret</span><span class="info-value"><code>${esc(mkt.webhook_secret || '')}</code></span></div>
      </div>
      <p class="help-text" style="padding:0 16px 16px">Keep this secret private. It is not part of metadata templates.</p></section>` : '';
  return setupPage({
    active: 'jobs', title: 'Background Jobs', desc: 'Durable queue for sends and retries. The worker also runs in its own process.',
    actions: `<button type="button" class="btn btn-primary" data-action="run-worker">${icon('check')} Run worker now</button>`,
    content: `<section class="card"><div class="table-wrap"><table class="data-table"><thead><tr><th>Kind</th><th>Status</th><th>Attempts</th><th>Last error</th><th>Created</th></tr></thead>
      <tbody>${rows || '<tr><td colspan="5" class="muted">No jobs yet.</td></tr>'}</tbody></table></div></section>${mktHtml}`,
  });
}

async function handleAppAction(action, appId) {
  try {
    const res = await api(`/api/setup/apps/${encodeURIComponent(appId)}/${action}`, { method: 'POST', body: {} });
    state.setup.appsData = await api('/api/setup/apps');
    const me = await api('/api/me');
    state.apps = me.apps || [];
    if (state.activeApp && !state.apps.some((app) => app.api_name === state.activeApp)) setActiveApp(null);
    const messages = { publish: 'App published.', archive: 'App archived.', clone: 'App cloned as a new draft.' };
    state.pendingToast = { message: (res && res.message) || messages[action] || 'App updated.' };
    renderApp({ route: state.route });
  } catch (err) {
    showToast(err.message || 'Could not update the app.', 'error');
  }
}

async function handlePackageExport(form) {
  const button = form.querySelector('button[type="submit"]');
  const original = button.textContent;
  button.disabled = true;
  button.textContent = 'Exporting...';
  try {
    const res = await api('/api/setup/packages/export', {
      method: 'POST',
      body: { name: form.elements.namedItem('name').value, version: form.elements.namedItem('version').value },
    });
    const text = JSON.stringify(res.package, null, 2);
    downloadText(`${(res.package.name || 'template').replace(/[^A-Za-z0-9_-]+/g, '_')}-${res.package.version || '1.0'}.json`, text, 'application/json');
    const host = document.getElementById('package-export-result');
    if (host) host.innerHTML = `<p class="help-text">Package exported and downloaded. Objects: ${(res.package.objects || []).length}. Records, users, and secrets are excluded.</p>`;
    state.setup.packagesData = await api('/api/setup/packages');
    const history = document.getElementById('package-history');
    if (history) history.innerHTML = packageHistoryHtml(state.setup.packagesData);
    showToast('Metadata package exported.');
  } catch (err) {
    showToast(err.message || 'Could not export the package.', 'error');
  } finally {
    button.disabled = false;
    button.textContent = original;
  }
}

async function handlePackageApply(form, submitter) {
  const host = document.getElementById('package-apply-result');
  const raw = form.elements.namedItem('package').value;
  const dryRun = !(submitter && submitter.value === '0');
  let pkg;
  try { pkg = JSON.parse(raw); } catch (err) {
    if (host) host.innerHTML = '<div class="notice notice-warn" style="margin-top:12px">The package text is not valid JSON.</div>';
    return;
  }
  if (host) host.innerHTML = '<p class="muted" style="margin-top:12px">Checking package...</p>';
  try {
    const res = await api(dryRun ? '/api/setup/packages/validate' : '/api/setup/packages/apply', {
      method: 'POST', body: dryRun ? { package: pkg } : { package: pkg, dry_run: false },
    });
    const conflicts = (res.conflicts || []).map((item) => `<li>${esc(item.name || item.detail || 'Conflict')}: ${esc(item.detail || item.type || '')}</li>`).join('');
    const deps = (res.dependencies || []).map((item) => `<li>${esc(item.object || '')}.${esc(item.field || '')}: needs ${esc(item.requires || '')} (${esc(item.status || '')})</li>`).join('');
    const summary = res.summary || {};
    const summaryText = Object.entries(summary).filter(([, value]) => typeof value !== 'object').map(([key, value]) => `${key}: ${value}`).join(', ');
    if (host) host.innerHTML = `<div class="notice ${deps ? 'notice-warn' : 'notice-info'}" style="margin-top:12px">${icon('layers')}<span>${esc(res.dry_run ? 'Dry run' : 'Package applied')}${summaryText ? ` · ${esc(summaryText)}` : ''}${res.ready === false ? ' · Missing dependencies; fix them before apply.' : ''}</span></div>
      ${conflicts ? `<p class="help-text">Conflicts (existing values kept):</p><ul class="plain-list">${conflicts}</ul>` : ''}
      ${deps ? `<p class="help-text">Dependencies:</p><ul class="plain-list">${deps}</ul>` : ''}`;
    if (!dryRun && res.ready !== false) {
      state.pendingToast = { message: 'Metadata package applied.' };
      state.setup.packagesData = await api('/api/setup/packages');
      const history = document.getElementById('package-history');
      if (history) history.innerHTML = packageHistoryHtml(state.setup.packagesData);
      await loadNavObjects();
    }
  } catch (err) {
    if (host) host.innerHTML = `<div class="notice notice-warn" style="margin-top:12px">${esc(err.message || 'Could not apply the package.')}</div>`;
  }
}

async function runWorker() {
  try {
    const res = await api('/api/setup/jobs/run', { method: 'POST', body: { limit: 20 } });
    state.setup.jobsData = await api('/api/setup/jobs');
    state.pendingToast = { message: `Worker ran. ${(res.results || []).length} jobs processed.` };
    renderApp({ route: state.route });
  } catch (err) {
    showToast(err.message || 'Could not run the worker.', 'error');
  }
}
