/* Gemnava CRM — Setup administration views: relationships, page layouts,
profiles, permission sets, roles, sharing rules, login history, effective
permissions, security settings, and object/field/user dialogs. */

const ADMIN_SETUP_ROUTES = [
  'relationships', 'layouts', 'profiles', 'permission-sets', 'roles',
  'sharing', 'login-history', 'effective-permissions', 'security-settings',
];

function adminLoadingPage(active, title, desc) {
  return setupPage({ active, title, desc, content: loadingView() });
}

function adminCardFormError(id) {
  return `<div id="${id}" class="form-error" hidden></div>`;
}

function profileRowMap(list, keyName, valueName) {
  const map = {};
  (list || []).forEach((item) => { map[item[keyName]] = item[valueName]; });
  return map;
}

async function reloadProfiles(selectId) {
  const res = await api('/api/setup/profiles');
  state.setup.profilesData = res;
  if (selectId) state.setup.profileSelectedId = selectId;
  const ids = (res.profiles || []).map((p) => p.id);
  if (!state.setup.profileSelectedId || !ids.includes(state.setup.profileSelectedId)) {
    const preferred = (res.profiles || []).find((p) => p.name === 'Sales User' && !p.is_admin)
      || (res.profiles || []).find((p) => !p.is_admin) || (res.profiles || [])[0];
    state.setup.profileSelectedId = preferred ? preferred.id : null;
  }
  renderApp({ route: state.route });
}

async function reloadPermissionSets(selectId) {
  const res = await api('/api/setup/permission-sets');
  state.setup.permissionSetsData = res;
  if (selectId) state.setup.psSelectedId = selectId;
  const ids = (res.permission_sets || []).map((ps) => ps.id);
  if (!state.setup.psSelectedId || !ids.includes(state.setup.psSelectedId)) {
    state.setup.psSelectedId = (res.permission_sets || [])[0] ? res.permission_sets[0].id : null;
  }
  renderApp({ route: state.route });
}

async function reloadRoles(selectId) {
  const res = await api('/api/setup/roles');
  state.setup.rolesData = res;
  if (selectId) state.setup.roleSelectedId = selectId;
  const ids = (res.roles || []).map((r) => r.id);
  if (!state.setup.roleSelectedId || !ids.includes(state.setup.roleSelectedId)) {
    const preferred = (res.roles || []).find((r) => r.name === 'CEO') || (res.roles || [])[0];
    state.setup.roleSelectedId = preferred ? preferred.id : null;
  }
  renderApp({ route: state.route });
}

async function loadLayoutsObject(objectApi, selectLayoutId) {
  const res = await api(`/api/setup/objects/${encodeURIComponent(objectApi)}/layouts`);
  if (!state.setup.layoutsData) state.setup.layoutsData = {};
  state.setup.layoutsData.objectApi = objectApi;
  state.setup.layoutsData.data = res;
  if (selectLayoutId !== undefined) state.setup.layoutEditorId = selectLayoutId;
  if (state.setup.layoutEditorId && !(res.layouts || []).some((l) => l.id === state.setup.layoutEditorId)) {
    state.setup.layoutEditorId = null;
  }
}

async function reloadLayoutsForCurrentObject(selectLayoutId) {
  const data = state.setup.layoutsData;
  if (!data || !data.objectApi) return;
  await loadLayoutsObject(data.objectApi, selectLayoutId);
  renderApp({ route: state.route });
}

async function loadSharingForObject(objectApi) {
  const existing = state.setup.sharingData || {};
  const rulesRes = await api(`/api/setup/objects/${encodeURIComponent(objectApi)}/sharing-rules`);
  const selected = (existing.objects || []).find((obj) => obj.api_name === objectApi) || null;
  state.setup.sharingData = {
    objects: existing.objects || [],
    roles: existing.roles || [],
    users: existing.users || [],
    objectApi,
    selected,
    rules: rulesRes.rules || [],
  };
  state.setup.sharingObjectApi = objectApi;
}

async function loadEffectivePermissions(userId) {
  const users = state.setup.effectiveData ? state.setup.effectiveData.users : [];
  const detail = await api(`/api/setup/effective-permissions?user_id=${encodeURIComponent(userId)}`);
  state.setup.effectiveData = { users, selectedUserId: userId, detail };
  state.setup.effectiveUserId = userId;
  renderApp({ route: state.route });
}

async function renderSetupAdminRoute(r, sub, seq) {
  if (sub === 'relationships') {
    const res = await api('/api/setup/relationships');
    if (seq !== routeSeq) return;
    state.setup.relationshipsData = res;
    renderApp({ route: r });
  } else if (sub === 'layouts') {
    const [objectsRes] = await Promise.all([api('/api/setup/objects?include_archived=1')]);
    if (seq !== routeSeq) return;
    const objects = (objectsRes.objects || []).filter((obj) => !obj.archived);
    let objectApi = state.setup.layoutsObjectApi;
    if (!objectApi || !objects.some((obj) => obj.api_name === objectApi)) {
      objectApi = (objects.find((obj) => obj.api_name === 'Account') || objects[0] || {}).api_name || '';
    }
    state.setup.layoutsData = { objects, objectApi, data: null };
    state.setup.layoutsObjectApi = objectApi;
    if (objectApi) {
      await loadLayoutsObject(objectApi, state.setup.layoutEditorId);
      if (seq !== routeSeq) return;
    }
    renderApp({ route: r });
  } else if (sub === 'profiles') {
    const res = await api('/api/setup/profiles');
    if (seq !== routeSeq) return;
    state.setup.profilesData = res;
    const ids = (res.profiles || []).map((p) => p.id);
    if (!state.setup.profileSelectedId || !ids.includes(state.setup.profileSelectedId)) {
      const preferred = (res.profiles || []).find((p) => p.name === 'Sales User' && !p.is_admin)
        || (res.profiles || []).find((p) => !p.is_admin) || (res.profiles || [])[0];
      state.setup.profileSelectedId = preferred ? preferred.id : null;
    }
    renderApp({ route: r });
  } else if (sub === 'permission-sets') {
    const res = await api('/api/setup/permission-sets');
    if (seq !== routeSeq) return;
    state.setup.permissionSetsData = res;
    const ids = (res.permission_sets || []).map((ps) => ps.id);
    if (!state.setup.psSelectedId || !ids.includes(state.setup.psSelectedId)) {
      state.setup.psSelectedId = (res.permission_sets || [])[0] ? res.permission_sets[0].id : null;
    }
    renderApp({ route: r });
  } else if (sub === 'roles') {
    const res = await api('/api/setup/roles');
    if (seq !== routeSeq) return;
    state.setup.rolesData = res;
    const ids = (res.roles || []).map((r) => r.id);
    if (!state.setup.roleSelectedId || !ids.includes(state.setup.roleSelectedId)) {
      const preferred = (res.roles || []).find((r) => r.name === 'CEO') || (res.roles || [])[0];
      state.setup.roleSelectedId = preferred ? preferred.id : null;
    }
    renderApp({ route: r });
  } else if (sub === 'sharing') {
    const [objectsRes, rolesRes] = await Promise.all([api('/api/setup/objects'), api('/api/setup/roles')]);
    if (seq !== routeSeq) return;
    const objects = (objectsRes.objects || []).filter((obj) => !obj.archived);
    let objectApi = state.setup.sharingObjectApi;
    if (!objectApi || !objects.some((obj) => obj.api_name === objectApi)) {
      objectApi = (objects.find((obj) => obj.api_name === 'Account') || objects[0] || {}).api_name || '';
    }
    state.setup.sharingData = {
      objects, roles: rolesRes.roles || [], users: rolesRes.users || [], objectApi, selected: null, rules: [],
    };
    if (objectApi) {
      await loadSharingForObject(objectApi);
      if (seq !== routeSeq) return;
    }
    renderApp({ route: r });
  } else if (sub === 'login-history') {
    const res = await api('/api/setup/login-history?limit=100');
    if (seq !== routeSeq) return;
    state.setup.loginHistoryData = res;
    renderApp({ route: r });
  } else if (sub === 'effective-permissions') {
    const [usersRes] = await Promise.all([api('/api/setup/users')]);
    if (seq !== routeSeq) return;
    const users = usersRes.users || [];
    let userId = state.setup.effectiveUserId || (state.user && state.user.id);
    if (!users.some((u) => u.id === userId)) userId = users[0] ? users[0].id : '';
    state.setup.effectiveData = { users, selectedUserId: userId, detail: null };
    state.setup.effectiveUserId = userId;
    if (userId) {
      const detail = await api(`/api/setup/effective-permissions?user_id=${encodeURIComponent(userId)}`);
      if (seq !== routeSeq) return;
      state.setup.effectiveData.detail = detail;
    }
    renderApp({ route: r });
  } else if (sub === 'security-settings') {
    const res = await api('/api/setup/security-settings');
    if (seq !== routeSeq) return;
    state.setup.securitySettingsData = res;
    renderApp({ route: r });
  }
}

/* ---------- Relationships ---------- */

function setupRelationshipsView() {
  const data = state.setup.relationshipsData;
  if (!data) return adminLoadingPage('relationships', 'Relationships', 'Review lookup, master-detail, and one-to-one links between objects.');
  const objectOptions = (data.objects || []).map((obj) =>
    `<option value="${attr(obj.api_name)}">${esc(obj.label)} (${esc(obj.api_name)})</option>`).join('');
  const targetOptions = `<option value="User">User (system)</option>${objectOptions}`;
  const rows = (data.relationships || []).map((rel) => `
    <tr>
      <td><span class="object-cell-name">${esc(rel.source_object_label)}</span><span class="object-cell-desc"><code>${esc(rel.source_object_api)}</code></span></td>
      <td><span class="object-cell-name">${esc(rel.label)}</span><span class="object-cell-desc"><code>${esc(rel.field_api)}</code></span></td>
      <td><span class="badge ${rel.relationship_type === 'lookup' ? 'badge-teal' : 'badge-purple'}">${esc(rel.type_label || rel.relationship_type)}</span></td>
      <td>${rel.reference_to === 'User' ? '<span class="muted">User</span>' : `<span class="object-cell-name">${esc(rel.target_label)}</span><span class="object-cell-desc"><code>${esc(rel.reference_to)}</code></span>`}</td>
      <td><span class="muted">${esc(rel.delete_rule || 'restrict')}</span>${rel.is_system ? ' <span class="badge badge-gray">System</span>' : ''}</td>
      <td>${rel.is_system ? '<span class="muted">Locked</span>' : `<button type="button" class="btn btn-secondary btn-sm" data-action="delete-relationship" data-object="${attr(rel.source_object_api)}" data-field="${attr(rel.field_id)}">${icon('trash')} Delete</button>`}</td>
    </tr>`).join('');
  const content = `
    <section class="card" style="margin-bottom:18px">
      <h2 class="section-title">Add a relationship</h2>
      <p class="section-sub">A lookup or master-detail relationship creates a field on the source object. Many-to-many creates two master-detail fields on a junction object.</p>
      <form data-form="relationship" autocomplete="off">
        ${adminCardFormError('relationship-error')}
        <div class="form-grid">
          <div class="form-field"><label class="form-label" for="rel_source">Source object</label>
            <select class="input" id="rel_source" name="source_object_api" required>${objectOptions}</select></div>
          <div class="form-field"><label class="form-label" for="rel_target">Target object</label>
            <select class="input" id="rel_target" name="target_object_api" required>${targetOptions}</select></div>
          <div class="form-field"><label class="form-label" for="rel_type">Relationship type</label>
            <select class="input" id="rel_type" name="relationship_type">
              <option value="lookup">Lookup</option>
              <option value="master_detail">Master-Detail</option>
              <option value="one_to_one">One-to-One</option>
              <option value="many_to_many">Many-to-Many (through junction)</option>
            </select></div>
          <div class="form-field"><label class="form-label" for="rel_label">Field label</label>
            <input class="input" id="rel_label" name="label" maxlength="80" required placeholder="e.g. Primary Account"></div>
          <div class="form-field"><label class="form-label" for="rel_api">Field API name (optional)</label>
            <input class="input" id="rel_api" name="api_name" maxlength="60" placeholder="Generated when blank"></div>
          <div class="form-field"><label class="form-label" for="rel_junction">Junction object (many-to-many only)</label>
            <select class="input" id="rel_junction" name="junction_object_api"><option value="">None</option>${objectOptions}</select></div>
        </div>
        <div class="security-foot" style="margin-top:12px">
          <p class="help-text">System fields and standard relationships cannot be deleted here.</p>
          <button type="submit" class="btn btn-primary">${icon('plus')} Add relationship</button>
        </div>
      </form>
    </section>
    <section class="card">
      <div class="table-wrap">
        <table class="data-table">
          <thead><tr><th>Source object</th><th>Relationship field</th><th>Type</th><th>Related to</th><th>Delete rule</th><th></th></tr></thead>
          <tbody>${rows || '<tr><td colspan="6" class="muted">No relationships yet.</td></tr>'}</tbody>
        </table>
      </div>
    </section>`;
  return setupPage({ active: 'relationships', title: 'Relationships', desc: 'See how objects connect. Add lookup, master-detail, one-to-one, or many-to-many relationships.', content });
}

/* ---------- Page Layouts ---------- */

function layoutSectionEditorHtml(fields, section) {
  const selected = new Set((section && section.fields) || []);
  const fieldChecks = fields.map((field) => `
    <label class="checkbox-field" style="margin-bottom:4px">
      <input type="checkbox" data-layout-field value="${attr(field.api_name)}" ${selected.has(field.api_name) ? 'checked' : ''}>
      <span>${esc(field.label)} <span class="muted">(${esc(field.api_name)})</span></span>
    </label>`).join('');
  const columns = section && section.columns ? section.columns : 2;
  return `<div class="layout-section card" style="padding:14px;margin-bottom:12px;background:var(--surface-soft)">
    <div class="form-grid" style="margin-bottom:10px">
      <div class="form-field"><label class="form-label">Section label</label>
        <input class="input layout-section-label" value="${attr((section && section.label) || 'Information')}" maxlength="80"></div>
      <div class="form-field"><label class="form-label">Columns</label>
        <select class="input layout-section-columns">${[1, 2, 3, 4].map((n) => `<option value="${n}" ${Number(columns) === n ? 'selected' : ''}>${n}</option>`).join('')}</select></div>
    </div>
    <div class="form-label">Fields in this section</div>
    <div class="checkbox-grid">${fieldChecks || '<p class="muted">No fields on this object.</p>'}</div>
    <div style="margin-top:8px"><button type="button" class="btn btn-secondary btn-sm" data-action="remove-layout-section">${icon('trash')} Remove section</button></div>
  </div>`;
}

function setupLayoutsView() {
  const holder = state.setup.layoutsData;
  if (!holder) return adminLoadingPage('layouts', 'Page Layouts', 'Control which fields appear on each object layout.');
  const objects = holder.objects || [];
  if (!holder.data) return adminLoadingPage('layouts', 'Page Layouts', 'Control which fields appear on each object layout.');
  const data = holder.data;
  const objectOptions = objects.map((obj) =>
    `<option value="${attr(obj.api_name)}" ${obj.api_name === holder.objectApi ? 'selected' : ''}>${esc(obj.label)} (${esc(obj.api_name)})</option>`).join('');
  const layouts = data.layouts || [];
  const assignments = data.assignments || [];
  const editorLayout = layouts.find((l) => l.id === state.setup.layoutEditorId) || null;
  const layoutRows = layouts.map((lay) => `
    <tr>
      <td><span class="object-cell-name">${esc(lay.name)}</span>${lay.is_default ? ' <span class="badge badge-teal">Default</span>' : ''}
        <span class="object-cell-desc">${esc(lay.description || 'No description')}</span></td>
      <td>${(lay.sections || []).length} sections · ${(lay.sections || []).reduce((n, s) => n + (s.fields || []).length, 0)} fields</td>
      <td class="row-actions">
        <button type="button" class="btn btn-secondary btn-sm" data-action="edit-layout" data-id="${attr(lay.id)}">Edit</button>
        <button type="button" class="btn btn-secondary btn-sm" data-action="delete-layout" data-id="${attr(lay.id)}" data-object="${attr(data.object.api_name)}">Delete</button>
      </td>
    </tr>`).join('');
  const assignmentRows = assignments.map((a) => `
    <tr>
      <td>${esc(a.layout_name || '')}</td>
      <td>${a.profile_name ? esc(a.profile_name) : '<span class="muted">All profiles</span>'}</td>
      <td>${a.record_type_label ? esc(a.record_type_label) : '<span class="muted">All record types</span>'}</td>
    </tr>`).join('');
  const editorHtml = editorLayout ? `
    <section class="card" style="margin-top:18px">
      <h2 class="section-title">Edit layout: ${esc(editorLayout.name)}</h2>
      <form data-form="layout" data-layout-id="${attr(editorLayout.id)}" data-object="${attr(data.object.api_name)}" autocomplete="off">
        ${adminCardFormError('layout-edit-error')}
        <div class="form-grid">
          <div class="form-field"><label class="form-label">Layout name</label>
            <input class="input" name="name" required maxlength="80" value="${attr(editorLayout.name)}"></div>
          <div class="form-field"><label class="form-label">Description</label>
            <input class="input" name="description" maxlength="500" value="${attr(editorLayout.description || '')}"></div>
        </div>
        <div id="layout-sections" style="margin-top:14px">
          ${(editorLayout.sections || []).map((section) => layoutSectionEditorHtml(data.fields || [], section)).join('')}
        </div>
        <div style="margin-bottom:12px"><button type="button" class="btn btn-secondary btn-sm" data-action="add-layout-section">${icon('plus')} Add section</button></div>
        <div class="security-foot">
          <p class="help-text">Fields appear in the order they are listed on the object.</p>
          <div class="row-actions">
            <button type="button" class="btn btn-secondary" data-action="cancel-layout-edit">Cancel</button>
            <button type="submit" class="btn btn-primary">${icon('check')} Save layout</button>
          </div>
        </div>
      </form>
    </section>` : '';
  const cloneOptions = layouts.map((l) => `<option value="${attr(l.id)}">${esc(l.name)}</option>`).join('');
  const content = `
    <section class="card" style="margin-bottom:18px">
      <div class="field-object-bar">
        <label for="layouts_object">Object</label>
        <select id="layouts_object" class="input field-object-select" data-layouts-object>${objectOptions}</select>
        ${data.object ? `<span class="badge badge-gray">${esc(data.object.label)}</span>` : ''}
      </div>
    </section>
    <section class="card" style="margin-bottom:18px">
      <h2 class="section-title">Layouts for ${esc(data.object.label)}</h2>
      <div class="table-wrap"><table class="data-table">
        <thead><tr><th>Layout</th><th>Contents</th><th></th></tr></thead>
        <tbody>${layoutRows || '<tr><td colspan="3" class="muted">No layouts yet.</td></tr>'}</tbody>
      </table></div>
      <div class="security-foot">
        <form data-form="layout-new" data-object="${attr(data.object.api_name)}" style="display:flex;gap:8px;align-items:flex-end;flex-wrap:wrap;flex:1">
          <div class="form-field" style="flex:1;min-width:180px"><label class="form-label">New layout name</label>
            <input class="input" name="name" required maxlength="80" placeholder="e.g. Compact layout"></div>
          <div class="form-field" style="min-width:170px"><label class="form-label">Start from</label>
            <select class="input" name="clone_from"><option value="">Default fields</option>${cloneOptions}</select></div>
          <button type="submit" class="btn btn-secondary">${icon('plus')} New layout</button>
        </form>
      </div>
    </section>
    ${editorHtml}
    <section class="card" style="margin-top:18px">
      <h2 class="section-title">Layout assignments</h2>
      <div class="table-wrap"><table class="data-table">
        <thead><tr><th>Layout</th><th>Profile</th><th>Record type</th></tr></thead>
        <tbody>${assignmentRows || '<tr><td colspan="3" class="muted">No explicit assignments. The default layout is used.</td></tr>'}</tbody>
      </table></div>
      <form data-form="layout-assign" data-object="${attr(data.object.api_name)}" style="margin-top:14px" autocomplete="off">
        ${adminCardFormError('layout-assign-error')}
        <div class="form-grid">
          <div class="form-field"><label class="form-label">Layout</label>
            <select class="input" name="layout_id" required>${layouts.map((l) => `<option value="${attr(l.id)}">${esc(l.name)}</option>`).join('')}</select></div>
          <div class="form-field"><label class="form-label">Profile</label>
            <select class="input" name="profile_id"><option value="">All profiles</option>${(data.profiles || []).map((p) => `<option value="${attr(p.id)}">${esc(p.name)}</option>`).join('')}</select></div>
          <div class="form-field"><label class="form-label">Record type</label>
            <select class="input" name="record_type_id"><option value="">All record types</option>${(data.record_types || []).map((rt) => `<option value="${attr(rt.id)}">${esc(rt.label)}</option>`).join('')}</select></div>
          <div class="form-field" style="display:flex;align-items:flex-end"><button type="submit" class="btn btn-primary">Assign layout</button></div>
        </div>
      </form>
    </section>`;
  return setupPage({ active: 'layouts', title: 'Page Layouts', desc: 'Choose fields, sections, and columns for each object. Assign a layout to a profile or record type.', content });
}

/* ---------- Profiles ---------- */

function setupProfilesView() {
  const data = state.setup.profilesData;
  if (!data) return adminLoadingPage('profiles', 'Profiles', 'Control what each group of users can see and do.');
  const profiles = data.profiles || [];
  const apps = data.apps || [];
  const selected = profiles.find((p) => p.id === state.setup.profileSelectedId) || profiles[0] || null;
  const listButtons = profiles.map((p) => {
    const active = selected && p.id === selected.id;
    return `<button type="button" class="subject-btn ${active ? 'active' : ''}" data-action="select-profile" data-id="${attr(p.id)}">
      <span class="subject-btn-icon">${icon(p.is_admin ? 'lock' : 'shield')}</span>
      <span class="subject-btn-text"><strong>${esc(p.name)}</strong><small>${p.is_admin ? 'Full access · locked' : (p.allow_login ? 'Profile' : 'Login disabled')}</small></span>
    </button>`;
  }).join('');
  const cloneOptions = profiles.map((p) => `<option value="${attr(p.id)}">${esc(p.name)}</option>`).join('');
  let main = '<section class="card security-main"><p class="muted">Choose a profile to edit.</p></section>';
  if (selected) {
    const locked = selected.is_admin;
    const appMap = profileRowMap(selected.app_permissions, 'app_id', 'can_access');
    const tabMap = {};
    (selected.tab_permissions || []).forEach((t) => { tabMap[`${t.app_id}|${t.object_id}`] = t.visibility; });
    const assigned = selected.assigned_users || [];
    const appBlocks = apps.map((app) => {
      const canAccess = locked ? true : (appMap[app.id] !== undefined ? !!appMap[app.id] : true);
      const tabRows = (app.tabs || []).map((tab) => {
        const key = `${app.id}|${tab.object_id}`;
        const visibility = locked ? 'DEFAULT_ON' : (tabMap[key] || 'DEFAULT_ON');
        return `<div class="field-object-bar" style="margin:0;padding:8px 0;border-top:1px solid var(--line)">
          <span style="flex:1">${esc(tab.object_label || tab.label)} <span class="muted">(${esc(tab.object_api)})</span></span>
          <select class="input" style="max-width:170px" data-profile-tab data-app-id="${attr(app.id)}" data-object-id="${attr(tab.object_id)}" ${locked ? 'disabled' : ''}>
            ${['DEFAULT_ON', 'DEFAULT_OFF', 'HIDDEN'].map((v) => `<option value="${v}" ${visibility === v ? 'selected' : ''}>${v === 'DEFAULT_ON' ? 'Default on' : (v === 'DEFAULT_OFF' ? 'Default off' : 'Hidden')}</option>`).join('')}
          </select>
        </div>`;
      }).join('');
      return `<div style="border:1px solid var(--line);border-radius:12px;padding:12px;margin-bottom:10px">
        <label class="checkbox-field" style="font-weight:650">
          <input type="checkbox" data-profile-app="${attr(app.id)}" ${canAccess ? 'checked' : ''} ${locked ? 'disabled' : ''}>
          <span>${esc(app.label)} <span class="muted">· ${esc(app.status)}</span></span>
        </label>
        ${tabRows || '<p class="muted" style="font-size:12.5px;margin-top:6px">No tabs in this app.</p>'}
      </div>`;
    }).join('');
    main = `<section class="card security-main">
      <form data-form="profile" data-profile-id="${attr(selected.id)}" autocomplete="off">
        ${adminCardFormError('profile-form-error')}
        <div class="form-grid">
          <div class="form-field"><label class="form-label" for="profile_name">Profile name</label>
            <input class="input" id="profile_name" name="name" required maxlength="80" value="${attr(selected.name)}" ${locked ? 'disabled' : ''}></div>
          <div class="form-field"><label class="form-label" for="profile_allow">Sign-in</label>
            <label class="checkbox-field" style="padding-top:8px"><input type="checkbox" id="profile_allow" name="allow_login" ${selected.allow_login ? 'checked' : ''} ${locked ? 'disabled' : ''}><span>Allow users with this profile to sign in</span></label></div>
          <div class="form-field span-2"><label class="form-label" for="profile_desc">Description</label>
            <input class="input" id="profile_desc" name="description" maxlength="500" value="${attr(selected.description || '')}" ${locked ? 'disabled' : ''}></div>
        </div>
        ${locked ? `<div class="notice notice-lock" style="margin-top:14px">${icon('lock')}<span><strong>System Administrator is locked.</strong> It always has every permission and allows sign-in.</span></div>` : ''}
        <div style="margin-top:16px">
          <span class="form-label">Users with this profile</span>
          <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:6px">${assigned.length ? assigned.map((u) => `<span class="pill pill-gray" title="${attr(u.email)}">${esc(u.name)}</span>`).join('') : '<span class="muted">No active users.</span>'}</div>
        </div>
        <h3 class="section-title" style="margin-top:18px">Apps and tabs</h3>
        <p class="section-sub">Turn an app off to hide it. A tab set to Default off appears only when a permission set grants it. Hidden always stays hidden.</p>
        ${appBlocks || '<p class="muted">No apps yet.</p>'}
        <div class="notice notice-info" style="margin-top:12px">${icon('shield')}<span>Object and field permissions are shared with Permission Sets. Edit them on the <a href="#/setup/security">Security &amp; Permissions</a> tab.</span></div>
        <div class="security-foot">
          <p class="help-text">${locked ? 'This profile is read-only by design.' : 'Changes apply to every user with this profile.'}</p>
          ${locked ? '' : `<div class="row-actions">
            <button type="button" class="btn btn-secondary" data-action="delete-profile" data-id="${attr(selected.id)}">${icon('trash')} Delete profile</button>
            <button type="submit" class="btn btn-primary">${icon('check')} Save profile</button>
          </div>`}
        </div>
      </form>
    </section>`;
  }
  const content = `<div class="security-layout">
    <aside class="card subject-panel">
      <p class="panel-label">Profiles</p>
      ${listButtons || '<p class="muted">No profiles.</p>'}
      <form data-form="profile-create" style="margin-top:12px;border-top:1px solid var(--line);padding-top:12px" autocomplete="off">
        ${adminCardFormError('profile-create-error')}
        <div class="form-field"><label class="form-label" for="new_profile_name">New profile</label>
          <input class="input" id="new_profile_name" name="name" required maxlength="80" placeholder="Profile name"></div>
        <div class="form-field"><label class="form-label" for="new_profile_clone">Clone permissions from</label>
          <select class="input" id="new_profile_clone" name="clone_from_id"><option value="">Start empty</option>${cloneOptions}</select></div>
        <button type="submit" class="btn btn-primary btn-sm">${icon('plus')} Create profile</button>
      </form>
    </aside>
    ${main}
  </div>`;
  return setupPage({ active: 'profiles', title: 'Profiles', desc: 'Profiles set the base permissions for a group of users. Use permission sets to add extra access.', content });
}

/* ---------- Permission Sets ---------- */

function setupPermissionSetsView() {
  const data = state.setup.permissionSetsData;
  if (!data) return adminLoadingPage('permission-sets', 'Permission Sets', 'Add extra access to selected users without changing their profile.');
  const sets = data.permission_sets || [];
  const apps = data.apps || [];
  const users = data.users || [];
  const selected = sets.find((ps) => ps.id === state.setup.psSelectedId) || sets[0] || null;
  const listButtons = sets.map((ps) => {
    const active = selected && ps.id === selected.id;
    return `<button type="button" class="subject-btn ${active ? 'active' : ''}" data-action="select-ps" data-id="${attr(ps.id)}">
      <span class="subject-btn-icon">${icon('key')}</span>
      <span class="subject-btn-text"><strong>${esc(ps.name)}</strong><small>${(ps.assigned_users || []).length} assigned</small></span>
    </button>`;
  }).join('');
  const cloneOptions = sets.map((ps) => `<option value="${attr(ps.id)}">${esc(ps.name)}</option>`).join('');
  let main = '<section class="card security-main"><p class="muted">Choose a permission set to edit.</p></section>';
  if (selected) {
    const appMap = profileRowMap(selected.app_permissions, 'app_id', 'can_access');
    const tabSet = new Set((selected.tab_permissions || []).filter((t) => t.visibility === 'DEFAULT_ON').map((t) => `${t.app_id}|${t.object_id}`));
    const assignedIds = new Set((selected.assigned_users || []).map((u) => u.id));
    const appBlocks = apps.map((app) => {
      const granted = !!appMap[app.id];
      const tabRows = (app.tabs || []).map((tab) => {
        const key = `${app.id}|${tab.object_id}`;
        return `<label class="checkbox-field" style="border-top:1px solid var(--line);padding:8px 0;margin:0">
          <input type="checkbox" data-ps-tab data-app-id="${attr(app.id)}" data-object-id="${attr(tab.object_id)}" ${tabSet.has(key) ? 'checked' : ''}>
          <span>Grant tab: ${esc(tab.object_label || tab.label)} <span class="muted">(${esc(tab.object_api)})</span></span>
        </label>`;
      }).join('');
      return `<div style="border:1px solid var(--line);border-radius:12px;padding:12px;margin-bottom:10px">
        <label class="checkbox-field" style="font-weight:650">
          <input type="checkbox" data-ps-app="${attr(app.id)}" ${granted ? 'checked' : ''}>
          <span>Grant app: ${esc(app.label)} <span class="muted">· ${esc(app.status)}</span></span>
        </label>
        ${tabRows || '<p class="muted" style="font-size:12.5px;margin-top:6px">No tabs in this app.</p>'}
      </div>`;
    }).join('');
    const userChecks = users.map((u) => `<label class="checkbox-field">
      <input type="checkbox" data-ps-user value="${attr(u.id)}" ${assignedIds.has(u.id) ? 'checked' : ''}>
      <span>${esc(u.name)} <span class="muted">(${esc(u.email)})</span></span>
    </label>`).join('');
    main = `<section class="card security-main">
      <form data-form="permission-set" data-id="${attr(selected.id)}" autocomplete="off">
        ${adminCardFormError('ps-form-error')}
        <div class="form-grid">
          <div class="form-field"><label class="form-label" for="ps_name">Permission set name</label>
            <input class="input" id="ps_name" name="name" required maxlength="80" value="${attr(selected.name)}"></div>
          <div class="form-field"><label class="form-label" for="ps_desc">Description</label>
            <input class="input" id="ps_desc" name="description" maxlength="500" value="${attr(selected.description || '')}"></div>
        </div>
        <h3 class="section-title" style="margin-top:18px">Apps and tabs</h3>
        <p class="section-sub">Permission sets add access. They cannot remove access from a profile, and HIDDEN on a profile still wins.</p>
        ${appBlocks || '<p class="muted">No apps yet.</p>'}
        <h3 class="section-title" style="margin-top:18px">Assigned users</h3>
        <p class="section-sub">Selected users get this permission set in this tenant.</p>
        <div class="checkbox-grid">${userChecks || '<p class="muted">No active users.</p>'}</div>
        <div class="notice notice-info" style="margin-top:12px">${icon('shield')}<span>Object and field grants are on the <a href="#/setup/security">Security &amp; Permissions</a> tab.</span></div>
        <div class="security-foot">
          <p class="help-text">Changes apply to every assigned user.</p>
          <div class="row-actions">
            <button type="button" class="btn btn-secondary" data-action="delete-ps" data-id="${attr(selected.id)}">${icon('trash')} Delete permission set</button>
            <button type="submit" class="btn btn-primary">${icon('check')} Save permission set</button>
          </div>
        </div>
      </form>
    </section>`;
  }
  const content = `<div class="security-layout">
    <aside class="card subject-panel">
      <p class="panel-label">Permission sets</p>
      ${listButtons || '<p class="muted">No permission sets.</p>'}
      <form data-form="ps-create" style="margin-top:12px;border-top:1px solid var(--line);padding-top:12px" autocomplete="off">
        ${adminCardFormError('ps-create-error')}
        <div class="form-field"><label class="form-label" for="new_ps_name">New permission set</label>
          <input class="input" id="new_ps_name" name="name" required maxlength="80" placeholder="Permission set name"></div>
        <div class="form-field"><label class="form-label" for="new_ps_clone">Clone grants from</label>
          <select class="input" id="new_ps_clone" name="clone_from_id"><option value="">Start empty</option>${cloneOptions}</select></div>
        <button type="submit" class="btn btn-primary btn-sm">${icon('plus')} Create permission set</button>
      </form>
    </aside>
    ${main}
  </div>`;
  return setupPage({ active: 'permission-sets', title: 'Permission Sets', desc: 'Permission sets add object, field, app, and tab access on top of a profile.', content });
}

/* ---------- Roles & Hierarchy ---------- */

function flattenRoleTree(roles) {
  const byId = {};
  roles.forEach((r) => { byId[r.id] = r; });
  const children = {};
  const roots = [];
  roles.forEach((r) => {
    if (r.parent_id && byId[r.parent_id]) {
      if (!children[r.parent_id]) children[r.parent_id] = [];
      children[r.parent_id].push(r);
    } else {
      roots.push(r);
    }
  });
  const out = [];
  const seen = new Set();
  function walk(role, depth) {
    if (seen.has(role.id)) return;
    seen.add(role.id);
    out.push({ role, depth });
    (children[role.id] || []).sort((a, b) => a.name.localeCompare(b.name)).forEach((child) => walk(child, depth + 1));
  }
  roots.sort((a, b) => a.name.localeCompare(b.name)).forEach((r) => walk(r, 0));
  roles.forEach((r) => { if (!seen.has(r.id)) walk(r, 0); });
  return out;
}

function descendantRoleIds(roles, roleId) {
  const result = new Set([roleId]);
  let changed = true;
  while (changed) {
    changed = false;
    roles.forEach((r) => {
      if (r.parent_id && result.has(r.parent_id) && !result.has(r.id)) { result.add(r.id); changed = true; }
    });
  }
  return result;
}

function setupRolesView() {
  const data = state.setup.rolesData;
  if (!data) return adminLoadingPage('roles', 'Roles & Hierarchy', 'Build the role tree used for record access and sharing.');
  const roles = data.roles || [];
  const users = data.users || [];
  const selected = roles.find((r) => r.id === state.setup.roleSelectedId) || roles[0] || null;
  const tree = flattenRoleTree(roles);
  const listButtons = tree.map(({ role, depth }) => {
    const active = selected && role.id === selected.id;
    return `<button type="button" class="subject-btn ${active ? 'active' : ''}" data-action="select-role" data-id="${attr(role.id)}" style="padding-left:${12 + depth * 14}px">
      <span class="subject-btn-icon">${icon('users')}</span>
      <span class="subject-btn-text"><strong>${esc(role.name)}</strong><small>${role.user_count} ${role.user_count === 1 ? 'user' : 'users'}</small></span>
    </button>`;
  }).join('');
  const parentOptions = (excludeId) => {
    const blocked = excludeId ? descendantRoleIds(roles, excludeId) : new Set();
    return `<option value="">No parent (top role)</option>` + roles.filter((r) => !blocked.has(r.id)).map((r) =>
      `<option value="${attr(r.id)}">${esc(r.name)}</option>`).join('');
  };
  let main = '<section class="card security-main"><p class="muted">Choose a role to edit.</p></section>';
  if (selected) {
    const parentOptionsHtml = roles.filter((r) => !descendantRoleIds(roles, selected.id).has(r.id)).map((r) =>
      `<option value="${attr(r.id)}" ${selected.parent_id === r.id ? 'selected' : ''}>${esc(r.name)}</option>`).join('');
    main = `<section class="card security-main">
      <form data-form="role" data-role-id="${attr(selected.id)}" autocomplete="off">
        ${adminCardFormError('role-form-error')}
        <div class="form-grid">
          <div class="form-field"><label class="form-label" for="role_name">Role name</label>
            <input class="input" id="role_name" name="name" required maxlength="80" value="${attr(selected.name)}"></div>
          <div class="form-field"><label class="form-label" for="role_parent">Reports to</label>
            <select class="input" id="role_parent" name="parent_id"><option value="">No parent (top role)</option>${parentOptionsHtml}</select></div>
          <div class="form-field span-2"><label class="form-label" for="role_desc">Description</label>
            <input class="input" id="role_desc" name="description" maxlength="500" value="${attr(selected.description || '')}"></div>
        </div>
        <div class="security-foot">
          <p class="help-text">${selected.user_count} active ${selected.user_count === 1 ? 'user has' : 'users have'} this role.</p>
          <div class="row-actions">
            <button type="button" class="btn btn-secondary" data-action="delete-role" data-id="${attr(selected.id)}">${icon('trash')} Delete role</button>
            <button type="submit" class="btn btn-primary">${icon('check')} Save role</button>
          </div>
        </div>
      </form>
      <h2 class="section-title" style="margin-top:20px">Add a role</h2>
      <form data-form="role-create" autocomplete="off" style="margin-top:10px">
        ${adminCardFormError('role-create-error')}
        <div class="form-grid">
          <div class="form-field"><label class="form-label">Role name</label><input class="input" name="name" required maxlength="80" placeholder="e.g. Regional Manager"></div>
          <div class="form-field"><label class="form-label">Reports to</label><select class="input" name="parent_id">${parentOptions(null)}</select></div>
          <div class="form-field span-2"><label class="form-label">Description</label><input class="input" name="description" maxlength="500"></div>
        </div>
        <div style="margin-top:10px"><button type="submit" class="btn btn-primary btn-sm">${icon('plus')} Add role</button></div>
      </form>
    </section>`;
  }
  const userRows = users.map((u) => `
    <tr>
      <td><span class="object-cell-name">${esc(u.name)}</span><span class="object-cell-desc">${esc(u.email)}</span></td>
      <td>${u.active ? '<span class="badge badge-teal">Active</span>' : '<span class="badge badge-gray">Inactive</span>'}</td>
      <td>
        <form data-form="role-assign" data-user-id="${attr(u.id)}" style="display:flex;gap:8px;align-items:center">
          <select class="input" name="role_id" style="max-width:260px">${roles.map((r) => `<option value="${attr(r.id)}" ${r.id === u.role_id ? 'selected' : ''}>${esc(r.name)}</option>`).join('')}</select>
          <button type="submit" class="btn btn-secondary btn-sm">Save</button>
        </form>
      </td>
    </tr>`).join('');
  const content = `<div class="security-layout">
    <aside class="card subject-panel">
      <p class="panel-label">Role hierarchy</p>
      ${listButtons || '<p class="muted">No roles.</p>'}
    </aside>
    ${main}
  </div>
  <section class="card" style="margin-top:18px">
    <h2 class="section-title">User role assignments</h2>
    <p class="section-sub">A user reports through the role selected here.</p>
    <div class="table-wrap"><table class="data-table">
      <thead><tr><th>User</th><th>Status</th><th>Role</th></tr></thead>
      <tbody>${userRows || '<tr><td colspan="3" class="muted">No users.</td></tr>'}</tbody>
    </table></div>
  </section>`;
  return setupPage({ active: 'roles', title: 'Roles & Hierarchy', desc: 'Roles define who reports to whom. The hierarchy grants managers access to records owned by lower roles.', content });
}

/* ---------- Sharing Rules ---------- */

function sharingRuleCondition(rule, roles, selected) {
  if (rule.rule_type === 'owner') {
    const role = (roles || []).find((r) => r.id === rule.criteria);
    return `Owner role: ${role ? role.name : rule.criteria}`;
  }
  return rule.criteria;
}

function setupSharingView() {
  const data = state.setup.sharingData;
  if (!data) return adminLoadingPage('sharing', 'Sharing Rules', 'Set org-wide defaults and share records by owner role or field criteria.');
  const objects = data.objects || [];
  const selected = data.selected;
  if (!selected) return adminLoadingPage('sharing', 'Sharing Rules', 'Set org-wide defaults and share records by owner role or field criteria.');
  const objectOptions = objects.map((obj) =>
    `<option value="${attr(obj.api_name)}" ${obj.api_name === data.objectApi ? 'selected' : ''}>${esc(obj.label)} (${esc(obj.api_name)})</option>`).join('');
  const roleOptions = (data.roles || []).map((r) => `<option value="${attr(r.id)}">${esc(r.name)}</option>`).join('');
  const targetOptions = `<optgroup label="Roles">${(data.roles || []).map((r) => `<option value="role:${attr(r.id)}">${esc(r.name)}</option>`).join('')}</optgroup>
    <optgroup label="Users">${(data.users || []).filter((u) => u.active).map((u) => `<option value="user:${attr(u.id)}">${esc(u.name)} (${esc(u.email)})</option>`).join('')}</optgroup>`;
  const criteriaFields = (selected.fields || []).filter((f) => !['formula', 'autonumber'].includes(f.type));
  const fieldOptions = criteriaFields.map((f) => `<option value="${attr(f.api_name)}">${esc(f.label)} (${esc(f.api_name)})</option>`).join('');
  const rules = data.rules || [];
  const rows = rules.map((rule) => {
    const target = rule.shared_to_role_id
      ? `Role: ${esc(rule.shared_to_role_name || rule.shared_to_role_id)}${rule.include_subordinates ? ' <span class="muted">(with subordinates)</span>' : ' <span class="muted">(role only)</span>'}`
      : `User: ${esc(rule.shared_to_user_name || rule.shared_to_user_id)}`;
    return `<tr>
      <td><span class="object-cell-name">${esc(rule.name)}</span></td>
      <td><span class="badge badge-gray">${rule.rule_type === 'owner' ? 'Owner' : 'Criteria'}</span></td>
      <td><code>${esc(sharingRuleCondition(rule, data.roles, selected))}</code></td>
      <td>${target}</td>
      <td><span class="badge ${rule.access === 'edit' ? 'badge-teal' : 'badge-blue'}">${esc(rule.access)}</span></td>
      <td><button type="button" class="btn btn-secondary btn-sm" data-action="delete-sharing-rule" data-id="${attr(rule.id)}" data-object="${attr(data.objectApi)}">${icon('trash')} Delete</button></td>
    </tr>`;
  }).join('');
  const content = `
    <section class="card" style="margin-bottom:18px">
      <div class="field-object-bar">
        <label for="sharing_object">Object</label>
        <select id="sharing_object" class="input field-object-select" data-sharing-object>${objectOptions}</select>
      </div>
      <form data-form="sharing-defaults" data-object="${attr(selected.api_name)}" autocomplete="off" style="margin-top:12px">
        ${adminCardFormError('sharing-defaults-error')}
        <div class="form-grid">
          <div class="form-field"><label class="form-label" for="sharing_owd">Org-wide default</label>
            <select class="input" id="sharing_owd" name="owd">
              ${Object.entries(OWD_LABELS).map(([value, label]) => `<option value="${value}" ${selected.owd === value ? 'selected' : ''}>${esc(label)}</option>`).join('')}
            </select></div>
          <div class="form-field"><label class="form-label">Role hierarchy</label>
            <label class="checkbox-field" style="padding-top:8px"><input type="checkbox" name="grant_hierarchy" ${selected.grant_hierarchy ? 'checked' : ''}><span>Grant access using hierarchies</span></label></div>
        </div>
        <div style="margin-top:10px"><button type="submit" class="btn btn-primary btn-sm">${icon('check')} Save org-wide default</button></div>
      </form>
    </section>
    <section class="card" style="margin-bottom:18px">
      <h2 class="section-title">Add a sharing rule</h2>
      <form data-form="sharing-rule" data-object="${attr(selected.api_name)}" autocomplete="off" style="margin-top:10px">
        ${adminCardFormError('sharing-rule-error')}
        <div class="form-grid">
          <div class="form-field"><label class="form-label">Rule name</label><input class="input" name="name" required maxlength="80" placeholder="e.g. Share West region accounts"></div>
          <div class="form-field"><label class="form-label">Rule type</label>
            <select class="input" name="rule_type" data-sharing-rule-type>
              <option value="owner">Based on record owner role</option>
              <option value="criteria">Based on field criteria</option>
            </select></div>
          <div class="form-field" data-rule-owner><label class="form-label">Owner role is</label>
            <select class="input" name="owner_role_id">${roleOptions}</select></div>
          <div class="form-field" data-rule-criteria hidden><label class="form-label">Field</label>
            <select class="input" name="criteria_field">${fieldOptions || '<option value="">No fields</option>'}</select></div>
          <div class="form-field" data-rule-criteria hidden><label class="form-label">Operator</label>
            <select class="input" name="criteria_op">
              <option value="=">Equals</option><option value="!=">Not equal</option>
              <option value="CONTAINS">Contains</option><option value="IS_NULL">Is blank</option>
            </select></div>
          <div class="form-field" data-rule-criteria hidden><label class="form-label">Value</label>
            <input class="input" name="criteria_value" maxlength="120" placeholder="Value to compare"></div>
          <div class="form-field"><label class="form-label">Share with</label><select class="input" name="target" required>${targetOptions}</select></div>
          <div class="form-field"><label class="form-label">Access level</label>
            <select class="input" name="access"><option value="read">Read only</option><option value="edit">Read/Write</option></select></div>
          <div class="form-field"><label class="form-label">Role descendants</label>
            <label class="checkbox-field" style="padding-top:8px"><input type="checkbox" name="include_subordinates" checked><span>Include roles below the target role</span></label></div>
        </div>
        <div style="margin-top:10px"><button type="submit" class="btn btn-primary">${icon('share')} Add sharing rule</button></div>
      </form>
    </section>
    <section class="card">
      <h2 class="section-title">Rules for ${esc(selected.label)}</h2>
      <div class="table-wrap"><table class="data-table">
        <thead><tr><th>Rule</th><th>Type</th><th>Condition</th><th>Shared with</th><th>Access</th><th></th></tr></thead>
        <tbody>${rows || '<tr><td colspan="6" class="muted">No sharing rules for this object.</td></tr>'}</tbody>
      </table></div>
    </section>`;
  return setupPage({ active: 'sharing', title: 'Sharing Rules', desc: 'Org-wide defaults set the base record access. Sharing rules open records to more roles or users.', content });
}

/* ---------- Login History ---------- */

function setupLoginHistoryView() {
  const data = state.setup.loginHistoryData;
  if (!data) return adminLoadingPage('login-history', 'Login History', 'Review successful and failed sign-in attempts.');
  const rows = (data.attempts || []).map((a) => `
    <tr>
      <td>${esc(formatDateTime(a.created_at))}</td>
      <td>${a.success ? '<span class="badge badge-teal">Success</span>' : '<span class="badge badge-red">Failed</span>'}</td>
      <td><span class="object-cell-name">${esc(a.identifier || (a.user && a.user.email) || '—')}</span>${a.user && a.user.name ? `<span class="object-cell-desc">${esc(a.user.name)}</span>` : ''}</td>
      <td>${a.failure_reason ? esc(a.failure_reason) : '<span class="muted">—</span>'}</td>
      <td><code>${esc(a.ip_address || '—')}</code></td>
      <td><span class="muted" style="font-size:12.5px">${esc(a.user_agent || '—')}</span></td>
    </tr>`).join('');
  const content = `<section class="card">
    <div class="table-wrap"><table class="data-table">
      <thead><tr><th>When</th><th>Result</th><th>Identifier</th><th>Reason</th><th>IP address</th><th>User agent</th></tr></thead>
      <tbody>${rows || '<tr><td colspan="6" class="muted">No login attempts recorded.</td></tr>'}</tbody>
    </table></div>
  </section>`;
  return setupPage({ active: 'login-history', title: 'Login History', desc: 'The latest 100 sign-in attempts for this tenant, including failed attempts and unknown emails.', content });
}

/* ---------- Effective Permissions ---------- */

function setupEffectivePermissionsView() {
  const holder = state.setup.effectiveData;
  if (!holder) return adminLoadingPage('effective-permissions', 'Effective Permissions', 'See the combined access for one user.');
  const users = holder.users || [];
  const detail = holder.detail;
  const userSelect = `<div class="field-object-bar">
    <label for="effective_user">User</label>
    <select id="effective_user" class="input field-object-select" data-effective-user>
      ${users.map((u) => `<option value="${attr(u.id)}" ${u.id === holder.selectedUserId ? 'selected' : ''}>${esc(u.name)} (${esc(u.email)})</option>`).join('')}
    </select>
  </div>`;
  if (!detail) {
    return setupPage({ active: 'effective-permissions', title: 'Effective Permissions', desc: 'See the combined access for one user.', content: `<section class="card">${userSelect}<p class="muted">Select a user.</p></section>` });
  }
  const apps = (detail.apps || []).map((app) => `
    <div style="border:1px solid var(--line);border-radius:12px;padding:12px;margin-bottom:10px">
      <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
        <strong>${esc(app.label)}</strong>
        <code>${esc(app.api_name)}</code>
        <span class="badge ${app.can_access ? 'badge-teal' : 'badge-gray'}">${app.can_access ? 'App access' : 'No app access'}</span>
        <span class="muted" style="font-size:12.5px">${esc(app.status)}</span>
      </div>
      <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:8px">
        ${(app.tabs || []).map((tab) => `<span class="pill ${tab.visible ? 'pill-green' : 'pill-gray'}" title="${esc(tab.object_api)}">${esc(tab.label)}${tab.visible ? '' : ' (hidden)'}</span>`).join('') || '<span class="muted">No tabs.</span>'}
      </div>
    </div>`).join('');
  const objects = (detail.objects || []).map((obj) => {
    const eff = obj.effective || {};
    const caps = PERM_COLUMNS.filter(([key]) => eff[key]).map(([, label]) => `<span class="pill pill-green">${esc(label)}</span>`).join('') || '<span class="pill pill-gray">No access</span>';
    const readable = (obj.fields || []).filter((f) => f.can_read).length;
    const fieldsRows = (obj.fields || []).map((f) => `
      <tr><td>${esc(f.label)}</td><td><code>${esc(f.api_name)}</code></td><td>${esc(FIELD_TYPE_LABELS[f.type] || f.type)}</td>
      <td>${f.can_read ? '<span class="pill pill-green">Read</span>' : '<span class="pill pill-gray">Hidden</span>'}</td>
      <td>${f.can_edit ? '<span class="pill pill-green">Edit</span>' : '<span class="pill pill-gray">No edit</span>'}</td></tr>`).join('');
    return `<details style="border:1px solid var(--line);border-radius:12px;padding:12px;margin-bottom:10px">
      <summary style="cursor:pointer;display:flex;gap:8px;align-items:center;flex-wrap:wrap">
        <strong>${esc(obj.label)}</strong> <code>${esc(obj.api_name)}</code>
        <span style="display:flex;gap:4px;flex-wrap:wrap">${caps}</span>
        <span class="muted" style="font-size:12.5px">${readable} of ${(obj.fields || []).length} fields readable</span>
      </summary>
      <div class="table-wrap" style="margin-top:10px"><table class="data-table compact">
        <thead><tr><th>Field</th><th>API name</th><th>Type</th><th>Read</th><th>Edit</th></tr></thead>
        <tbody>${fieldsRows}</tbody>
      </table></div>
    </details>`;
  }).join('');
  const content = `<section class="card" style="margin-bottom:18px">
      ${userSelect}
      <div class="modal-summary" style="margin:14px 0 0">
        <span class="badge badge-teal">${esc(detail.profile ? detail.profile.name : 'No profile')}</span>
        <span class="badge badge-blue">${esc(detail.role ? detail.role.name : 'No role')}</span>
        ${(detail.permission_sets || []).map((ps) => `<span class="badge badge-purple">${esc(ps.name)}</span>`).join('')}
        <span class="badge ${detail.login && detail.login.allowed ? 'badge-teal' : 'badge-red'}">${detail.login && detail.login.allowed ? 'Sign-in allowed' : 'Sign-in blocked'}</span>
        <span class="muted" style="font-size:12.5px">Last login: ${detail.login && detail.login.last_login_at ? esc(formatDateTime(detail.login.last_login_at)) : 'Never'}</span>
      </div>
    </section>
    <div class="setup-card-grid" style="grid-template-columns:repeat(auto-fit,minmax(320px,1fr))">
      <section class="card"><h2 class="section-title">Apps and tabs</h2>${apps || '<p class="muted">No apps.</p>'}</section>
      <section class="card"><h2 class="section-title">Access summary</h2>
        <p class="section-sub">Object rights come from the profile plus permission sets. Fields also need object access.</p>
        <div style="margin-top:10px"><strong>${esc(detail.user.name)}</strong><div class="muted">${esc(detail.user.email)}</div></div>
      </section>
    </div>
    <section class="card" style="margin-top:18px">
      <h2 class="section-title">Object and field access</h2>
      <p class="section-sub">Open an object to see field-level results.</p>
      ${objects || '<p class="muted">No objects.</p>'}
    </section>`;
  return setupPage({ active: 'effective-permissions', title: 'Effective Permissions', desc: 'See the combined profile, permission set, role, app, and field access for one user.', content });
}

/* ---------- Security Settings ---------- */

function setupSecuritySettingsView() {
  const data = state.setup.securitySettingsData;
  if (!data) return adminLoadingPage('security-settings', 'Security Settings', 'Check sign-in security and email delivery settings.');
  const rows = [
    ['Status', data.smtp_configured ? '<span class="badge badge-teal">SMTP configured</span>' : '<span class="badge badge-amber">SMTP not configured</span>'],
    ['SMTP host', data.smtp_host ? `<code>${esc(data.smtp_host)}</code>` : '<span class="muted">Not set</span>'],
    ['SMTP port', `<code>${esc(String(data.smtp_port))}</code>${data.smtp_secure ? ' <span class="badge badge-gray">TLS</span>' : ''}`],
    ['From address', data.smtp_from ? `<code>${esc(data.smtp_from)}</code>` : '<span class="muted">Not set</span>'],
    ['Username', data.smtp_username_set ? '<span class="badge badge-teal">Set</span>' : '<span class="muted">Not set</span>'],
    ['Password', data.smtp_password_set ? '<span class="badge badge-teal">Set (hidden)</span>' : '<span class="muted">Not set</span>'],
  ].map(([label, value]) => `<tr><td><strong>${esc(label)}</strong></td><td>${value}</td></tr>`).join('');
  const envList = (data.required_env || []).map((key) => `<code>${esc(key)}</code>`).join(' ');
  const content = `
    <section class="card" style="margin-bottom:18px">
      <h2 class="section-title">Email delivery (SMTP)</h2>
      <p class="section-sub">Server environment variables hold the mail credentials. Passwords are never shown in the browser.</p>
      <div class="table-wrap" style="margin-top:12px"><table class="data-table compact"><tbody>${rows}</tbody></table></div>
      <div class="notice notice-info" style="margin-top:14px">${icon('key')}<span>Set these server environment variables: ${envList}. Restart the server after a change.</span></div>
      <div class="security-foot">
        <p class="help-text">A test message goes to your sign-in email address.</p>
        <button type="button" class="btn btn-primary" data-action="test-email">${icon('share')} Send test email</button>
      </div>
      <div id="smtp-test-result" style="margin-top:12px"></div>
    </section>
    <section class="card">
      <h2 class="section-title">Sign-in policy</h2>
      <p class="section-sub">Profiles can allow or block sign-in. Sessions are revoked when sign-in is turned off for a profile.</p>
      <div style="margin-top:10px"><a class="btn btn-secondary btn-sm" href="#/setup/profiles">Open Profiles</a> <a class="btn btn-secondary btn-sm" href="#/setup/login-history">Open Login History</a></div>
    </section>`;
  return setupPage({ active: 'security-settings', title: 'Security Settings', desc: 'Review mail delivery status and sign-in controls for this tenant.', content });
}

/* ---------- Dialogs: users, objects, fields ---------- */

function openUserEditModal(user) {
  const meta = state.setup.meta;
  if (!meta) return;
  const roles = meta.roles || [];
  const profiles = meta.profiles || [];
  const assigned = new Set((user.permission_sets || []).map((ps) => ps.id));
  const roleOptions = roles.map((r) => `<option value="${attr(r.id)}" ${user.role_id === r.id ? 'selected' : ''}>${esc(r.name)}</option>`).join('');
  const profileOptions = profiles.map((p) => `<option value="${attr(p.id)}" ${user.profile_id === p.id ? 'selected' : ''}>${esc(p.name)}${p.is_admin ? ' (full access)' : ''}</option>`).join('');
  const psChecks = (meta.permission_sets || []).map((ps) => `<label class="checkbox-field">
    <input type="checkbox" name="permission_set_ids" value="${attr(ps.id)}" ${assigned.has(ps.id) ? 'checked' : ''}>
    <span>${esc(ps.name)}</span></label>`).join('');
  openModal({
    type: 'user-edit',
    size: 'md',
    title: 'Edit user',
    subtitle: `${user.email}`,
    body: `<form data-form="user-edit" data-user-id="${attr(user.id)}" autocomplete="off">
      <div id="user-edit-error" class="form-error" hidden></div>
      <div class="form-grid">
        <div class="form-field"><label class="form-label">Full name</label><input class="input" name="name" required maxlength="100" value="${attr(user.name)}"></div>
        <div class="form-field"><label class="form-label">Title</label><input class="input" name="title" maxlength="100" value="${attr(user.title || '')}"></div>
        <div class="form-field"><label class="form-label">Role</label><select class="input" name="role_id">${roleOptions}</select></div>
        <div class="form-field"><label class="form-label">Profile</label><select class="input" name="profile_id">${profileOptions}</select></div>
        <div class="form-field"><span class="form-label">Status</span>
          <label class="checkbox-field" style="padding-top:8px"><input type="checkbox" name="active" ${user.active ? 'checked' : ''}><span>User is active</span></label></div>
        <div class="form-field span-2"><span class="form-label">Permission sets</span>
          <div class="checkbox-grid">${psChecks || '<p class="muted">No permission sets.</p>'}</div></div>
      </div>
      <div class="modal-footer">
        <button type="button" class="btn btn-secondary" data-action="close-modal">Cancel</button>
        <button type="submit" class="btn btn-primary">Save user</button>
      </div>
    </form>`,
  });
}

function openResetPasswordModal(user) {
  openModal({
    type: 'reset-password',
    size: 'sm',
    title: 'Reset password',
    subtitle: user.email,
    body: `<form data-form="reset-password" data-user-id="${attr(user.id)}" autocomplete="off">
      <div id="reset-password-error" class="form-error" hidden></div>
      <div class="notice notice-warn">${icon('alert')}<span>This replaces the password, creates a temporary password, and signs the user out on every device.</span></div>
      <div class="form-field" style="margin-top:12px"><label class="form-label">New password (optional)</label>
        <input class="input" name="password" minlength="6" maxlength="100" placeholder="Leave blank to generate one" autocomplete="new-password"></div>
      <div class="modal-footer">
        <button type="button" class="btn btn-secondary" data-action="close-modal">Cancel</button>
        <button type="submit" class="btn btn-primary">Reset password</button>
      </div>
    </form>`,
  });
}

function showPasswordResult(user, password, generated) {
  openModal({
    type: 'password-result',
    size: 'sm',
    title: 'Temporary password',
    subtitle: user ? `${user.name} (${user.email})` : '',
    body: `<div class="notice notice-info">${icon('key')}<span>Share this password with the user. It is shown only now.</span></div>
      <div style="margin:16px 0;padding:14px;border:1px dashed var(--line-strong);border-radius:12px;background:var(--surface-soft);font-family:var(--mono);font-size:16px;word-break:break-all">${esc(password)}</div>
      <p class="help-text">${generated ? 'Gemnava generated this temporary password.' : 'This is the password you entered.'}</p>
      <div class="modal-footer"><button type="button" class="btn btn-primary" data-action="close-modal">Done</button></div>`,
  });
}

function openEditObjectModal(obj) {
  openModal({
    type: 'object-edit',
    size: 'md',
    title: 'Edit object',
    subtitle: obj.api_name,
    body: `<form data-form="object-edit" data-api="${attr(obj.api_name)}" autocomplete="off">
      <div id="object-edit-error" class="form-error" hidden></div>
      <div class="form-grid">
        <div class="form-field"><label class="form-label">Label</label><input class="input" name="label" required maxlength="80" value="${attr(obj.label)}"></div>
        <div class="form-field"><label class="form-label">Plural label</label><input class="input" name="plural_label" maxlength="80" value="${attr(obj.plural_label)}"></div>
        <div class="form-field"><label class="form-label">Org-wide default</label>
          <select class="input" name="owd">${Object.entries(OWD_LABELS).map(([value, label]) => `<option value="${value}" ${obj.owd === value ? 'selected' : ''}>${esc(label)}</option>`).join('')}</select></div>
        <div class="form-field"><label class="form-label">Role hierarchy</label>
          <label class="checkbox-field" style="padding-top:8px"><input type="checkbox" name="grant_hierarchy" ${obj.grant_hierarchy ? 'checked' : ''}><span>Grant access using hierarchies</span></label></div>
        <div class="form-field span-2"><label class="form-label">Description</label>
          <textarea class="input" name="description" maxlength="1000">${esc(obj.description || '')}</textarea></div>
      </div>
      <div class="modal-footer">
        <button type="button" class="btn btn-secondary" data-action="close-modal">Cancel</button>
        <button type="submit" class="btn btn-primary">Save object</button>
      </div>
    </form>`,
  });
}

function openEditFieldModal(objectApi, fieldId) {
  const data = state.setup.objectsData;
  const obj = data && (data.objects || []).find((o) => o.api_name === objectApi);
  const field = obj && (obj.fields || []).find((f) => f.id === fieldId);
  if (!field) { showToast('Field not found.', 'error'); return; }
  const type = field.type;
  const readonlyType = ['formula', 'autonumber'].includes(type);
  const special = [];
  if (type === 'picklist' || type === 'multipicklist') {
    special.push(`<div class="form-field span-2"><label class="form-label">Picklist values (comma separated)</label>
      <input class="input" name="picklist_values" value="${attr((field.picklist_values || []).join(', '))}"></div>`);
  }
  if (type === 'formula') {
    special.push(`<div class="form-field span-2"><label class="form-label">Formula</label>
      <input class="input" name="formula" value="${attr(field.formula || '')}"></div>`);
  }
  if (type === 'autonumber') {
    special.push(`<div class="form-field span-2"><label class="form-label">Auto number format</label>
      <input class="input" name="auto_format" value="${attr(field.auto_format || '')}"></div>`);
  }
  if (LOOKUP_TYPES.includes(type)) {
    special.push(`<div class="form-field"><label class="form-label">Delete rule</label>
      <select class="input" name="delete_rule">${['restrict', 'cascade', 'set_null'].map((r) => `<option value="${r}" ${field.delete_rule === r ? 'selected' : ''}>${r}</option>`).join('')}</select></div>`);
  }
  openModal({
    type: 'field-edit',
    size: 'md',
    title: `Edit field: ${field.label}`,
    subtitle: `${obj.label} · ${field.api_name}`,
    body: `<form data-form="field-edit" data-object="${attr(objectApi)}" data-field-id="${attr(fieldId)}" autocomplete="off">
      <div id="field-edit-error" class="form-error" hidden></div>
      <div class="form-grid">
        <div class="form-field"><label class="form-label">Label</label><input class="input" name="label" required maxlength="80" value="${attr(field.label)}"></div>
        <div class="form-field"><label class="form-label">Type</label><input class="input" value="${attr(field.type_label || FIELD_TYPE_LABELS[type] || type)}" disabled></div>
        <div class="form-field"><label class="form-label">Options</label>
          <label class="checkbox-field"><input type="checkbox" name="required" ${field.required ? 'checked' : ''} ${readonlyType ? 'disabled' : ''}><span>Required</span></label>
          <label class="checkbox-field"><input type="checkbox" name="unique" ${field.unique ? 'checked' : ''} ${readonlyType ? 'disabled' : ''}><span>Unique</span></label>
          <label class="checkbox-field"><input type="checkbox" name="readonly" ${field.readonly ? 'checked' : ''}><span>Read only</span></label></div>
        <div class="form-field"><label class="form-label">Default value</label><input class="input" name="default_value" value="${attr(field.default_value == null ? '' : field.default_value)}"></div>
        <div class="form-field span-2"><label class="form-label">Description</label><textarea class="input" name="description" maxlength="500">${esc(field.description || '')}</textarea></div>
        ${special.join('')}
      </div>
      <div class="modal-footer">
        <button type="button" class="btn btn-secondary" data-action="close-modal">Cancel</button>
        <button type="submit" class="btn btn-primary">Save field</button>
      </div>
    </form>`,
  });
}

/* ---------- Event handlers ---------- */

function setupFormError(id, message) {
  const el = document.getElementById(id);
  if (el) { el.textContent = message || ''; el.hidden = !message; }
}

async function handleAdminSubmit(form, event) {
  const kind = form.dataset.form;
  const button = event && event.submitter ? event.submitter : form.querySelector('button[type="submit"]');
  const original = button ? button.textContent : '';
  const lock = () => { if (button) { button.disabled = true; button.textContent = 'Working...'; } };
  const unlock = () => { if (button) { button.disabled = false; button.textContent = original; } };
  try {
    if (kind === 'relationship') {
      lock();
      setupFormError('relationship-error', '');
      const payload = {
        source_object_api: form.elements.namedItem('source_object_api').value,
        target_object_api: form.elements.namedItem('target_object_api').value,
        relationship_type: form.elements.namedItem('relationship_type').value,
        label: form.elements.namedItem('label').value,
      };
      const apiName = form.elements.namedItem('api_name').value.trim();
      if (apiName) payload.api_name = apiName;
      if (payload.relationship_type === 'many_to_many') payload.junction_object_api = form.elements.namedItem('junction_object_api').value;
      await api('/api/setup/relationships', { method: 'POST', body: payload });
      const res = await api('/api/setup/relationships');
      state.setup.relationshipsData = res;
      await loadNavObjects();
      state.pendingToast = { message: payload.relationship_type === 'many_to_many' ? 'Many-to-many relationship created.' : 'Relationship created.' };
      renderApp({ route: state.route });
    } else if (kind === 'role-create') {
      lock();
      setupFormError('role-create-error', '');
      const payload = {
        name: form.elements.namedItem('name').value,
        description: form.elements.namedItem('description').value,
        parent_id: form.elements.namedItem('parent_id').value || null,
      };
      const res = await api('/api/setup/roles', { method: 'POST', body: payload });
      state.pendingToast = { message: `Role ${res.role.name} created.` };
      await reloadRoles(res.role.id);
    } else if (kind === 'role') {
      lock();
      setupFormError('role-form-error', '');
      const payload = {
        name: form.elements.namedItem('name').value,
        description: form.elements.namedItem('description').value,
        parent_id: form.elements.namedItem('parent_id').value || null,
      };
      const res = await api(`/api/setup/roles/${encodeURIComponent(form.dataset.roleId)}`, { method: 'PUT', body: payload });
      state.pendingToast = { message: `Role ${res.role.name} saved.` };
      await reloadRoles(res.role.id);
    } else if (kind === 'role-assign') {
      lock();
      const roleId = form.elements.namedItem('role_id').value;
      await api(`/api/setup/users/${encodeURIComponent(form.dataset.userId)}`, { method: 'PATCH', body: { role_id: roleId } });
      state.pendingToast = { message: 'User role updated.' };
      await reloadRoles(state.setup.roleSelectedId);
    } else if (kind === 'profile-create') {
      lock();
      setupFormError('profile-create-error', '');
      const payload = { name: form.elements.namedItem('name').value };
      const cloneFrom = form.elements.namedItem('clone_from_id').value;
      if (cloneFrom) payload.clone_from_id = cloneFrom;
      const res = await api('/api/setup/profiles', { method: 'POST', body: payload });
      state.pendingToast = { message: `Profile ${res.subject.name} created.` };
      await reloadProfiles(res.subject.id);
    } else if (kind === 'profile') {
      lock();
      setupFormError('profile-form-error', '');
      const appPermissions = [];
      form.querySelectorAll('[data-profile-app]').forEach((cb) => {
        appPermissions.push({ app_id: cb.dataset.profileApp, can_access: cb.checked });
      });
      const tabPermissions = [];
      form.querySelectorAll('[data-profile-tab]').forEach((sel) => {
        tabPermissions.push({ app_id: sel.dataset.appId, object_id: sel.dataset.objectId, visibility: sel.value });
      });
      const payload = {
        name: form.elements.namedItem('name').value,
        description: form.elements.namedItem('description').value,
        allow_login: form.elements.namedItem('allow_login').checked,
        app_permissions: appPermissions,
        tab_permissions: tabPermissions,
      };
      const res = await api(`/api/setup/profiles/${encodeURIComponent(form.dataset.profileId)}`, { method: 'PUT', body: payload });
      state.pendingToast = { message: `Profile ${res.subject.name} saved.` };
      await reloadProfiles(res.subject.id);
    } else if (kind === 'ps-create') {
      lock();
      setupFormError('ps-create-error', '');
      const payload = { name: form.elements.namedItem('name').value };
      const cloneFrom = form.elements.namedItem('clone_from_id').value;
      if (cloneFrom) payload.clone_from_id = cloneFrom;
      const res = await api('/api/setup/permission-sets', { method: 'POST', body: payload });
      state.pendingToast = { message: `Permission set ${res.subject.name} created.` };
      await reloadPermissionSets(res.subject.id);
    } else if (kind === 'permission-set') {
      lock();
      setupFormError('ps-form-error', '');
      const appPermissions = [];
      form.querySelectorAll('[data-ps-app]').forEach((cb) => appPermissions.push({ app_id: cb.dataset.psApp, can_access: cb.checked }));
      const tabPermissions = [];
      form.querySelectorAll('[data-ps-tab]:checked').forEach((cb) => {
        tabPermissions.push({ app_id: cb.dataset.appId, object_id: cb.dataset.objectId, visibility: 'DEFAULT_ON' });
      });
      const userIds = [];
      form.querySelectorAll('[data-ps-user]:checked').forEach((cb) => userIds.push(cb.value));
      const payload = {
        name: form.elements.namedItem('name').value,
        description: form.elements.namedItem('description').value,
        app_permissions: appPermissions,
        tab_permissions: tabPermissions,
        user_ids: userIds,
      };
      const res = await api(`/api/setup/permission-sets/${encodeURIComponent(form.dataset.id)}`, { method: 'PUT', body: payload });
      state.pendingToast = { message: `Permission set ${res.subject.name} saved.` };
      await reloadPermissionSets(res.subject.id);
    } else if (kind === 'layout-new') {
      lock();
      const payload = { name: form.elements.namedItem('name').value };
      const cloneFrom = form.elements.namedItem('clone_from').value;
      if (cloneFrom) payload.clone_from = cloneFrom;
      const res = await api(`/api/setup/objects/${encodeURIComponent(form.dataset.object)}/layouts`, { method: 'POST', body: payload });
      state.pendingToast = { message: `Layout ${res.layout.name} created.` };
      await reloadLayoutsForCurrentObject(res.layout.id);
    } else if (kind === 'layout') {
      lock();
      setupFormError('layout-edit-error', '');
      const sections = Array.from(form.querySelectorAll('.layout-section')).map((block) => ({
        label: block.querySelector('.layout-section-label').value || 'Section',
        columns: Number(block.querySelector('.layout-section-columns').value || 2),
        fields: Array.from(block.querySelectorAll('[data-layout-field]:checked')).map((cb) => cb.value),
      }));
      const payload = {
        name: form.elements.namedItem('name').value,
        description: form.elements.namedItem('description').value,
        sections,
      };
      const res = await api(`/api/setup/objects/${encodeURIComponent(form.dataset.object)}/layouts/${encodeURIComponent(form.dataset.layoutId)}`, { method: 'PUT', body: payload });
      state.pendingToast = { message: `Layout ${res.layout.name} saved.` };
      await reloadLayoutsForCurrentObject(res.layout.id);
    } else if (kind === 'layout-assign') {
      lock();
      setupFormError('layout-assign-error', '');
      const layoutId = form.elements.namedItem('layout_id').value;
      const payload = {
        profile_id: form.elements.namedItem('profile_id').value || null,
        record_type_id: form.elements.namedItem('record_type_id').value || null,
      };
      await api(`/api/setup/objects/${encodeURIComponent(form.dataset.object)}/layouts/${encodeURIComponent(layoutId)}/assign`, { method: 'POST', body: payload });
      state.pendingToast = { message: 'Layout assigned.' };
      await reloadLayoutsForCurrentObject();
    } else if (kind === 'sharing-defaults') {
      lock();
      setupFormError('sharing-defaults-error', '');
      const payload = {
        owd: form.elements.namedItem('owd').value,
        grant_hierarchy: form.elements.namedItem('grant_hierarchy').checked,
      };
      await api(`/api/setup/objects/${encodeURIComponent(form.dataset.object)}`, { method: 'PATCH', body: payload });
      const objectsRes = await api('/api/setup/objects');
      state.setup.sharingData.objects = (objectsRes.objects || []).filter((o) => !o.archived);
      await loadSharingForObject(form.dataset.object);
      state.pendingToast = { message: 'Org-wide default saved.' };
      renderApp({ route: state.route });
    } else if (kind === 'sharing-rule') {
      lock();
      setupFormError('sharing-rule-error', '');
      const ruleType = form.elements.namedItem('rule_type').value;
      const payload = { name: form.elements.namedItem('name').value, rule_type: ruleType, access: form.elements.namedItem('access').value };
      if (ruleType === 'owner') {
        payload.criteria = form.elements.namedItem('owner_role_id').value;
      } else {
        const fieldApi = form.elements.namedItem('criteria_field').value;
        const op = form.elements.namedItem('criteria_op').value;
        const rawValue = form.elements.namedItem('criteria_value').value.trim();
        const fieldDef = ((state.setup.sharingData.selected || {}).fields || []).find((f) => f.api_name === fieldApi);
        if (!fieldApi) throw new Error('Choose a field for the criteria.');
        if (op === 'IS_NULL') {
          payload.criteria = `ISBLANK(${fieldApi})`;
        } else if (op === 'CONTAINS') {
          payload.criteria = `CONTAINS(${fieldApi}, '${rawValue.replace(/'/g, '')}')`;
        } else {
          const numeric = ['integer', 'decimal', 'currency', 'percent', 'number'].includes(fieldDef && fieldDef.type);
          let literal;
          if (fieldDef && fieldDef.type === 'checkbox') {
            literal = /^(true|1|yes)$/i.test(rawValue) ? 'TRUE' : 'FALSE';
          } else if (numeric && rawValue !== '' && !Number.isNaN(Number(rawValue))) {
            literal = String(Number(rawValue));
          } else {
            literal = `'${rawValue.replace(/'/g, '')}'`;
          }
          payload.criteria = `${fieldApi} ${op === '!=' ? '!=' : '='} ${literal}`;
        }
      }
      const target = form.elements.namedItem('target').value;
      const [targetType, targetId] = target.split(':');
      if (targetType === 'role') payload.shared_to_role_id = targetId; else payload.shared_to_user_id = targetId;
      payload.include_subordinates = form.elements.namedItem('include_subordinates').checked;
      await api(`/api/setup/objects/${encodeURIComponent(form.dataset.object)}/sharing-rules`, { method: 'POST', body: payload });
      await loadSharingForObject(form.dataset.object);
      state.pendingToast = { message: 'Sharing rule created.' };
      renderApp({ route: state.route });
    } else if (kind === 'user-edit') {
      lock();
      setupFormError('user-edit-error', '');
      const permissionSetIds = Array.from(form.querySelectorAll('[name="permission_set_ids"]:checked')).map((cb) => cb.value);
      const payload = {
        name: form.elements.namedItem('name').value,
        title: form.elements.namedItem('title').value,
        role_id: form.elements.namedItem('role_id').value,
        profile_id: form.elements.namedItem('profile_id').value,
        active: form.elements.namedItem('active').checked,
        permission_set_ids: permissionSetIds,
      };
      const res = await api(`/api/setup/users/${encodeURIComponent(form.dataset.userId)}`, { method: 'PATCH', body: payload });
      closeModal();
      await refreshSetupUsers();
      state.pendingToast = { message: `${res.user.name} updated.` };
      renderApp({ route: state.route });
    } else if (kind === 'reset-password') {
      lock();
      setupFormError('reset-password-error', '');
      const supplied = form.elements.namedItem('password').value;
      const payload = supplied ? { password: supplied } : {};
      const target = (state.setup.usersData || []).find((u) => u.id === form.dataset.userId);
      const res = await api(`/api/setup/users/${encodeURIComponent(form.dataset.userId)}/reset-password`, { method: 'POST', body: payload });
      showPasswordResult(target, res.temporary_password, res.generated);
    } else if (kind === 'object-edit') {
      lock();
      setupFormError('object-edit-error', '');
      const payload = {
        label: form.elements.namedItem('label').value,
        plural_label: form.elements.namedItem('plural_label').value,
        owd: form.elements.namedItem('owd').value,
        grant_hierarchy: form.elements.namedItem('grant_hierarchy').checked,
        description: form.elements.namedItem('description').value,
      };
      const res = await api(`/api/setup/objects/${encodeURIComponent(form.dataset.api)}`, { method: 'PATCH', body: payload });
      closeModal();
      await Promise.all([loadNavObjects(), refreshSetupObjects()]);
      state.pendingToast = { message: `${res.object.label} saved.` };
      renderApp({ route: state.route });
    } else if (kind === 'field-edit') {
      lock();
      setupFormError('field-edit-error', '');
      const type = (() => {
        const obj = (state.setup.objectsData && state.setup.objectsData.objects || []).find((o) => o.api_name === form.dataset.object);
        const f = obj && (obj.fields || []).find((x) => x.id === form.dataset.fieldId);
        return f ? f.type : '';
      })();
      const payload = {
        label: form.elements.namedItem('label').value,
        description: form.elements.namedItem('description').value,
        default_value: form.elements.namedItem('default_value').value,
      };
      ['required', 'unique', 'readonly'].forEach((key) => {
        const input = form.elements.namedItem(key);
        if (input && !input.disabled) payload[key] = input.checked;
      });
      if (type === 'picklist' || type === 'multipicklist') {
        payload.picklist_values = form.elements.namedItem('picklist_values').value.split(',').map((v) => v.trim()).filter(Boolean);
      }
      if (type === 'formula') payload.formula = form.elements.namedItem('formula').value;
      if (type === 'autonumber') payload.auto_format = form.elements.namedItem('auto_format').value;
      if (LOOKUP_TYPES.includes(type)) payload.delete_rule = form.elements.namedItem('delete_rule').value;
      const res = await api(`/api/setup/objects/${encodeURIComponent(form.dataset.object)}/fields/${encodeURIComponent(form.dataset.fieldId)}`, { method: 'PATCH', body: payload });
      await refreshSetupObjects();
      const modal = buildObjectFieldsModal(form.dataset.object);
      state.modal = modal;
      state.pendingToast = { message: `Field ${res.field.label} saved.` };
      renderApp({ route: state.route });
    } else {
      return;
    }
  } catch (err) {
    const errorEl = form.querySelector('.form-error');
    if (errorEl) { errorEl.textContent = err.message || 'Could not save.'; errorEl.hidden = false; }
    else showToast(err.message || 'Could not save.', 'error');
  }
  unlock();
  const modalError = form.querySelector('.form-error');
  if (!modalError || modalError.hidden) { /* success path already rerendered or closed */ }
}

function refreshSharingRuleConditional(form) {
  const type = form.querySelector('[data-sharing-rule-type]');
  if (!type) return;
  form.querySelectorAll('[data-rule-owner]').forEach((el) => { el.hidden = type.value !== 'owner'; });
  form.querySelectorAll('[data-rule-criteria]').forEach((el) => { el.hidden = type.value !== 'criteria'; });
}

const ADMIN_FORM_KINDS = new Set([
  'relationship', 'role-create', 'role', 'role-assign', 'profile-create', 'profile', 'ps-create', 'permission-set',
  'layout-new', 'layout', 'layout-assign', 'sharing-defaults', 'sharing-rule', 'user-edit', 'reset-password',
  'object-edit', 'field-edit',
]);

document.addEventListener('submit', async (event) => {
  const form = event.target;
  const kind = form && form.dataset ? form.dataset.form : '';
  if (!ADMIN_FORM_KINDS.has(kind)) return;
  event.preventDefault();
  await handleAdminSubmit(form, event);
});

document.addEventListener('click', async (event) => {
  const target = event.target.closest('[data-action]');
  if (!target) return;
  const action = target.dataset.action;
  try {
    if (action === 'select-profile') {
      state.setup.profileSelectedId = target.dataset.id;
      renderApp({ route: state.route });
    } else if (action === 'delete-profile') {
      if (!window.confirm('Delete this profile? Users must be reassigned first.')) return;
      await api(`/api/setup/profiles/${encodeURIComponent(target.dataset.id)}`, { method: 'DELETE' });
      state.setup.profileSelectedId = null;
      state.pendingToast = { message: 'Profile deleted.' };
      await reloadProfiles(null);
    } else if (action === 'select-ps') {
      state.setup.psSelectedId = target.dataset.id;
      renderApp({ route: state.route });
    } else if (action === 'delete-ps') {
      if (!window.confirm('Delete this permission set? It is removed from all assigned users.')) return;
      await api(`/api/setup/permission-sets/${encodeURIComponent(target.dataset.id)}`, { method: 'DELETE' });
      state.setup.psSelectedId = null;
      state.pendingToast = { message: 'Permission set deleted.' };
      await reloadPermissionSets(null);
    } else if (action === 'select-role') {
      state.setup.roleSelectedId = target.dataset.id;
      renderApp({ route: state.route });
    } else if (action === 'delete-role') {
      if (!window.confirm('Delete this role?')) return;
      await api(`/api/setup/roles/${encodeURIComponent(target.dataset.id)}`, { method: 'DELETE' });
      state.setup.roleSelectedId = null;
      state.pendingToast = { message: 'Role deleted.' };
      await reloadRoles(null);
    } else if (action === 'delete-relationship') {
      if (!window.confirm('Delete this relationship field? Layouts on the source object are updated.')) return;
      await api(`/api/setup/objects/${encodeURIComponent(target.dataset.object)}/fields/${encodeURIComponent(target.dataset.field)}`, { method: 'DELETE' });
      state.setup.relationshipsData = await api('/api/setup/relationships');
      await refreshSetupObjects().catch(() => null);
      state.pendingToast = { message: 'Relationship deleted.' };
      renderApp({ route: state.route });
    } else if (action === 'edit-layout') {
      state.setup.layoutEditorId = target.dataset.id;
      renderApp({ route: state.route });
    } else if (action === 'cancel-layout-edit') {
      state.setup.layoutEditorId = null;
      renderApp({ route: state.route });
    } else if (action === 'delete-layout') {
      if (!window.confirm('Delete this layout?')) return;
      await api(`/api/setup/objects/${encodeURIComponent(target.dataset.object)}/layouts/${encodeURIComponent(target.dataset.id)}`, { method: 'DELETE' });
      if (state.setup.layoutEditorId === target.dataset.id) state.setup.layoutEditorId = null;
      state.pendingToast = { message: 'Layout deleted.' };
      await reloadLayoutsForCurrentObject();
    } else if (action === 'add-layout-section') {
      const holder = state.setup.layoutsData;
      const host = document.getElementById('layout-sections');
      if (!holder || !host) return;
      const wrapper = document.createElement('div');
      wrapper.innerHTML = layoutSectionEditorHtml(holder.data.fields || [], { label: 'Information', columns: 2, fields: [] });
      host.appendChild(wrapper.firstElementChild);
    } else if (action === 'remove-layout-section') {
      const block = target.closest('.layout-section');
      if (block) block.remove();
    } else if (action === 'delete-sharing-rule') {
      if (!window.confirm('Delete this sharing rule?')) return;
      await api(`/api/setup/objects/${encodeURIComponent(target.dataset.object)}/sharing-rules/${encodeURIComponent(target.dataset.id)}`, { method: 'DELETE' });
      await loadSharingForObject(target.dataset.object);
      state.pendingToast = { message: 'Sharing rule deleted.' };
      renderApp({ route: state.route });
    } else if (action === 'manage-user') {
      const user = (state.setup.usersData || []).find((u) => u.id === target.dataset.id);
      if (user) openUserEditModal(user);
    } else if (action === 'reset-password') {
      const user = (state.setup.usersData || []).find((u) => u.id === target.dataset.id);
      if (user) openResetPasswordModal(user);
    } else if (action === 'edit-object') {
      const obj = (state.setup.objectsData && state.setup.objectsData.objects || []).find((o) => o.api_name === target.dataset.api);
      if (obj) openEditObjectModal(obj);
    } else if (action === 'archive-object' || action === 'restore-object') {
      const archive = action === 'archive-object';
      if (!window.confirm(archive ? 'Archive this object? Its records stay stored but the object is hidden.' : 'Restore this object?')) return;
      await api(`/api/setup/objects/${encodeURIComponent(target.dataset.api)}/${archive ? 'archive' : 'restore'}`, { method: 'POST', body: {} });
      await refreshSetupObjects();
      await loadNavObjects();
      state.pendingToast = { message: archive ? 'Object archived.' : 'Object restored.' };
      renderApp({ route: state.route });
    } else if (action === 'delete-object') {
      if (!window.confirm('Delete this custom object permanently? This cannot be undone.')) return;
      await api(`/api/setup/objects/${encodeURIComponent(target.dataset.api)}`, { method: 'DELETE' });
      await refreshSetupObjects();
      await loadNavObjects();
      state.pendingToast = { message: 'Object deleted.' };
      renderApp({ route: state.route });
    } else if (action === 'edit-field') {
      openEditFieldModal(target.dataset.object, target.dataset.id);
    } else if (action === 'delete-field') {
      if (!window.confirm('Delete this field? Its data and permissions are removed.')) return;
      await api(`/api/setup/objects/${encodeURIComponent(target.dataset.object)}/fields/${encodeURIComponent(target.dataset.id)}`, { method: 'DELETE' });
      await refreshSetupObjects();
      const modal = buildObjectFieldsModal(target.dataset.object);
      state.modal = modal;
      state.pendingToast = { message: 'Field deleted.' };
      renderApp({ route: state.route });
    } else if (action === 'test-email') {
      const button = target;
      const resultHost = document.getElementById('smtp-test-result');
      button.disabled = true;
      try {
        const res = await api('/api/setup/security/test-email', { method: 'POST', body: {} });
        if (resultHost) resultHost.innerHTML = `<div class="notice notice-info">${icon('check')}<span>${esc(res.message || 'Test email sent.')}</span></div>`;
        showToast(res.message || 'Test email sent.');
      } catch (err) {
        if (resultHost) resultHost.innerHTML = `<div class="notice notice-warn">${icon('alert')}<span>${esc(err.message || 'Could not send test email.')}</span></div>`;
        showToast(err.message || 'Could not send test email.', 'error');
      } finally {
        button.disabled = false;
      }
    }
  } catch (err) {
    showToast(err.message || 'Request failed.', 'error');
  }
});

document.addEventListener('change', async (event) => {
  const target = event.target;
  if (target.matches('[data-layouts-object]')) {
    state.setup.layoutsObjectApi = target.value;
    state.setup.layoutEditorId = null;
    if (!state.setup.layoutsData) return;
    try {
      await loadLayoutsObject(target.value, null);
      renderApp({ route: state.route });
    } catch (err) {
      showToast(err.message || 'Could not load layouts.', 'error');
    }
  } else if (target.matches('[data-sharing-object]')) {
    try {
      await loadSharingForObject(target.value);
      renderApp({ route: state.route });
    } catch (err) {
      showToast(err.message || 'Could not load sharing rules.', 'error');
    }
  } else if (target.matches('[data-sharing-rule-type]')) {
    const form = target.closest('form');
    if (form) refreshSharingRuleConditional(form);
  } else if (target.matches('[data-effective-user]')) {
    try {
      await loadEffectivePermissions(target.value);
    } catch (err) {
      showToast(err.message || 'Could not load effective permissions.', 'error');
    }
  } else if (target.matches('[data-field-filter]')) {
    const filter = target.value;
    const scope = target.closest('.modal-card') || document;
    scope.querySelectorAll('[data-field-row]').forEach((row) => {
      const field = row.dataset;
      let show = true;
      if (filter === 'standard') show = field.system !== '1';
      else if (filter === 'custom') show = field.custom === '1';
      else if (filter === 'readonly') show = field.readonly === '1' || field.system === '1';
      else if (filter === 'editable') show = field.readonly !== '1' && field.system !== '1';
      row.hidden = !show;
    });
  }
});
