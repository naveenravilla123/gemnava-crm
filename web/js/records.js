/* Gemnava CRM — object list views and layout-driven record detail views. */

function listColumns(obj) {
  const fields = obj.fields || [];
  let titleApis = [];
  if (obj.api_name === 'Contact') titleApis = ['FirstName', 'LastName'];
  else if (fields.some((f) => f.api_name === 'Name')) titleApis = ['Name'];
  else if (fields.some((f) => f.api_name === 'Subject')) titleApis = ['Subject'];
  return fields.filter((f) => !titleApis.includes(f.api_name) && f.type !== 'textarea').slice(0, 3);
}

function listRowHtml(record, obj, columns) {
  const cells = columns.map((field) => {
    const value = record.values[field.api_name];
    const display = record.display ? record.display[field.api_name] : '';
    if (field.type === 'picklist' && value) {
      return `<td><span class="pill ${badgeClass(value)}">${esc(value)}</span></td>`;
    }
    return `<td>${formatValue(field, value, display)}</td>`;
  }).join('');
  return `<tr class="clickable-row" data-href="#/r/${encodeURIComponent(record.id)}">
    <td><a class="record-link" href="#/r/${encodeURIComponent(record.id)}">${esc(record.title)}</a></td>
    ${cells}
    <td><span class="owner-cell">${avatar(record.owner.name, 'avatar-sm')}<span>${esc(record.owner.name)}</span></span></td>
    <td class="td-chevron">${icon('chevron-right', 'row-chevron')}</td>
  </tr>`;
}

function listView(route, data) {
  const obj = data.object;
  const columns = listColumns(obj);
  const canCreate = obj.permissions && obj.permissions.can_create;
  const searchValue = (state.list && state.list.search) || '';
  const views = data.views || [];
  const activeView = state.list && state.list.viewId;
  const viewOptions = `<option value="">All records</option>` + views.map((view) =>
    `<option value="${attr(view.id)}" ${activeView === view.id ? 'selected' : ''}>${esc(view.name)}${view.is_shared ? ' · shared' : ''}</option>`).join('');
  return `
    <div class="page-head">
      <div class="page-head-left">
        <div class="page-icon">${icon(objectIcon(obj))}</div>
        <div>
          <h1 class="page-title">${esc(obj.plural_label)}</h1>
          <p class="page-sub">${esc(obj.description || `Records for ${obj.plural_label}.`)}</p>
        </div>
      </div>
      <div class="page-actions">
        <button type="button" class="btn btn-secondary" data-action="export-csv" title="Export readable records to CSV">${icon('database')} Export</button>
        <button type="button" class="btn btn-secondary" data-action="import-records" data-object="${attr(obj.api_name)}" title="Import CSV or JSON rows">${icon('plus')} Import</button>
        ${canCreate ? `<button type="button" class="btn btn-primary" data-action="new-record">${icon('plus')} New ${esc(obj.label.toLowerCase())}</button>` : ''}
      </div>
    </div>
    <section class="card">
      <div class="toolbar">
        <div class="search-box">
          ${icon('search')}
          <input id="list-search" type="search" placeholder="Search ${attr(obj.plural_label.toLowerCase())}..." aria-label="Search ${attr(obj.plural_label)}" value="${attr(searchValue)}">
        </div>
        <div class="toolbar-right">
          <select id="view-select" class="input input-sm" data-view-select aria-label="Saved view">${viewOptions}</select>
          <button type="button" class="btn btn-secondary btn-sm" data-action="save-view">${icon('plus')} Save view</button>
          <span class="toolbar-count" id="list-count"></span>
        </div>
      </div>
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>${esc(obj.label)}</th>
              ${columns.map((field) => `<th>${esc(field.label)}</th>`).join('')}
              <th>Owner</th>
              <th class="th-chevron" aria-label="Open"></th>
            </tr>
          </thead>
          <tbody id="list-body"></tbody>
        </table>
      </div>
    </section>`;
}

function renderListRows() {
  const holder = document.getElementById('list-body');
  if (!holder || !state.list) return;
  const data = state.list.data;
  const obj = data.object;
  const all = data.records || [];
  const columns = listColumns(obj);
  const query = String(state.list.search || '').trim().toLowerCase();

  const filtered = query ? all.filter((record) => {
    const parts = [record.title, record.owner && record.owner.name];
    Object.values(record.display || {}).forEach((value) => { if (value) parts.push(value); });
    Object.values(record.values || {}).forEach((value) => {
      if (value !== null && value !== undefined && value !== '') parts.push(String(value));
    });
    return parts.join(' ').toLowerCase().includes(query);
  }) : all;

  const countEl = document.getElementById('list-count');
  const pluralLower = obj.plural_label.toLowerCase();
  if (countEl) {
    countEl.textContent = query
      ? `${filtered.length} of ${all.length} ${pluralLower}`
      : `${all.length} ${all.length === 1 ? obj.label.toLowerCase() : pluralLower}`;
  }

  if (!filtered.length) {
    const canCreate = obj.permissions && obj.permissions.can_create;
    const emptyTitle = query ? 'No matching records' : `No ${pluralLower} yet`;
    const emptyText = query
      ? `No records match "${String(state.list.search).trim()}". Try a different word.`
      : (canCreate ? `Create the first ${obj.label.toLowerCase()} to get started.` : 'No records are available for you to view.');
    holder.innerHTML = `<tr><td colspan="${columns.length + 3}">
      <div class="empty-state">
        <div class="empty-state-icon">${icon(query ? 'search' : objectIcon(obj))}</div>
        <h3>${esc(emptyTitle)}</h3>
        <p>${esc(emptyText)}</p>
        ${(!query && canCreate) ? `<button type="button" class="btn btn-primary" data-action="new-record">${icon('plus')} New ${esc(obj.label.toLowerCase())}</button>` : ''}
      </div>
    </td></tr>`;
    return;
  }

  holder.innerHTML = filtered.map((record) => listRowHtml(record, obj, columns)).join('');
}

async function loadSavedView(viewId) {
  const list = state.list;
  if (!list) return;
  try {
    const data = await api(`/api/objects/${encodeURIComponent(list.data.object.api_name)}${viewId ? `?view_id=${encodeURIComponent(viewId)}` : ''}`);
    state.list = { api: list.api, data, search: (state.list && state.list.search) || '', viewId: viewId || null };
    renderApp({ route: state.route, data });
  } catch (err) {
    showToast(err.message || 'Could not open the saved view.', 'error');
  }
}

function openSaveViewModal() {
  const data = state.list && state.list.data;
  if (!data) return;
  const obj = data.object;
  const fields = (obj.fields || []).filter((field) => field.type !== 'textarea');
  openModal({
    type: 'view', size: 'md', title: 'Save list view', subtitle: obj.plural_label,
    body: `<form id="view-form" data-form="view" autocomplete="off">
      <div id="view-form-error" class="form-error" hidden></div>
      <div class="form-grid">
        <div class="form-field span-2"><label class="form-label" for="view_name">View name</label>
          <input class="input" id="view_name" name="name" required placeholder="e.g. My open quotes"></div>
        <div class="form-field"><label class="form-label" for="view_sort">Sort by</label>
          <select class="input" id="view_sort" name="sort_by">${fields.map((field) => `<option value="${attr(field.api_name)}">${esc(field.label)}</option>`).join('')}</select></div>
        <div class="form-field"><label class="form-label" for="view_dir">Direction</label>
          <select class="input" id="view_dir" name="sort_dir"><option value="asc">Ascending</option><option value="desc">Descending</option></select></div>
        <div class="form-field span-2"><span class="form-label">Columns</span>
          <div class="checkbox-grid">${fields.slice(0, 12).map((field) => `<label class="checkbox-field"><input type="checkbox" name="columns" value="${attr(field.api_name)}" ${['Name', 'Subject', 'Status', 'Industry'].includes(field.api_name) ? 'checked' : ''}><span>${esc(field.label)}</span></label>`).join('')}</div></div>
        <div class="form-field span-2"><label class="checkbox-field"><input type="checkbox" name="shared"><span>Share with everyone in this business</span></label></div>
      </div>
      <div class="modal-footer"><button type="button" class="btn btn-secondary" data-action="close-modal">Cancel</button>
      <button type="submit" class="btn btn-primary">Save view</button></div>
    </form>`,
  });
}

async function handleViewSubmit(form) {
  const data = state.list && state.list.data;
  if (!data) return;
  const errorEl = document.getElementById('view-form-error');
  const body = {
    name: form.elements.namedItem('name').value,
    columns: Array.from(form.querySelectorAll('[name="columns"]:checked')).map((cb) => cb.value),
    sort_by: form.elements.namedItem('sort_by').value,
    sort_dir: form.elements.namedItem('sort_dir').value,
    shared: form.elements.namedItem('shared').checked,
    filters: [],
  };
  try {
    await api(`/api/objects/${encodeURIComponent(data.object.api_name)}/views`, { method: 'POST', body });
    closeModal();
    state.pendingToast = { message: 'View saved.' };
    await route();
  } catch (err) {
    if (errorEl) { errorEl.textContent = err.message || 'Could not save the view.'; errorEl.hidden = false; }
  }
}

function layoutSectionsHtml(obj, layout, record) {
  const fieldMap = Object.fromEntries((obj.fields || []).map((field) => [field.api_name, field]));
  const fieldHtml = (field) => {
    const value = record.values[field.api_name];
    const display = record.display ? record.display[field.api_name] : '';
    const empty = isValueEmpty(field, value);
    return `<div class="field-item ${field.type === 'textarea' ? 'field-wide' : ''}">
      <span class="field-label">${esc(field.label)}</span>
      <div class="field-value ${empty ? 'is-empty' : ''}">${empty ? '—' : formatValue(field, value, display)}</div>
    </div>`;
  };
  const sections = (layout && layout.sections) || [];
  const rendered = [];
  const seen = new Set();
  sections.forEach((section) => {
    const items = (section.fields || []).map((api) => fieldMap[api]).filter(Boolean);
    items.forEach((field) => seen.add(field.api_name));
    if (!items.length) return;
    rendered.push(`<div class="layout-section">
      <h3 class="layout-section-title">${esc(section.label || 'Information')}</h3>
      <div class="field-grid cols-${Number(section.columns) === 1 ? 1 : 2}">${items.map(fieldHtml).join('')}</div>
    </div>`);
  });
  const leftovers = (obj.fields || []).filter((field) => !seen.has(field.api_name));
  if (leftovers.length) {
    rendered.push(`<div class="layout-section">
      <h3 class="layout-section-title">More fields</h3>
      <div class="field-grid cols-2">${leftovers.map(fieldHtml).join('')}</div>
    </div>`);
  }
  return rendered.join('') || '<div class="empty-inline">No fields are visible to your profile.</div>';
}

function relatedListsHtml(related) {
  const lists = (related && related.related_lists) || [];
  if (!lists.length) return '';
  const cards = lists.map((list) => {
    const rows = (list.records || []).slice(0, 5).map((rec) => `<tr>
      <td><a class="record-link" href="#/r/${encodeURIComponent(rec.id)}">${esc(rec.title || rec.id)}</a></td>
      <td class="muted">${esc(rec.owner ? rec.owner.name : '')}</td>
      <td class="muted">${esc(rec.updated_at ? formatDateTime(rec.updated_at) : '')}</td>
    </tr>`).join('');
    return `<div class="related-card">
      <div class="related-head"><h3>${esc(list.label)}</h3><span class="muted">${(list.records || []).length} record${(list.records || []).length === 1 ? '' : 's'}</span></div>
      ${rows ? `<div class="table-wrap"><table class="data-table compact"><thead><tr><th>Name</th><th>Owner</th><th>Updated</th></tr></thead><tbody>${rows}</tbody></table></div>`
        : '<p class="muted related-empty">No related records you can read.</p>'}
    </div>`;
  }).join('');
  return `<section class="card detail-related"><div class="card-head"><div><h2 class="card-title">Related lists</h2>
    <p class="card-sub">Links follow lookups. Records you cannot read are hidden.</p></div></div>${cards}</section>`;
}

function historyHtml(history) {
  const rows = (history || []).map((entry) => {
    const field = entry.field_label || entry.field || entry.field_api || 'Field';
    const oldValue = entry.old_value === null || entry.old_value === undefined || entry.old_value === '' ? '—' : entry.old_value;
    const newValue = entry.new_value === null || entry.new_value === undefined || entry.new_value === '' ? '—' : entry.new_value;
    const when = entry.changed_at || entry.created_at;
    return `<tr><td>${esc(when ? formatDateTime(when) : '')}</td><td>${esc(field)}</td><td>${esc(String(oldValue))}</td><td>${esc(String(newValue))}</td><td>${esc(entry.changed_by_name || entry.actor_name || '')}</td></tr>`;
  }).join('');
  if (!rows) return '<p class="muted">No field changes recorded yet.</p>';
  return `<div class="table-wrap"><table class="data-table compact"><thead><tr><th>When</th><th>Field</th><th>Old value</th><th>New value</th><th>By</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}

function detailView(route, data) {
  const obj = data.object;
  const record = data.record;
  const access = record.access || {};
  const layout = data.layout || null;
  const actions = data.actions || [];
  const related = state.detail && state.detail.related;
  const system = record.system || {};

  const actionButtons = actions.map((action) =>
    `<button type="button" class="btn btn-secondary" data-action="record-action" data-key="${attr(action.key)}">${esc(action.label)}</button>`).join('');

  const shares = data.shares || [];
  const candidates = data.share_candidates || [];
  const sharesHtml = shares.length ? `<div class="share-list">${shares.map((share) => `
    <div class="share-item">
      ${avatar(share.name, 'avatar-sm')}
      <div class="share-info">
        <span class="share-name">${esc(share.name)}</span>
        <span class="share-email">${esc(share.email)}</span>
      </div>
      <div class="share-actions">
        <span class="pill ${share.access === 'edit' ? 'pill-blue' : 'pill-gray'}">${share.access === 'edit' ? 'Can edit' : 'Read only'}</span>
        <button type="button" class="icon-btn" data-action="remove-share" data-user-id="${attr(share.user_id)}" title="Remove share" aria-label="Remove share for ${attr(share.name)}">${icon('trash')}</button>
      </div>
    </div>`).join('')}</div>` : '<p class="share-note">No manual shares yet. The owner and administrators keep access.</p>';

  const shareFormHtml = candidates.length ? `
    <form id="share-form" class="share-form" data-form="share" data-record-id="${attr(record.id)}">
      <div class="share-form-row">
        <select class="input" name="user_id" aria-label="User to share with" required>
          <option value="" disabled selected>Choose a user...</option>
          ${candidates.map((candidate) => `<option value="${attr(candidate.id)}">${esc(candidate.name)} · ${esc(candidate.profile_name)}</option>`).join('')}
        </select>
        <select class="input" name="access" aria-label="Access level" required>
          <option value="read">Read only</option>
          <option value="edit">Can edit</option>
        </select>
      </div>
      <button type="submit" class="btn btn-secondary">${icon('share')} Share record</button>
      <div id="share-error" class="inline-error" hidden></div>
    </form>` : '<p class="share-note" style="margin-top:10px">Everyone available already has access.</p>';

  return `
    <a class="back-link" href="#/o/${encodeURIComponent(obj.api_name)}">${icon('arrow-left')} Back to ${esc(obj.plural_label)}</a>
    <div class="detail-head">
      <div class="detail-title-row">
        <div class="page-icon">${icon(objectIcon(obj))}</div>
        <div>
          <h1 class="detail-title">${esc(record.title)}</h1>
          <div class="detail-meta">
            <span>${esc(obj.label)}</span>
            <code>${esc(record.id)}</code>
            ${layout ? `<span class="pill pill-gray">${esc(layout.name)} layout</span>` : ''}
            ${!access.can_edit ? `<span class="readonly-tag">${icon('lock')} Read only</span>` : ''}
          </div>
        </div>
      </div>
      <div class="page-actions">
        ${actionButtons}
        ${access.can_edit ? `<button type="button" class="btn btn-secondary" data-action="edit-record">${icon('edit')} Edit</button>` : ''}
        ${access.can_delete ? `<button type="button" class="btn btn-danger-outline" data-action="delete-record">${icon('trash')} Delete</button>` : ''}
      </div>
    </div>

    <div class="detail-grid">
      <section class="card detail-main">
        ${layoutSectionsHtml(obj, layout, record)}
      </section>

      <aside class="detail-side">
        <section class="card side-card">
          <h3 class="side-title">${icon('layers')} Record info</h3>
          <div class="info-list">
            <div class="info-row"><span class="info-label">Owner</span><span class="info-value owner-cell">${avatar(record.owner.name, 'avatar-sm')} ${esc(record.owner.name)}</span></div>
            <div class="info-row"><span class="info-label">Created</span><span class="info-value">${esc(formatDateTime(system.CreatedDate || record.created_at))}${system.CreatedByName ? ` by ${esc(system.CreatedByName)}` : ''}</span></div>
            <div class="info-row"><span class="info-label">Last modified</span><span class="info-value">${esc(formatDateTime(system.LastModifiedDate || record.updated_at))}${system.LastModifiedByName ? ` by ${esc(system.LastModifiedByName)}` : ''}</span></div>
            <div class="info-row"><span class="info-label">Record ID</span><span class="info-value"><span class="mono">${esc(system.Id || record.id)}</span></span></div>
            ${system.Version ? `<div class="info-row"><span class="info-label">Version</span><span class="info-value">${esc(String(system.Version))}</span></div>` : ''}
          </div>
        </section>

        ${access.can_share ? `
        <section class="card side-card">
          <h3 class="side-title">${icon('share')} Shared with</h3>
          ${sharesHtml}
          ${shareFormHtml}
          <p class="share-note" style="margin-top:10px">Manual shares add access on top of the org-wide default and role hierarchy. Shared users still need object and field permissions.</p>
        </section>` : ''}
      </aside>
    </div>

    ${relatedListsHtml(related)}

    <section class="card detail-history">
      <div class="card-head"><div><h2 class="card-title">Field history</h2>
        <p class="card-sub">Changes to fields you can read.</p></div></div>
      ${historyHtml(data.history)}
    </section>`;
}
