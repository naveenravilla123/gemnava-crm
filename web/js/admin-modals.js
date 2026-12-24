/* Gemnava CRM — Setup dialogs: objects, fields, users, and permission sets. */

function syncFieldConditional(selectEl) {
  if (!selectEl || selectEl.name !== 'type') return;
  const form = selectEl.closest('form');
  if (!form) return;
  const type = selectEl.value;
  form.querySelectorAll('[data-show-for]').forEach((el) => {
    el.hidden = el.dataset.showFor !== type;
  });
  if (form.id === 'field-form') {
    const unique = form.querySelector('[name="unique"]');
    if (unique) {
      const blocked = ['textarea', 'checkbox', 'multipicklist', 'formula', 'autonumber'].includes(type);
      if (blocked) { unique.checked = false; unique.disabled = true; } else { unique.disabled = false; }
    }
  }
}

/* ---------- Object Manager dialogs ---------- */

function buildObjectFieldsModal(apiName) {
  const data = state.setup.objectsData;
  const obj = data && data.objects.find((item) => item.api_name === apiName);
  if (!obj) return null;
  const rows = obj.fields.map((field) => {
    const isCustom = field.api_name.endsWith('__c') && !field.is_system;
    return `
    <tr data-field-row data-system="${field.is_system ? '1' : '0'}" data-readonly="${field.readonly ? '1' : '0'}" data-custom="${isCustom ? '1' : '0'}">
      <td><span class="object-cell-name">${esc(field.label)}</span>${field.is_system ? ' <span class="badge badge-gray">System</span>' : ''}${field.readonly && !field.is_system ? ' <span class="badge badge-gray">Read-only</span>' : ''}</td>
      <td><code>${esc(field.api_name)}</code></td>
      <td>${esc(field.type_label || FIELD_TYPE_LABELS[field.type] || field.type)}</td>
      <td>${field.required ? '<span class="pill pill-blue">Required</span>' : '<span class="muted">—</span>'}</td>
      <td>${field.unique ? '<span class="pill pill-amber">Unique</span>' : '<span class="muted">—</span>'}</td>
      <td>${field.reference_to ? `<code>${esc(field.reference_to)}</code>` : '<span class="muted">—</span>'}</td>
      <td>${field.is_system ? '<span class="muted">Locked</span>' : `<div class="row-actions">
        <button type="button" class="btn btn-secondary btn-sm" data-action="edit-field" data-object="${attr(obj.api_name)}" data-id="${attr(field.id)}">Edit</button>
        <button type="button" class="btn btn-secondary btn-sm" data-action="delete-field" data-object="${attr(obj.api_name)}" data-id="${attr(field.id)}">Delete</button>
      </div>`}</td>
    </tr>`;
  }).join('');
  return {
    type: 'object-fields',
    size: 'lg',
    title: `${obj.label} fields`,
    subtitle: `${obj.api_name} · ${obj.fields.length} ${obj.fields.length === 1 ? 'field' : 'fields'}`,
    body: `<div class="modal-summary">
        <span class="badge ${obj.kind === 'custom' ? 'badge-purple' : 'badge-teal'}">${obj.kind === 'custom' ? 'Custom object' : 'Standard object'}</span>
        <span class="badge badge-gray">${esc(OWD_LABELS[obj.owd] || obj.owd)}</span>
        <p>${esc(obj.description || 'No description.')}</p>
      </div>
      <div class="field-object-bar">
        <label for="field_filter">Show</label>
        <select id="field_filter" class="input field-object-select" data-field-filter>
          <option value="all">All fields</option>
          <option value="standard">Standard fields</option>
          <option value="custom">Custom fields</option>
          <option value="readonly">Read-only / System</option>
          <option value="editable">Editable</option>
        </select>
      </div>
      <div class="table-wrap">
        <table class="data-table compact">
          <thead><tr><th>Field</th><th>API name</th><th>Type</th><th>Required</th><th>Unique</th><th>Related to</th><th></th></tr></thead>
          <tbody>${rows}</tbody>
        </table>
      </div>
      <div class="modal-footer">
        <button type="button" class="btn btn-secondary" data-action="close-modal">Close</button>
        <button type="button" class="btn btn-primary" data-action="new-field" data-object="${attr(obj.api_name)}">${icon('plus')} Add custom field</button>
      </div>`,
  };
}

function openObjectFieldsModal(apiName) {
  const modal = buildObjectFieldsModal(apiName);
  if (!modal) { showToast('Object not found.', 'error'); return; }
  state.modal = modal;
  renderApp({ route: state.route });
}

function openNewObjectModal() {
  openModal({
    type: 'new-object',
    title: 'New custom object',
    subtitle: 'Gemnava creates a Name field and full access for System Administrators.',
    body: `<form id="object-form" data-form="object" autocomplete="off">
      <div id="object-form-error" class="form-error" hidden></div>
      <div class="form-grid">
        <div class="form-field">
          <label class="form-label" for="obj_label">Label <span class="req">*</span></label>
          <input class="input" id="obj_label" name="label" data-auto-label required maxlength="80" placeholder="e.g. Service Contract">
        </div>
        <div class="form-field">
          <label class="form-label" for="obj_plural">Plural label</label>
          <input class="input" id="obj_plural" name="plural_label" maxlength="80" placeholder="e.g. Service Contracts">
          <p class="help-text">Leave blank to add "s" to the label.</p>
        </div>
        <div class="form-field span-2">
          <label class="form-label" for="obj_api">API name <span class="req">*</span></label>
          <input class="input" id="obj_api" name="api_name" data-auto-api required maxlength="60" placeholder="Service_Contract__c">
          <p class="help-text">Ends with __c. Letters, numbers, and underscores only. It is generated from the label until you edit it.</p>
        </div>
        <div class="form-field">
          <label class="form-label" for="obj_name_type">Record name type</label>
          <select class="input" id="obj_name_type" name="name_field_type">
            <option value="text">Text name</option>
            <option value="autonumber">Auto number</option>
          </select>
          <p class="help-text">Auto number generates a unique record name on save, e.g. AMC-0001.</p>
        </div>
        <div class="form-field">
          <label class="form-label" for="obj_auto_format">Auto number format</label>
          <input class="input" id="obj_auto_format" name="auto_number_format" placeholder="AMC-{0000}">
          <p class="help-text">Only used for auto-number names. Use zeros for the number width.</p>
        </div>
        <div class="form-field">
          <label class="form-label" for="obj_owd">Record access (org-wide default)</label>
          <select class="input" id="obj_owd" name="owd">
            <option value="private">Private</option>
            <option value="read">Public Read Only</option>
            <option value="edit">Public Read/Write</option>
          </select>
          <p class="help-text">Private means only the owner (plus shares and hierarchy) can open a record.</p>
        </div>
        <div class="form-field">
          <span class="form-label">Hierarchy</span>
          <label class="checkbox-field" for="obj_hierarchy">
            <input type="checkbox" id="obj_hierarchy" name="grant_hierarchy" checked>
            <span>Grant access using hierarchies</span>
          </label>
          <p class="help-text">Managers can access records owned by people below them in the role tree.</p>
        </div>
        <div class="form-field span-2">
          <label class="form-label" for="obj_desc">Description</label>
          <textarea class="input" id="obj_desc" name="description" maxlength="1000" placeholder="What does this object store?"></textarea>
        </div>
      </div>
      <div class="modal-footer">
        <button type="button" class="btn btn-secondary" data-action="close-modal">Cancel</button>
        <button type="submit" class="btn btn-primary">Create object</button>
      </div>
    </form>`,
  });
}

async function handleObjectSubmit(form) {
  const errorEl = document.getElementById('object-form-error');
  const button = form.querySelector('button[type="submit"]');
  const original = button.textContent;
  if (errorEl) { errorEl.hidden = true; errorEl.textContent = ''; }
  button.disabled = true;
  button.textContent = 'Creating...';
  try {
    const res = await api('/api/setup/objects', {
      method: 'POST',
      body: {
        label: form.elements.namedItem('label').value,
        plural_label: form.elements.namedItem('plural_label').value,
        api_name: form.elements.namedItem('api_name').value,
        description: form.elements.namedItem('description').value,
        owd: form.elements.namedItem('owd').value,
        grant_hierarchy: form.elements.namedItem('grant_hierarchy').checked,
        name_field_type: form.elements.namedItem('name_field_type').value,
        auto_number_format: form.elements.namedItem('auto_number_format').value,
      },
    });
    closeModal();
    try {
      await loadNavObjects();
      await refreshSetupObjects();
      state.pendingToast = { message: `Object ${res.object.label} created.` };
      renderApp({ route: state.route });
    } catch (refreshErr) {
      state.pendingToast = { message: 'Object created, but the list could not refresh.' };
      await route();
    }
  } catch (err) {
    if (errorEl) { errorEl.textContent = err.message || 'Could not create the object.'; errorEl.hidden = false; }
    button.disabled = false;
    button.textContent = original;
  }
}

function openNewFieldModal(preselectedApi, fromFields) {
  const data = state.setup.objectsData;
  if (!data) return;
  const objects = data.lookup_targets || [];
  const preselected = preselectedApi || (objects[0] && objects[0].api_name) || '';
  const objectOptions = objects.map((obj) =>
    `<option value="${attr(obj.api_name)}" ${obj.api_name === preselected ? 'selected' : ''}>${esc(obj.label)} (${esc(obj.api_name)})</option>`).join('');
  const typeOptions = FIELD_TYPE_OPTIONS.map(([value, label]) => `<option value="${value}">${esc(label)}</option>`).join('');
  const lookupOptions = objects.map((obj) =>
    `<option value="${attr(obj.api_name)}">${esc(obj.label)} (${esc(obj.api_name)})</option>`).join('');

  state.modal = {
    type: 'new-field',
    size: 'lg',
    title: 'New custom field',
    subtitle: 'Add a field to a standard or custom object.',
    returnToFields: !!fromFields,
    body: `<form id="field-form" data-form="field" autocomplete="off">
      <div id="field-form-error" class="form-error" hidden></div>
      <div class="form-grid">
        <div class="form-field span-2">
          <label class="form-label" for="fld_object">Object <span class="req">*</span></label>
          <select class="input" id="fld_object" name="object_api" required>${objectOptions}</select>
        </div>
        <div class="form-field">
          <label class="form-label" for="fld_label">Label <span class="req">*</span></label>
          <input class="input" id="fld_label" name="label" data-auto-label required maxlength="80" placeholder="e.g. Renewal Date">
        </div>
        <div class="form-field">
          <label class="form-label" for="fld_api">API name <span class="req">*</span></label>
          <input class="input" id="fld_api" name="api_name" data-auto-api required maxlength="60" placeholder="Renewal_Date__c">
          <p class="help-text">Ends with __c. Generated from the label until you edit it.</p>
        </div>
        <div class="form-field">
          <label class="form-label" for="fld_type">Field type</label>
          <select class="input" id="fld_type" name="type">${typeOptions}</select>
        </div>
        <div class="form-field">
          <span class="form-label">Options</span>
          <div style="display:flex;gap:8px;flex-wrap:wrap">
            <label class="checkbox-field" for="fld_required" style="flex:1"><input type="checkbox" id="fld_required" name="required"><span>Required</span></label>
            <label class="checkbox-field" for="fld_unique" style="flex:1"><input type="checkbox" id="fld_unique" name="unique"><span>Unique</span></label>
          </div>
        </div>
        <div class="form-field span-2 field-conditional" data-show-for="picklist" hidden>
          <label class="form-label" for="fld_picklist">Picklist values <span class="req">*</span></label>
          <input class="input" id="fld_picklist" name="picklist_values" placeholder="Planning, In Progress, On Hold, Completed">
          <p class="help-text">Separate values with commas.</p>
        </div>
        <div class="form-field span-2 field-conditional" data-show-for="multipicklist" hidden>
          <label class="form-label" for="fld_picklist_multi">Picklist values <span class="req">*</span></label>
          <input class="input" id="fld_picklist_multi" name="picklist_values_multi" placeholder="Email, Phone, SMS">
          <p class="help-text">Separate values with commas.</p>
        </div>
        <div class="form-field span-2 field-conditional" data-show-for="lookup" hidden>
          <label class="form-label" for="fld_lookup">Related object <span class="req">*</span></label>
          <select class="input" id="fld_lookup" name="reference_to">${lookupOptions}</select>
          <p class="help-text">The lookup field stores a record from this object. Only same-business records are allowed.</p>
        </div>
        <div class="form-field span-2 field-conditional" data-show-for="master_detail" hidden>
          <label class="form-label" for="fld_md_lookup">Related object <span class="req">*</span></label>
          <select class="input" id="fld_md_lookup" name="reference_to_md">${lookupOptions}</select>
          <p class="help-text">Master-detail records are owned by their parent and are removed when the parent is removed.</p>
        </div>
        <div class="form-field span-2 field-conditional" data-show-for="one_to_one" hidden>
          <label class="form-label" for="fld_o2o_lookup">Related object <span class="req">*</span></label>
          <select class="input" id="fld_o2o_lookup" name="reference_to_o2o">${lookupOptions}</select>
          <p class="help-text">Each record can link to one record on the other object.</p>
        </div>
        <div class="form-field span-2 field-conditional" data-show-for="formula" hidden>
          <label class="form-label" for="fld_formula">Formula <span class="req">*</span></label>
          <input class="input mono" id="fld_formula" name="formula" placeholder="IF(Status = 'Active', 30, 0)">
          <p class="help-text">Use field API names, IF, AND, OR, NOT, ISBLANK, TODAY, NOW. Formulas run on the server and are read-only.</p>
        </div>
        <div class="form-field span-2 field-conditional" data-show-for="autonumber" hidden>
          <label class="form-label" for="fld_auto_format">Auto number format <span class="req">*</span></label>
          <input class="input" id="fld_auto_format" name="auto_format" placeholder="TICKET-{0000}">
          <p class="help-text">Generated once per record on create.</p>
        </div>
      </div>
      <div class="modal-footer">
        <button type="button" class="btn btn-secondary" data-action="close-modal">Cancel</button>
        <button type="submit" class="btn btn-primary">Create field</button>
      </div>
    </form>`,
  };
  renderModal();
}

async function handleFieldSubmit(form) {
  const fromFields = !!(state.modal && state.modal.returnToFields);
  const errorEl = document.getElementById('field-form-error');
  const button = form.querySelector('button[type="submit"]');
  const original = button.textContent;
  const objectApi = form.elements.namedItem('object_api').value;
  const type = form.elements.namedItem('type').value;
  const payload = {
    label: form.elements.namedItem('label').value,
    api_name: form.elements.namedItem('api_name').value,
    type,
    required: form.elements.namedItem('required').checked,
    unique: form.elements.namedItem('unique').checked,
  };
  if (type === 'picklist') {
    payload.picklist_values = String(form.elements.namedItem('picklist_values').value || '')
      .split(',').map((value) => value.trim()).filter(Boolean);
  }
  if (type === 'lookup') {
    payload.reference_to = form.elements.namedItem('reference_to').value;
  }
  if (errorEl) { errorEl.hidden = true; errorEl.textContent = ''; }
  button.disabled = true;
  button.textContent = 'Creating...';
  try {
    if (type === 'multipicklist') {
      payload.picklist_values = String(form.elements.namedItem('picklist_values_multi').value || '')
        .split(',').map((value) => value.trim()).filter(Boolean);
    }
    if (type === 'lookup' || type === 'master_detail' || type === 'one_to_one') {
      const inputName = type === 'lookup' ? 'reference_to' : (type === 'master_detail' ? 'reference_to_md' : 'reference_to_o2o');
      payload.reference_to = form.elements.namedItem(inputName).value;
    }
    if (type === 'formula') payload.formula = form.elements.namedItem('formula').value;
    if (type === 'autonumber') payload.auto_format = form.elements.namedItem('auto_format').value;
    const res = await api(`/api/setup/objects/${encodeURIComponent(objectApi)}/fields`, { method: 'POST', body: payload });
    const toast = { message: `Field ${res.field.label} added.` };
    try {
      await refreshSetupObjects();
    } catch (refreshErr) {
      closeModal();
      state.pendingToast = toast;
      await route();
      return;
    }
    if (fromFields) {
      const modal = buildObjectFieldsModal(objectApi);
      if (modal) {
        state.modal = modal;
        state.pendingToast = toast;
        renderApp({ route: state.route });
        return;
      }
    }
    closeModal();
    state.pendingToast = toast;
    renderApp({ route: state.route });
  } catch (err) {
    if (errorEl) { errorEl.textContent = err.message || 'Could not create the field.'; errorEl.hidden = false; }
    button.disabled = false;
    button.textContent = original;
  }
}

/* ---------- User dialogs ---------- */

function openNewUserModal() {
  const meta = state.setup.meta;
  if (!meta) return;
  const defaultRole = meta.roles.find((role) => role.name === 'Sales Representative') || meta.roles[0];
  const defaultProfile = meta.profiles.find((profile) => profile.name === 'Sales User')
    || meta.profiles.find((profile) => !profile.is_admin) || meta.profiles[0];
  const roleOptions = meta.roles.map((role) =>
    `<option value="${attr(role.id)}" ${defaultRole && role.id === defaultRole.id ? 'selected' : ''}>${esc(role.name)}</option>`).join('');
  const profileOptions = meta.profiles.map((profile) =>
    `<option value="${attr(profile.id)}" ${defaultProfile && profile.id === defaultProfile.id ? 'selected' : ''}>${esc(profile.name)}</option>`).join('');
  const psHtml = meta.permission_sets.map((ps) =>
    `<label class="checkbox-field" for="ups_${attr(ps.id)}"><input type="checkbox" id="ups_${attr(ps.id)}" name="permission_set_ids" value="${attr(ps.id)}"><span>${esc(ps.name)}</span></label>`).join('');

  openModal({
    type: 'new-user',
    size: 'lg',
    title: 'New user',
    subtitle: 'Give this person a role, a profile, and optional permission sets.',
    body: `<form id="user-form" data-form="user" autocomplete="off">
      <div id="user-form-error" class="form-error" hidden></div>
      <div class="form-grid">
        <div class="form-field">
          <label class="form-label" for="usr_name">Full name <span class="req">*</span></label>
          <input class="input" id="usr_name" name="name" required maxlength="100" placeholder="e.g. Sam Rivera">
        </div>
        <div class="form-field">
          <label class="form-label" for="usr_email">Email <span class="req">*</span></label>
          <input class="input" id="usr_email" name="email" type="email" required placeholder="sam@gemnava.demo" autocomplete="off">
        </div>
        <div class="form-field span-2">
          <label class="form-label" for="usr_password">Temporary password <span class="req">*</span></label>
          <input class="input" id="usr_password" name="password" type="text" required minlength="6" placeholder="At least 6 characters" autocomplete="new-password">
          <p class="help-text">Share this password with the user. The demo has no password reset flow.</p>
        </div>
        <div class="form-field">
          <label class="form-label" for="usr_role">Role</label>
          <select class="input" id="usr_role" name="role_id">${roleOptions}</select>
        </div>
        <div class="form-field">
          <label class="form-label" for="usr_profile">Profile</label>
          <select class="input" id="usr_profile" name="profile_id">${profileOptions}</select>
        </div>
        <div class="form-field span-2">
          <span class="form-label">Permission sets</span>
          <div class="checkbox-grid">${psHtml || '<p class="muted">No permission sets exist yet.</p>'}</div>
          <p class="help-text">Permission sets add rights on top of the profile.</p>
        </div>
      </div>
      <div class="modal-footer">
        <button type="button" class="btn btn-secondary" data-action="close-modal">Cancel</button>
        <button type="submit" class="btn btn-primary">Create user</button>
      </div>
    </form>`,
  });
}

async function handleUserSubmit(form) {
  const errorEl = document.getElementById('user-form-error');
  const button = form.querySelector('button[type="submit"]');
  const original = button.textContent;
  const permissionSetIds = Array.from(form.querySelectorAll('[name="permission_set_ids"]:checked')).map((cb) => cb.value);
  if (errorEl) { errorEl.hidden = true; errorEl.textContent = ''; }
  button.disabled = true;
  button.textContent = 'Creating...';
  try {
    const res = await api('/api/setup/users', {
      method: 'POST',
      body: {
        name: form.elements.namedItem('name').value,
        email: form.elements.namedItem('email').value,
        password: form.elements.namedItem('password').value,
        role_id: form.elements.namedItem('role_id').value,
        profile_id: form.elements.namedItem('profile_id').value,
        permission_set_ids: permissionSetIds,
      },
    });
    closeModal();
    try {
      await refreshSetupUsers();
      state.pendingToast = { message: `${res.user.name} can now sign in.` };
      renderApp({ route: state.route });
    } catch (refreshErr) {
      state.pendingToast = { message: 'User created, but the list could not refresh.' };
      await route();
    }
  } catch (err) {
    if (errorEl) { errorEl.textContent = err.message || 'Could not create the user.'; errorEl.hidden = false; }
    button.disabled = false;
    button.textContent = original;
  }
}

function openUserAccessModal(user) {
  const meta = state.setup.meta;
  if (!meta) return;
  const current = new Set((user.permission_sets || []).map((ps) => ps.id));
  const psHtml = meta.permission_sets.map((ps) =>
    `<label class="checkbox-field" for="uaps_${attr(ps.id)}"><input type="checkbox" id="uaps_${attr(ps.id)}" name="permission_set_ids" value="${attr(ps.id)}" ${current.has(ps.id) ? 'checked' : ''}><span>${esc(ps.name)}</span></label>`).join('');
  openModal({
    type: 'user-access',
    size: 'md',
    title: 'Edit permission sets',
    subtitle: `${user.email} · ${user.profile.name}`,
    body: `<form id="user-access-form" data-form="user-access" data-user-id="${attr(user.id)}" autocomplete="off">
      <div id="user-access-error" class="form-error" hidden></div>
      <div class="notice notice-info" style="margin-top:0;margin-bottom:16px">${icon('key')}<span>Adding a permission set gives ${esc(user.name)} extra rights on top of their profile. Their role and profile stay the same.</span></div>
      <div class="form-field">
        <span class="form-label">Permission sets for ${esc(user.name)}</span>
        <div class="checkbox-grid">${psHtml || '<p class="muted">No permission sets exist yet.</p>'}</div>
      </div>
      <div class="modal-footer">
        <button type="button" class="btn btn-secondary" data-action="close-modal">Cancel</button>
        <button type="submit" class="btn btn-primary">Save access</button>
      </div>
    </form>`,
  });
}

async function handleUserAccessSubmit(form) {
  const userId = form.dataset.userId;
  const errorEl = document.getElementById('user-access-error');
  const button = form.querySelector('button[type="submit"]');
  const original = button.textContent;
  const permissionSetIds = Array.from(form.querySelectorAll('[name="permission_set_ids"]:checked')).map((cb) => cb.value);
  if (errorEl) { errorEl.hidden = true; errorEl.textContent = ''; }
  button.disabled = true;
  button.textContent = 'Saving...';
  try {
    await api(`/api/setup/users/${encodeURIComponent(userId)}/permission-sets`, {
      method: 'PUT', body: { permission_set_ids: permissionSetIds },
    });
    closeModal();
    try {
      await refreshSetupUsers();
      state.pendingToast = { message: 'Permission sets updated.' };
      renderApp({ route: state.route });
    } catch (refreshErr) {
      state.pendingToast = { message: 'Access saved, but the list could not refresh.' };
      await route();
    }
  } catch (err) {
    if (errorEl) { errorEl.textContent = err.message || 'Could not update permission sets.'; errorEl.hidden = false; }
    button.disabled = false;
    button.textContent = original;
  }
}
