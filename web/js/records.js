/* Gemnava CRM — object list views and record detail views. */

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
        ${canCreate ? `<button type="button" class="btn btn-primary" data-action="new-record">${icon('plus')} New ${esc(obj.label.toLowerCase())}</button>` : ''}
      </div>
    </div>
    <section class="card">
      <div class="toolbar">
        <div class="search-box">
          ${icon('search')}
          <input id="list-search" type="search" placeholder="Search ${attr(obj.plural_label.toLowerCase())}..." aria-label="Search ${attr(obj.plural_label)}" value="${attr(searchValue)}">
        </div>
        <span class="toolbar-count" id="list-count"></span>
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

function detailView(route, data) {
  const obj = data.object;
  const record = data.record;
  const fields = obj.fields || [];
  const access = record.access || {};

  const fieldsHtml = fields.length ? fields.map((field) => {
    const value = record.values[field.api_name];
    const display = record.display ? record.display[field.api_name] : '';
    const empty = isValueEmpty(field, value);
    return `<div class="field-item ${field.type === 'textarea' ? 'field-wide' : ''}">
      <span class="field-label">${esc(field.label)}</span>
      <div class="field-value ${empty ? 'is-empty' : ''}">${empty ? '—' : formatValue(field, value, display)}</div>
    </div>`;
  }).join('') : '<div class="empty-inline">No fields are visible to your profile.</div>';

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
            ${!access.can_edit ? `<span class="readonly-tag">${icon('lock')} Read only</span>` : ''}
          </div>
        </div>
      </div>
      <div class="page-actions">
        ${access.can_edit ? `<button type="button" class="btn btn-secondary" data-action="edit-record">${icon('edit')} Edit</button>` : ''}
        ${access.can_delete ? `<button type="button" class="btn btn-danger-outline" data-action="delete-record">${icon('trash')} Delete</button>` : ''}
      </div>
    </div>

    <div class="detail-grid">
      <section class="card detail-main">
        <div class="field-grid">${fieldsHtml}</div>
      </section>

      <aside class="detail-side">
        <section class="card side-card">
          <h3 class="side-title">${icon('layers')} Record info</h3>
          <div class="info-list">
            <div class="info-row"><span class="info-label">Owner</span><span class="info-value owner-cell">${avatar(record.owner.name, 'avatar-sm')} ${esc(record.owner.name)}</span></div>
            <div class="info-row"><span class="info-label">Created</span><span class="info-value">${esc(formatDateTime(record.created_at))}</span></div>
            <div class="info-row"><span class="info-label">Last modified</span><span class="info-value">${esc(formatDateTime(record.updated_at))}</span></div>
            <div class="info-row"><span class="info-label">Record ID</span><span class="info-value"><span class="mono">${esc(record.id)}</span></span></div>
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
    </div>`;
}
