/* Gemnava CRM — sign-in screen and session handling. */

function handleSessionLost() {
  if (!state.user) return;
  closeModal();
  state.user = null;
  state.org = null;
  state.objects = [];
  state.list = null;
  state.detail = null;
  state.setup = freshSetup();
  state.loginNotice = 'Your session ended. Sign in again.';
  renderLogin(state.loginNotice);
}

function renderLogin(notice = '') {
  state.user = null;
  document.body.classList.remove('modal-open');

  const demos = DEMO_ACCOUNTS.map((acct, index) => `
    <button type="button" class="demo-account ${index === 0 ? 'selected' : ''}" data-action="demo-login" data-email="${attr(acct.email)}">
      ${avatar(acct.name, 'avatar-sm')}
      <span class="demo-meta">
        <span class="demo-name">${esc(acct.name)}</span>
        <span class="demo-role">${esc(acct.role)} · ${esc(acct.profile)}</span>
      </span>
      <span class="demo-use">Use</span>
    </button>`).join('');

  const features = [
    ['Metadata-driven objects', 'Standard sales and service objects, plus custom objects and fields.'],
    ['Access that matches the job', 'Profiles, permission sets, field-level security, and record sharing.'],
    ['A real user model', 'Roles, hierarchy, record owners, and manual shares.'],
  ].map(([title, text]) => `
    <div class="login-feature">
      <span class="check-dot">${icon('check', 'icon-sm')}</span>
      <div><strong>${esc(title)}</strong><span>${esc(text)}</span></div>
    </div>`).join('');

  root.innerHTML = `
    <div class="login-page">
      <section class="login-brand" aria-label="About Gemnava CRM">
        <div class="brand-row">
          <div class="logo-mark">G</div>
          <div>
            <div class="brand-name">Gemnava CRM</div>
            <div class="brand-tag">Multi-tenant CRM platform</div>
          </div>
        </div>
        <div class="login-hero">
          <span class="hero-badge">${icon('layers', 'icon-sm')} Sales + Service on one platform</span>
          <h1>Run sales and service on one flexible platform.</h1>
          <p>Gemnava gives you the building blocks behind a modern CRM: objects, fields, users, and layered permissions.</p>
          <div class="login-features">${features}</div>
        </div>
        <div class="login-foot">Gemnava CRM · Starter workspace with demo data</div>
      </section>

      <section class="login-panel">
        <div class="login-card">
          <h2>Welcome back</h2>
          <p class="lead">Sign in to your workspace. Demo users can switch between demo businesses.</p>
          <form id="login-form" class="login-form" data-form="login" autocomplete="on">
            <div id="login-error" class="form-error" ${notice ? '' : 'hidden'}>${esc(notice)}</div>
            <div class="form-field">
              <label class="form-label" for="login-email">Work email</label>
              <input id="login-email" class="input" type="email" name="email" value="admin@gemnava.demo" required autocomplete="username">
            </div>
            <div class="form-field">
              <label class="form-label" for="login-password">Password</label>
              <input id="login-password" class="input" type="password" name="password" value="gemnava" required autocomplete="current-password">
            </div>
            <button class="btn btn-primary btn-block" type="submit">Sign in</button>
          </form>

          <div class="demo-divider">Or use a demo user</div>
          <div class="demo-list">${demos}</div>
          <p class="demo-note">Demo password for every user: <code>gemnava</code></p>
        </div>
      </section>
    </div>`;
}

async function handleLogin(form) {
  const errorEl = document.getElementById('login-error');
  const button = form.querySelector('button[type="submit"]');
  const original = button.textContent;
  if (errorEl) { errorEl.hidden = true; errorEl.textContent = ''; }
  button.disabled = true;
  button.textContent = 'Signing in...';
  try {
    const data = await api('/api/login', {
      method: 'POST',
      body: {
        email: form.elements.namedItem('email').value,
        password: form.elements.namedItem('password').value,
      },
      silent401: true,
    });
    applySessionData(data);
    state.loginNotice = '';
    state.objects = [];
    state.list = null;
    state.detail = null;
    state.modal = null;
    state.pendingToast = null;
    state.setup = freshSetup();
    await loadNavObjects();
    history.replaceState(null, '', location.pathname + '#/home');
    await route();
  } catch (err) {
    if (errorEl) {
      errorEl.textContent = err.message || 'Sign in failed.';
      errorEl.hidden = false;
    }
    button.disabled = false;
    button.textContent = original;
  }
}

async function logout() {
  try { await api('/api/logout', { method: 'POST', silent401: true }); } catch (err) { /* ignore */ }
  closeModal();
  state.user = null;
  state.org = null;
  state.objects = [];
  state.tenants = [];
  state.apps = [];
  state.activeApp = null;
  state.appData = null;
  state.c360 = null;
  state.list = null;
  state.detail = null;
  state.setup = freshSetup();
  state.pendingToast = null;
  state.loginNotice = '';
  history.replaceState(null, '', location.pathname);
  renderLogin();
}
