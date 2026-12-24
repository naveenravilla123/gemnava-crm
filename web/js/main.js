/* Gemnava CRM — event wiring and application start. */

function setSidebar(open) {
  state.ui.sidebarOpen = !!open;
  const shell = document.querySelector('.app-shell');
  if (shell) shell.classList.toggle('sidebar-open', !!open);
}

document.addEventListener('submit', async (event) => {
  const form = event.target;
  const kind = (form && form.dataset && form.dataset.form) || '';
  if (!kind) return;
  event.preventDefault();
  if (kind === 'login') await handleLogin(form);
  else if (kind === 'record') await handleRecordSubmit(form);
  else if (kind === 'share') await handleShareSubmit(form);
  else if (kind === 'object') await handleObjectSubmit(form);
  else if (kind === 'field') await handleFieldSubmit(form);
  else if (kind === 'user') await handleUserSubmit(form);
  else if (kind === 'user-access') await handleUserAccessSubmit(form);
  else if (kind === 'action') await handleActionSubmit(form, event.submitter);
  else if (kind === 'app') await handleAppSubmit(form);
  else if (kind === 'import') await handleImportSubmit(form, event.submitter);
  else if (kind === 'view') await handleViewSubmit(form);
  else if (kind === 'package-export') await handlePackageExport(form);
  else if (kind === 'package-apply') await handlePackageApply(form, event.submitter);
});

document.addEventListener('click', async (event) => {
  const demo = event.target.closest('[data-action="demo-login"]');
  if (demo) {
    const form = document.getElementById('login-form');
    if (!form) return;
    form.elements.namedItem('email').value = demo.dataset.email;
    form.elements.namedItem('password').value = 'gemnava';
    document.querySelectorAll('.demo-account').forEach((button) => button.classList.toggle('selected', button === demo));
    const errorEl = document.getElementById('login-error');
    if (errorEl) { errorEl.hidden = true; errorEl.textContent = ''; }
    form.elements.namedItem('password').focus();
    return;
  }

  const target = event.target.closest('[data-action]');
  if (!target) {
    const row = event.target.closest('[data-href]');
    if (row && !event.target.closest('a,button,input,select,textarea,label')) {
      location.hash = row.dataset.href;
    }
    return;
  }

  const action = target.dataset.action;
  if (action === 'modal-backdrop') {
    if (event.target === target) closeModal();
  } else if (action === 'close-modal') {
    closeModal();
  } else if (action === 'sidebar-open') {
    setSidebar(true);
  } else if (action === 'close-sidebar') {
    setSidebar(false);
  } else if (action === 'logout') {
    await logout();
  } else if (action === 'retry-route') {
    await route();
  } else if (action === 'new-record') {
    const data = state.list && state.list.data;
    if (data) openRecordModal('create', data.object, null, data.lookup_options || {});
  } else if (action === 'edit-record') {
    const data = state.detail && state.detail.data;
    if (data) openRecordModal('edit', data.object, data.record, data.lookup_options || {});
  } else if (action === 'delete-record') {
    openDeleteModal();
  } else if (action === 'confirm-delete') {
    await confirmDelete(target);
  } else if (action === 'remove-share') {
    await removeShare(target.dataset.userId);
  } else if (action === 'new-object') {
    openNewObjectModal();
  } else if (action === 'open-object-fields') {
    openObjectFieldsModal(target.dataset.api);
  } else if (action === 'new-field') {
    openNewFieldModal(target.dataset.object || '', true);
  } else if (action === 'new-user') {
    openNewUserModal();
  } else if (action === 'edit-user') {
    const meta = state.setup.usersData || [];
    const user = meta.find((item) => item.id === target.dataset.id);
    if (user) openUserAccessModal(user);
  } else if (action === 'select-subject') {
    await selectSubject(target.dataset.type, target.dataset.id);
  } else if (action === 'security-tab') {
    state.setup.security.tab = target.dataset.tab;
    updateSecurityMain();
  } else if (action === 'save-object-perms') {
    await saveObjectPermissions(target);
  } else if (action === 'save-field-perms') {
    await saveFieldPermissions(target);
  } else if (action === 'record-action') {
    await runRecordAction(target.dataset.key);
  } else if (action === 'c360-tab') {
    if (state.c360) { state.c360.tab = target.dataset.tab; rerenderC360(); }
  } else if (action === 'export-csv') {
    await exportRecordsCsv();
  } else if (action === 'import-records') {
    openImportModal(target.dataset.object || '');
  } else if (action === 'save-view') {
    openSaveViewModal();
  } else if (action === 'new-app') {
    openAppModal(null);
  } else if (action === 'edit-app') {
    const app = ((state.setup.appsData && state.setup.appsData.apps) || []).find((item) => item.id === target.dataset.id);
    if (app) openAppModal(app);
  } else if (action === 'app-publish' || action === 'app-archive' || action === 'app-clone') {
    await handleAppAction(action.replace('app-', ''), target.dataset.id);
  } else if (action === 'refresh-data') {
    state.setup.dataData = await api('/api/setup/import-jobs');
    const host = document.getElementById('import-history');
    if (host) host.innerHTML = importHistoryHtml();
  } else if (action === 'load-package') {
    const pkg = ((state.setup.packagesData && state.setup.packagesData.packages) || []).find((item) => item.id === target.dataset.packageId);
    const form = document.getElementById('package-apply-form');
    if (pkg && form) {
      const payload = pkg.package || pkg.payload || pkg;
      const text = typeof payload === 'string' ? payload : JSON.stringify(payload);
      form.elements.namedItem('package').value = text;
      showToast('Package loaded. Dry run or apply it.');
    }
  } else if (action === 'run-worker') {
    await runWorker();
  }
});

document.addEventListener('input', (event) => {
  const target = event.target;
  if (target.matches('[data-auto-label]')) {
    const form = target.closest('form');
    const apiInput = form ? form.querySelector('[data-auto-api]') : null;
    if (apiInput && !apiInput.dataset.touched) apiInput.value = toApiName(target.value);
  }
  if (target.matches('[data-auto-api]')) target.dataset.touched = '1';
  if (target.id === 'list-search' && state.list) {
    state.list.search = target.value;
    renderListRows();
  }
});

document.addEventListener('change', async (event) => {
  const target = event.target;

  if (target.matches('select[name="type"]')) {
    syncFieldConditional(target);
    return;
  }

  if (target.matches('[data-tenant-switch]')) {
    if (target.value && (!state.org || target.value !== state.org.id)) await switchTenant(target.value);
    return;
  }

  if (target.matches('[data-app-switch]')) {
    await openApp(target.value || null);
    return;
  }

  if (target.matches('[data-view-select]')) {
    await loadSavedView(target.value || null);
    return;
  }

  if (target.matches('[data-security-field-object]')) {
    state.setup.security.fieldObjectId = target.value;
    updateSecurityMain();
    return;
  }

  if (target.matches('[data-perm-object]')) {
    const row = target.closest('tr');
    if (!row) return;
    const box = (key) => row.querySelector(`[data-perm-key="${key}"]`);
    const key = target.dataset.permKey;
    if (key === 'can_read') {
      if (!target.checked) {
        ['can_create', 'can_edit', 'can_delete', 'view_all', 'modify_all'].forEach((other) => {
          const cb = box(other);
          if (cb) cb.checked = false;
        });
      }
    } else if (key === 'view_all') {
      if (!target.checked) {
        const modify = box('modify_all');
        if (modify) modify.checked = false;
      } else {
        const read = box('can_read');
        if (read) read.checked = true;
      }
    } else if (key === 'modify_all') {
      if (target.checked) {
        ['can_read', 'view_all'].forEach((other) => {
          const cb = box(other);
          if (cb) cb.checked = true;
        });
      }
    } else if (target.checked) {
      const read = box('can_read');
      if (read) read.checked = true;
    }
    return;
  }

  if (target.matches('[data-perm-field]')) {
    const row = target.closest('tr');
    if (!row) return;
    const read = row.querySelector('[data-perm-key="can_read"]');
    const edit = row.querySelector('[data-perm-key="can_edit"]');
    if (target.dataset.permKey === 'can_edit') {
      if (target.checked && read) read.checked = true;
    } else if (target.dataset.permKey === 'can_read') {
      if (!target.checked && edit) edit.checked = false;
    }
  }
});

document.addEventListener('keydown', (event) => {
  if (event.key !== 'Escape') return;
  if (state.modal) { closeModal(); return; }
  if (state.ui.sidebarOpen) setSidebar(false);
});

window.addEventListener('hashchange', () => {
  if (state.user) route();
});

async function boot() {
  if (!(await loadSession())) {
    renderLogin();
    return;
  }
  try {
    await loadNavObjects();
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) return;
    root.innerHTML = `<div class="boot-screen">
      <div class="logo-mark">G</div>
      <p>${esc(err.message || 'Could not start Gemnava CRM.')}</p>
      <a class="btn btn-primary" href="/">Reload</a>
    </div>`;
    return;
  }
  if (location.hash && location.hash.startsWith('#/')) {
    await route();
  } else {
    history.replaceState(null, '', location.pathname + '#/home');
    await route();
  }
}

boot();
