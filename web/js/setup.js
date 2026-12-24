/* Gemnava CRM — Setup pages: overview, Object Manager, Users, Security. */

const PERM_COLUMNS = [
  ['can_read', 'Read'], ['can_create', 'Create'], ['can_edit', 'Edit'],
  ['can_delete', 'Delete'], ['view_all', 'View All'], ['modify_all', 'Modify All'],
];

function setupTabs(active) {
  const tabs = [
    ['overview', 'Overview', '#/setup'],
    ['objects', 'Objects & Fields', '#/setup/objects'],
    ['relationships', 'Relationships', '#/setup/relationships'],
    ['apps', 'Apps', '#/setup/apps'],
    ['layouts', 'Page Layouts', '#/setup/layouts'],
    ['users', 'Users', '#/setup/users'],
    ['profiles', 'Profiles', '#/setup/profiles'],
    ['permission-sets', 'Permission Sets', '#/setup/permission-sets'],
    ['roles', 'Roles & Hierarchy', '#/setup/roles'],
    ['sharing', 'Sharing Rules', '#/setup/sharing'],
    ['login-history', 'Login History', '#/setup/login-history'],
    ['security', 'Security & Permissions', '#/setup/security'],
    ['effective-permissions', 'Effective Permissions', '#/setup/effective-permissions'],
    ['security-settings', 'Security Settings', '#/setup/security-settings'],
    ['data', 'Data', '#/setup/data'],
    ['templates', 'Templates', '#/setup/templates'],
    ['audit', 'Audit Logs', '#/setup/audit'],
    ['jobs', 'Jobs', '#/setup/jobs'],
  ];
  return `<nav class="setup-tabs" aria-label="Setup sections">${tabs.map(([key, label, href]) =>
    `<a class="setup-tab ${active === key ? 'active' : ''}" href="${href}">${esc(label)}</a>`).join('')}</nav>`;
}

function setupPage({ active, title, desc, actions = '', content }) {
  return `
    <div class="page-head">
      <div>
        <p class="eyebrow">Setup</p>
        <h1 class="page-title">${esc(title)}</h1>
        <p class="page-sub">${esc(desc)}</p>
      </div>
      ${actions ? `<div class="page-actions">${actions}</div>` : ''}
    </div>
    ${setupTabs(active)}
    ${content}`;
}

function setupView(route) {
  const sub = route.sub || 'overview';
  if (sub === 'objects') return setupObjectsView();
  if (sub === 'apps') return setupAppsView();
  if (sub === 'users') return setupUsersView();
  if (sub === 'security') return setupSecurityView();
  if (sub === 'data') return setupDataView();
  if (sub === 'templates') return setupTemplatesView();
  if (sub === 'audit') return setupAuditView();
  if (sub === 'jobs') return setupJobsView();
  if (sub === 'relationships') return setupRelationshipsView();
  if (sub === 'layouts') return setupLayoutsView();
  if (sub === 'profiles') return setupProfilesView();
  if (sub === 'permission-sets') return setupPermissionSetsView();
  if (sub === 'roles') return setupRolesView();
  if (sub === 'sharing') return setupSharingView();
  if (sub === 'login-history') return setupLoginHistoryView();
  if (sub === 'effective-permissions') return setupEffectivePermissionsView();
  if (sub === 'security-settings') return setupSecuritySettingsView();
  return setupOverviewView();
}

/* ---------- Setup overview ---------- */

function setupOverviewView() {
  const data = state.setup.overview;
  if (!data) {
    return setupPage({ active: 'overview', title: 'Setup', desc: 'Configure Gemnava CRM for your team.', content: loadingView() });
  }
  const c = data.counts;
  const content = `
    <div class="setup-card-grid">
      <a class="setup-card" href="#/setup/objects">
        <div class="setup-card-icon">${icon('database')}</div>
        <h3>Object Manager</h3>
        <p>Define standard and custom objects, then add fields to fit Gemnava's data model.</p>
        <div class="setup-stats">
          <div class="setup-stat"><strong>${esc(formatNumber(c.objects))}</strong><span>Objects</span></div>
          <div class="setup-stat"><strong>${esc(formatNumber(c.custom_objects))}</strong><span>Custom</span></div>
          <div class="setup-stat"><strong>${esc(formatNumber(c.fields))}</strong><span>Fields</span></div>
        </div>
        <span class="setup-card-link">Open Object Manager ${icon('chevron-right')}</span>
      </a>
      <a class="setup-card tone-purple" href="#/setup/users">
        <div class="setup-card-icon">${icon('users')}</div>
        <h3>Users</h3>
        <p>Add people, assign their role and profile, and grant extra access with permission sets.</p>
        <div class="setup-stats">
          <div class="setup-stat"><strong>${esc(formatNumber(c.users))}</strong><span>Users</span></div>
          <div class="setup-stat"><strong>${esc(formatNumber(c.profiles))}</strong><span>Profiles</span></div>
          <div class="setup-stat"><strong>${esc(formatNumber(c.permission_sets))}</strong><span>Permission sets</span></div>
        </div>
        <span class="setup-card-link">Open Users ${icon('chevron-right')}</span>
      </a>
      <a class="setup-card tone-amber" href="#/setup/security">
        <div class="setup-card-icon">${icon('shield')}</div>
        <h3>Security &amp; Permissions</h3>
        <p>Control object rights and field-level security for every profile and permission set.</p>
        <div class="setup-stats">
          <div class="setup-stat"><strong>${esc(formatNumber(c.records))}</strong><span>Records</span></div>
          <div class="setup-stat"><strong>${esc(formatNumber(c.objects))}</strong><span>Objects</span></div>
        </div>
        <span class="setup-card-link">Open Security ${icon('chevron-right')}</span>
      </a>
    </div>
    <section class="card access-steps-card">
      <h3>How Gemnava decides access</h3>
      <p>Access is layered. Each step narrows or adds to the one before it.</p>
      <div class="access-steps">
        <div class="step"><span class="step-num">1</span><div><strong>Object permissions</strong><span>Give a profile Create, Read, Edit, Delete, View All, or Modify All for each object.</span></div></div>
        <div class="step"><span class="step-num">2</span><div><strong>Field-level security</strong><span>Limit which fields a profile or permission set can read or edit. Edit also turns on Read.</span></div></div>
        <div class="step"><span class="step-num">3</span><div><strong>Record access</strong><span>The owner, org-wide default, manual shares, and role hierarchy decide which rows a user can open.</span></div></div>
        <div class="step"><span class="step-num">4</span><div><strong>Permission sets</strong><span>Add extra rights to a user without making a new profile. Assigned sets combine with the profile.</span></div></div>
      </div>
    </section>`;
  return setupPage({
    active: 'overview',
    title: 'Setup',
    desc: 'Configure objects, users, and access for Gemnava CRM.',
    content,
  });
}

/* ---------- Object Manager ---------- */

function setupObjectsView() {
  const data = state.setup.objectsData;
  if (!data) {
    return setupPage({ active: 'objects', title: 'Object Manager', desc: 'Manage standard and custom objects and their fields.', content: loadingView() });
  }
  const rows = data.objects.map((obj) => {
    const locked = obj.kind !== 'custom' || obj.is_system;
    const actions = `
      <div class="row-actions">
        <button type="button" class="btn btn-secondary btn-sm" data-action="open-object-fields" data-api="${attr(obj.api_name)}">Fields</button>
        ${obj.archived ? '' : `<button type="button" class="btn btn-secondary btn-sm" data-action="edit-object" data-api="${attr(obj.api_name)}">Edit</button>`}
        ${!locked && !obj.archived ? `<button type="button" class="btn btn-secondary btn-sm" data-action="archive-object" data-api="${attr(obj.api_name)}">Archive</button>` : ''}
        ${obj.archived ? `<button type="button" class="btn btn-secondary btn-sm" data-action="restore-object" data-api="${attr(obj.api_name)}">Restore</button>` : ''}
        ${!locked && obj.kind === 'custom' ? `<button type="button" class="btn btn-secondary btn-sm" data-action="delete-object" data-api="${attr(obj.api_name)}">${icon('trash')} Delete</button>` : ''}
      </div>`;
    return `
    <tr${obj.archived ? ' style="opacity:0.65"' : ''}>
      <td>
        <div class="object-cell">
          <div class="page-icon">${icon(objectIcon(obj))}</div>
          <div>
            <span class="object-cell-name">${esc(obj.label)} ${obj.archived ? '<span class="badge badge-gray">Archived</span>' : ''}</span>
            <span class="object-cell-desc">${esc(obj.description || 'No description')}</span>
          </div>
        </div>
      </td>
      <td><code>${esc(obj.api_name)}</code></td>
      <td><span class="badge ${obj.kind === 'custom' ? 'badge-purple' : 'badge-teal'}">${obj.kind === 'custom' ? 'Custom' : 'Standard'}</span></td>
      <td>${esc(OWD_LABELS[obj.owd] || obj.owd)}</td>
      <td>${esc(formatNumber(obj.field_count))}</td>
      <td>${esc(formatNumber(obj.record_count))}</td>
      <td>${actions}</td>
    </tr>`;
  }).join('');

  const content = `<section class="card">
    <div class="table-wrap">
      <table class="data-table">
        <thead><tr><th>Object</th><th>API name</th><th>Type</th><th>Record access</th><th>Fields</th><th>Records</th><th></th></tr></thead>
        <tbody>${rows || '<tr><td colspan="7" class="muted">No objects yet.</td></tr>'}</tbody>
      </table>
    </div>
  </section>`;

  return setupPage({
    active: 'objects',
    title: 'Object Manager',
    desc: 'Standard objects ship with Gemnava CRM. Custom objects and fields let you model your own process.',
    actions: `<button type="button" class="btn btn-primary" data-action="new-object">${icon('plus')} New object</button>`,
    content,
  });
}

/* ---------- Users ---------- */

function setupUsersView() {
  const users = state.setup.usersData;
  const meta = state.setup.meta;
  if (!users || !meta) {
    return setupPage({ active: 'users', title: 'Users', desc: 'Manage people, roles, profiles, and permission set assignments.', content: loadingView() });
  }
  const rows = users.map((user) => `
    <tr>
      <td>
        <div class="object-cell">
          ${avatar(user.name, 'avatar-lg')}
          <div>
            <span class="object-cell-name">${esc(user.name)}</span>
            <span class="object-cell-desc">${esc(user.email)}</span>
          </div>
        </div>
      </td>
      <td>${esc(user.role.name)}</td>
      <td>${esc(user.profile.name)}${user.allow_login === false ? ' <span class="badge badge-amber">Login off</span>' : ''}</td>
      <td>
        ${user.permission_sets.length
          ? `<div style="display:flex;gap:6px;flex-wrap:wrap">${user.permission_sets.map((ps) => `<span class="pill pill-gray">${esc(ps.name)}</span>`).join('')}</div>`
          : '<span class="muted">None</span>'}
      </td>
      <td>${user.active ? '<span class="badge badge-teal">Active</span>' : '<span class="badge badge-gray">Inactive</span>'}</td>
      <td>${user.last_login_at ? esc(formatDateTime(user.last_login_at)) : '<span class="muted">Never</span>'}</td>
      <td>
        <div class="row-actions">
          <button type="button" class="btn btn-secondary btn-sm" data-action="manage-user" data-id="${attr(user.id)}">Edit</button>
          <button type="button" class="btn btn-secondary btn-sm" data-action="reset-password" data-id="${attr(user.id)}">Reset password</button>
        </div>
      </td>
    </tr>`).join('');

  const content = `<section class="card">
    <div class="table-wrap">
      <table class="data-table">
        <thead><tr><th>User</th><th>Role</th><th>Profile</th><th>Permission sets</th><th>Status</th><th>Last login</th><th></th></tr></thead>
        <tbody>${rows}</tbody>
      </table>
    </div>
  </section>`;

  return setupPage({
    active: 'users',
    title: 'Users',
    desc: 'Every user has one role, one profile, and any number of permission sets.',
    actions: `<button type="button" class="btn btn-primary" data-action="new-user">${icon('plus')} New user</button>`,
    content,
  });
}

/* ---------- Security & permissions ---------- */

function setupSecurityView() {
  const sec = state.setup.security;
  if (!sec.overview) {
    return setupPage({ active: 'security', title: 'Security & Permissions', desc: 'Choose a profile or permission set to review its access.', content: loadingView() });
  }
  const subjectButton = (subject, type) => {
    const active = sec.selected && sec.selected.type === type && sec.selected.id === subject.id;
    const sub = type === 'profile' ? (subject.is_admin ? 'Full access · locked' : 'Profile') : 'Permission set';
    return `<button type="button" class="subject-btn ${active ? 'active' : ''}" data-action="select-subject" data-type="${type}" data-id="${attr(subject.id)}">
      <span class="subject-btn-icon">${icon(type === 'profile' ? 'shield' : 'key')}</span>
      <span class="subject-btn-text"><strong>${esc(subject.name)}</strong><small>${sub}</small></span>
      ${subject.is_admin ? icon('lock', 'icon-lock') : ''}
    </button>`;
  };
  const panels = `
    <p class="panel-label">Profiles</p>
    ${sec.overview.profiles.map((p) => subjectButton(p, 'profile')).join('')}
    <p class="panel-label">Permission sets</p>
    ${sec.overview.permission_sets.map((ps) => subjectButton(ps, 'permission_set')).join('')}`;

  const content = `<div class="security-layout">
    <aside class="card subject-panel">${panels}</aside>
    <section class="card security-main" id="security-main">${securityMainHtml()}</section>
  </div>`;

  return setupPage({
    active: 'security',
    title: 'Security & Permissions',
    desc: 'Assign object rights and field-level security to profiles and permission sets. System Administrator is always full access.',
    content,
  });
}

function securityMainHtml() {
  const sec = state.setup.security;
  const detail = sec.detail;
  if (!detail) {
    return '<div class="loading-view"><div class="spinner"></div><p>Loading permissions...</p></div>';
  }
  const subject = detail.subject;
  const readOnly = subject.read_only;
  const isProfile = subject.kind === 'profile';
  const tab = sec.tab || 'objects';

  const head = `<div class="subject-head">
    <div class="subject-head-icon">${icon(isProfile ? 'shield' : 'key')}</div>
    <div class="subject-head-main">
      <div class="subject-title-row">
        <h2 class="subject-title">${esc(subject.name)}</h2>
        <span class="badge ${isProfile ? 'badge-teal' : 'badge-purple'}">${isProfile ? 'Profile' : 'Permission set'}</span>
        ${readOnly ? `<span class="badge badge-amber">${icon('lock')} Locked</span>` : ''}
      </div>
      <p class="subject-desc">${esc(subject.description || (isProfile ? 'Profile permissions.' : 'Additive permissions.'))}</p>
    </div>
  </div>
  ${readOnly ? `<div class="notice notice-lock">${icon('lock')}<span><strong>Full access by design.</strong> The System Administrator profile always has every object and field permission. It cannot be reduced in this starter.</span></div>` : ''}
  <div class="security-tabs">
    <button type="button" class="sec-tab ${tab === 'objects' ? 'active' : ''}" data-action="security-tab" data-tab="objects">Object permissions</button>
    <button type="button" class="sec-tab ${tab === 'fields' ? 'active' : ''}" data-action="security-tab" data-tab="fields">Field-level security</button>
  </div>`;

  if (tab === 'objects') {
    const rows = detail.objects.map((obj) => `
      <tr>
        <td>
          <span class="object-cell-name">${esc(obj.label)}</span>
          <span class="object-cell-desc"><code>${esc(obj.api_name)}</code>${obj.kind === 'custom' ? ' · Custom' : ''}</span>
        </td>
        ${PERM_COLUMNS.map(([key, label]) => `<td><input type="checkbox" class="perm-check" data-perm-object="${attr(obj.id)}" data-perm-key="${key}" ${obj[key] ? 'checked' : ''} ${readOnly ? 'disabled' : ''} aria-label="${esc(label)} on ${attr(obj.label)}"></td>`).join('')}
      </tr>`).join('');
    return `${head}
      <div class="table-wrap">
        <table class="data-table perm-table">
          <thead><tr><th>Object</th>${PERM_COLUMNS.map(([, label]) => `<th>${esc(label)}</th>`).join('')}</tr></thead>
          <tbody>${rows}</tbody>
        </table>
      </div>
      <div class="legend-note">View All lets a user open every record of the object. Modify All also lets them edit, delete, and share every record. Any other right implies Read.</div>
      <div class="security-foot">
        <p class="help-text">${readOnly ? 'This profile is read-only by design.' : 'Changes apply to every user with this profile or permission set.'}</p>
        ${readOnly ? '' : `<button type="button" class="btn btn-primary" data-action="save-object-perms">${icon('check')} Save object permissions</button>`}
      </div>`;
  }

  const fieldObject = detail.objects.find((obj) => obj.id === sec.fieldObjectId) || detail.objects[0] || null;
  const fields = fieldObject ? detail.fields.filter((field) => field.object_id === fieldObject.id) : [];
  const objectRead = !!(fieldObject && fieldObject.can_read);
  const fieldDisabled = readOnly || !objectRead;
  const objectOptions = detail.objects.map((obj) =>
    `<option value="${attr(obj.id)}" ${fieldObject && obj.id === fieldObject.id ? 'selected' : ''}>${esc(obj.label)} (${esc(obj.api_name)})</option>`).join('');
  const fieldRows = fields.map((field) => `
    <tr>
      <td><span class="object-cell-name">${esc(field.label)}</span></td>
      <td><code>${esc(field.api_name)}</code></td>
      <td>${esc(FIELD_TYPE_LABELS[field.type] || field.type)}</td>
      <td><input type="checkbox" class="perm-check" data-perm-field="${attr(field.id)}" data-perm-key="can_read" ${field.can_read ? 'checked' : ''} ${fieldDisabled ? 'disabled' : ''} aria-label="Read ${attr(field.label)}"></td>
      <td><input type="checkbox" class="perm-check" data-perm-field="${attr(field.id)}" data-perm-key="can_edit" ${field.can_edit ? 'checked' : ''} ${fieldDisabled ? 'disabled' : ''} aria-label="Edit ${attr(field.label)}"></td>
    </tr>`).join('');

  return `${head}
    <div class="field-object-bar">
      <label for="field-object-select">Object</label>
      <select id="field-object-select" class="input field-object-select" data-security-field-object>${objectOptions}</select>
      ${fieldObject && !objectRead && !readOnly ? '<span class="badge badge-amber">Read is off for this object</span>' : ''}
    </div>
    ${fieldObject && !objectRead && !readOnly ? `<div class="notice notice-warn">${icon('alert')}<span>This subject has no Read access to ${esc(fieldObject.label)}. Field-level security takes effect only after you grant Read on the Object permissions tab.</span></div>` : ''}
    <div class="table-wrap">
      <table class="data-table perm-table">
        <thead><tr><th>Field</th><th>API name</th><th>Type</th><th>Read</th><th>Edit</th></tr></thead>
        <tbody>${fieldRows || `<tr><td colspan="5"><span class="muted">No fields on this object.</span></td></tr>`}</tbody>
      </table>
    </div>
    <div class="legend-note">Field permissions only take effect together with object Read or Edit. Checking Edit also turns on Read.</div>
    <div class="security-foot">
      <p class="help-text">${readOnly ? 'This profile is read-only by design.' : 'These changes apply to every user with this profile or permission set.'}</p>
      ${readOnly ? '' : `<button type="button" class="btn btn-primary" data-action="save-field-perms" ${fieldDisabled ? 'disabled' : ''}>${icon('check')} Save field permissions</button>`}
    </div>`;
}

function updateSecurityMain() {
  const host = document.getElementById('security-main');
  if (host) host.innerHTML = securityMainHtml();
}

async function refreshSetupObjects() {
  const data = await api('/api/setup/objects?include_archived=1');
  state.setup.objectsData = data;
}

async function refreshSetupUsers() {
  const data = await api('/api/setup/users');
  state.setup.usersData = data.users || [];
}

async function renderSetupRoute(r, seq) {
  const sub = r.sub || 'overview';
  if (sub === 'overview') {
    const data = await api('/api/setup/overview');
    if (seq !== routeSeq) return;
    state.setup.overview = data;
    renderApp({ route: r });
  } else if (sub === 'objects') {
    const data = await api('/api/setup/objects?include_archived=1');
    if (seq !== routeSeq) return;
    state.setup.objectsData = data;
    renderApp({ route: r });
  } else if (sub === 'apps') {
    const [appsRes, metaRes] = await Promise.all([api('/api/setup/apps'), api('/api/setup/meta')]);
    if (seq !== routeSeq) return;
    state.setup.appsData = appsRes;
    state.setup.appsMeta = metaRes;
    renderApp({ route: r });
  } else if (sub === 'data') {
    await renderSetupData(r, seq);
  } else if (sub === 'templates') {
    const res = await api('/api/setup/packages');
    if (seq !== routeSeq) return;
    state.setup.packagesData = res;
    renderApp({ route: r });
  } else if (sub === 'audit') {
    const res = await api('/api/setup/audit');
    if (seq !== routeSeq) return;
    state.setup.auditData = res;
    renderApp({ route: r });
  } else if (sub === 'jobs') {
    const [jobsRes, mktRes] = await Promise.all([api('/api/setup/jobs'), api('/api/setup/marketing-config').catch(() => null)]);
    if (seq !== routeSeq) return;
    state.setup.jobsData = jobsRes;
    state.setup.mktData = mktRes;
    renderApp({ route: r });
  } else if (sub === 'users') {
    const [usersRes, metaRes] = await Promise.all([api('/api/setup/users'), api('/api/setup/meta')]);
    if (seq !== routeSeq) return;
    state.setup.usersData = usersRes.users || [];
    state.setup.meta = metaRes;
    renderApp({ route: r });
  } else if (sub === 'security') {
    const overview = await api('/api/setup/security');
    if (seq !== routeSeq) return;
    const sec = state.setup.security;
    sec.overview = overview;
    const valid = (type, id) => type === 'profile'
      ? overview.profiles.some((p) => p.id === id)
      : overview.permission_sets.some((ps) => ps.id === id);
    if (!sec.selected || !valid(sec.selected.type, sec.selected.id)) {
      const defaultProfile = overview.profiles.find((p) => p.name === 'Sales User')
        || overview.profiles.find((p) => !p.is_admin) || overview.profiles[0];
      sec.selected = defaultProfile
        ? { type: 'profile', id: defaultProfile.id }
        : (overview.permission_sets[0] ? { type: 'permission_set', id: overview.permission_sets[0].id } : null);
      sec.tab = 'objects';
      sec.fieldObjectId = null;
    }
    sec.detail = null;
    if (sec.selected) {
      const detail = await api(`/api/setup/security/${sec.selected.type}/${sec.selected.id}`);
      if (seq !== routeSeq) return;
      sec.detail = detail;
      if (!sec.fieldObjectId || !detail.objects.some((o) => o.id === sec.fieldObjectId)) {
        sec.fieldObjectId = detail.objects[0] ? detail.objects[0].id : null;
      }
    }
    renderApp({ route: r });
  } else if (typeof ADMIN_SETUP_ROUTES !== 'undefined' && ADMIN_SETUP_ROUTES.includes(sub)) {
    await renderSetupAdminRoute(r, sub, seq);
  } else {
    history.replaceState(null, '', '#/setup');
    await renderSetupRoute({ name: 'setup', sub: 'overview' }, seq);
  }
}

async function renderSetupData(r, seq) {
  const res = await api('/api/setup/import-jobs');
  if (seq !== routeSeq) return;
  state.setup.dataData = res;
  renderApp({ route: r });
}

let subjectSeq = 0;

async function selectSubject(type, id) {
  const sec = state.setup.security;
  const seq = ++subjectSeq;
  sec.selected = { type, id };
  sec.tab = 'objects';
  sec.detail = null;
  sec.fieldObjectId = null;
  renderApp({ route: state.route });
  try {
    const detail = await api(`/api/setup/security/${type}/${id}`);
    if (seq !== subjectSeq) return;
    sec.detail = detail;
    sec.fieldObjectId = detail.objects[0] ? detail.objects[0].id : null;
    renderApp({ route: state.route });
  } catch (err) {
    if (seq !== subjectSeq) return;
    showToast(err.message || 'Could not load permissions.', 'error');
    await route();
  }
}

async function reloadSecurityDetail() {
  const sec = state.setup.security;
  if (!sec.selected) return;
  const detail = await api(`/api/setup/security/${sec.selected.type}/${sec.selected.id}`);
  sec.detail = detail;
  if (!sec.fieldObjectId || !detail.objects.some((o) => o.id === sec.fieldObjectId)) {
    sec.fieldObjectId = detail.objects[0] ? detail.objects[0].id : null;
  }
  renderApp({ route: state.route });
}

async function saveObjectPermissions(button) {
  const sec = state.setup.security;
  if (!sec.detail || !sec.selected) return;
  const byId = {};
  sec.detail.objects.forEach((obj) => { byId[obj.id] = { object_id: obj.id }; });
  document.querySelectorAll('[data-perm-object]').forEach((checkbox) => {
    const grant = byId[checkbox.dataset.permObject];
    if (grant) grant[checkbox.dataset.permKey] = checkbox.checked;
  });
  button.disabled = true;
  button.textContent = 'Saving...';
  try {
    await api(`/api/setup/security/${sec.selected.type}/${sec.selected.id}/objects`, {
      method: 'PUT', body: { grants: Object.values(byId) },
    });
    sec.tab = 'objects';
    await reloadSecurityDetail();
    showToast('Object permissions saved.');
  } catch (err) {
    button.disabled = false;
    button.innerHTML = `${icon('check')} Save object permissions`;
    showToast(err.message || 'Could not save permissions.', 'error');
  }
}

async function saveFieldPermissions(button) {
  const sec = state.setup.security;
  if (!sec.detail || !sec.selected) return;
  const fieldIds = new Set(sec.detail.fields.filter((field) => field.object_id === sec.fieldObjectId).map((field) => field.id));
  const grants = {};
  document.querySelectorAll('[data-perm-field]').forEach((checkbox) => {
    const fieldId = checkbox.dataset.permField;
    if (!fieldIds.has(fieldId)) return;
    if (!grants[fieldId]) grants[fieldId] = { field_id: fieldId, can_read: false, can_edit: false };
    grants[fieldId][checkbox.dataset.permKey] = checkbox.checked;
  });
  button.disabled = true;
  button.textContent = 'Saving...';
  try {
    await api(`/api/setup/security/${sec.selected.type}/${sec.selected.id}/fields`, {
      method: 'PUT', body: { grants: Object.values(grants) },
    });
    sec.tab = 'fields';
    await reloadSecurityDetail();
    showToast('Field permissions saved.');
  } catch (err) {
    button.disabled = false;
    button.innerHTML = `${icon('check')} Save field permissions`;
    showToast(err.message || 'Could not save field permissions.', 'error');
  }
}
