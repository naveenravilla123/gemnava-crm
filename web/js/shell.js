/* Gemnava CRM — app shell, home page, and hash router. */

let routeSeq = 0;

function parseHash() {
  const raw = (location.hash || '').replace(/^#\/?/, '');
  const parts = raw.split('/').filter(Boolean).map((part) => {
    try { return decodeURIComponent(part); } catch (err) { return part; }
  });
  if (parts[0] === 'o' && parts[1]) return { name: 'list', api: parts[1] };
  if (parts[0] === 'r' && parts[1]) return { name: 'detail', id: parts[1] };
  if (parts[0] === 'setup') {
    const sub = ['overview', 'objects', 'users', 'security'].includes(parts[1]) ? parts[1] : 'overview';
    return { name: 'setup', sub };
  }
  return { name: 'home' };
}

function pageTitleFor(route, data) {
  if (route.name === 'home') return 'Home';
  if (route.name === 'list') return (data && data.object && data.object.plural_label) || 'Records';
  if (route.name === 'detail') return (data && data.record && data.record.title) || 'Record';
  if (route.name === 'setup') {
    return { overview: 'Setup', objects: 'Object Manager', users: 'Users', security: 'Security & Permissions' }[route.sub || 'overview'] || 'Setup';
  }
  return 'Gemnava CRM';
}

function navLink(obj, activeApi) {
  const active = activeApi === obj.api_name ? 'active' : '';
  return `<a class="nav-link ${active}" href="#/o/${encodeURIComponent(obj.api_name)}">${icon(objectIcon(obj))}<span>${esc(obj.plural_label)}</span></a>`;
}

function sidebarHtml(activeApi) {
  const user = state.user;
  const objects = state.objects || [];
  const sales = objects.filter((obj) => ['Account', 'Contact', 'Opportunity'].includes(obj.api_name));
  const service = objects.filter((obj) => obj.api_name === 'Case');
  const custom = objects.filter((obj) => !['Account', 'Contact', 'Opportunity', 'Case'].includes(obj.api_name));
  const groups = [];

  groups.push(`<div class="nav-group">
    <p class="nav-label">Workspace</p>
    <a class="nav-link ${state.route.name === 'home' ? 'active' : ''}" href="#/home">${icon('home')}<span>Home</span></a>
  </div>`);
  if (sales.length) groups.push(`<div class="nav-group"><p class="nav-label">Sales</p>${sales.map((obj) => navLink(obj, activeApi)).join('')}</div>`);
  if (service.length) groups.push(`<div class="nav-group"><p class="nav-label">Service</p>${service.map((obj) => navLink(obj, activeApi)).join('')}</div>`);
  if (custom.length) groups.push(`<div class="nav-group"><p class="nav-label">Custom objects</p>${custom.map((obj) => navLink(obj, activeApi)).join('')}</div>`);
  if (user.profile.is_admin) {
    groups.push(`<div class="nav-group">
      <p class="nav-label">Administration</p>
      <a class="nav-link ${state.route.name === 'setup' ? 'active' : ''}" href="#/setup">${icon('settings')}<span>Setup</span></a>
    </div>`);
  }

  return `<aside class="sidebar" aria-label="Main navigation">
    <div class="sidebar-brand">
      <div class="logo-mark">G</div>
      <div><div class="brand-name">Gemnava CRM</div><div class="brand-tag">Sales + Service</div></div>
    </div>
    <div class="sidebar-org">${icon('account', 'icon-sm')}<span>${esc((state.org && state.org.name) || 'Gemnava Inc.')}</span><small>Org</small></div>
    <nav class="sidebar-nav">${groups.join('')}</nav>
    <div class="sidebar-foot">
      <div class="user-card">
        ${avatar(user.name)}
        <div class="user-meta">
          <span class="user-name">${esc(user.name)}</span>
          <span class="user-role">${esc(user.profile.name)}</span>
        </div>
        <button type="button" class="icon-btn" data-action="logout" title="Sign out" aria-label="Sign out">${icon('logout')}</button>
      </div>
    </div>
  </aside>`;
}

function topbarHtml(title) {
  const user = state.user;
  const orgName = (state.org && state.org.name) || 'Gemnava Inc.';
  return `<header class="topbar">
    <div class="topbar-left">
      <button type="button" class="icon-btn menu-btn" data-action="sidebar-open" aria-label="Open navigation">${icon('menu')}</button>
      <span class="topbar-brand">Gemnava CRM</span>
      <span class="topbar-sep">/</span>
      <span class="topbar-page">${esc(title)}</span>
    </div>
    <div class="topbar-right">
      <span class="org-chip">${icon('account')} ${esc(orgName)}</span>
      <div class="topbar-user">
        ${avatar(user.name, 'avatar-sm')}
        <div class="user-meta">
          <span class="user-name">${esc(user.name)}</span>
          <span class="user-role">${esc(user.role.name)}</span>
        </div>
      </div>
    </div>
  </header>`;
}

function loadingView() {
  return '<div class="loading-view"><div class="spinner"></div><p>Loading...</p></div>';
}

function errorView(message) {
  return `<div class="card error-state">
    <div class="empty-state-icon">${icon('alert')}</div>
    <h3>Something went wrong</h3>
    <p>${esc(message || 'This page could not be loaded.')}</p>
    <div class="page-actions" style="justify-content:center">
      <button type="button" class="btn btn-primary" data-action="retry-route">Try again</button>
      <a class="btn btn-secondary" href="#/home">Back to Home</a>
    </div>
  </div>`;
}

function homeView(data) {
  const user = state.user;
  const firstName = (user.name || 'there').split(' ')[0];
  const cards = (data && data.cards) || [];
  const objects = (data && data.objects) || [];
  const recent = (data && data.recent) || [];

  const cardsHtml = cards.length ? `<div class="stat-grid">${cards.map((card) => `
    <div class="stat-card">
      <div class="stat-top">
        <span class="stat-label">${esc(card.label)}</span>
        <span class="stat-icon ${cardTone(card.icon)}">${icon(card.icon)}</span>
      </div>
      <div class="stat-value">${card.format === 'currency' ? esc(formatCurrency(card.value)) : esc(formatNumber(card.value))}</div>
      <div class="stat-hint">${esc(card.hint || '')}</div>
    </div>`).join('')}</div>` : '';

  const tilesHtml = objects.length ? `<div class="object-grid">${objects.map((obj) => `
    <a class="object-tile ${obj.kind === 'custom' ? 'is-custom' : ''}" href="#/o/${encodeURIComponent(obj.api_name)}">
      <span class="object-tile-icon">${icon(objectIcon(obj))}</span>
      <span class="object-tile-meta">
        <span class="object-tile-name">${esc(obj.plural_label)}</span>
        <span class="object-tile-count">${esc(formatNumber(obj.count))} ${obj.count === 1 ? 'record' : 'records'}</span>
      </span>
      ${icon('chevron-right', 'icon-arrow')}
    </a>`).join('')}</div>` : '<div class="empty-inline">No objects are available for your profile yet.</div>';

  const recentHtml = recent.length ? `<div class="recent-list">${recent.map((item) => `
    <a class="recent-item" href="#/r/${encodeURIComponent(item.id)}">
      <span class="recent-icon">${icon(objectIcon({ api_name: item.object_api }))}</span>
      <span class="recent-body">
        <span class="recent-title">${esc(item.title)}</span>
        <span class="recent-meta">${esc(item.object_label)} · ${esc(item.owner)}</span>
      </span>
      <span class="recent-time">${esc(timeAgo(item.updated_at))}</span>
    </a>`).join('')}</div>` : '<div class="empty-inline">No records yet. Create one from any object page.</div>';

  return `
    <section class="home-hero">
      <div>
        <p class="eyebrow">Overview</p>
        <h1>${esc(greeting())}, ${esc(firstName)}</h1>
        <p>Here is what is happening across sales and service.</p>
      </div>
      <div class="hero-chips">
        <span class="hero-chip">${icon('shield')} ${esc(user.profile.name)}</span>
        <span class="hero-chip">${icon('users')} ${esc(user.role.name)}</span>
      </div>
    </section>
    ${cardsHtml}
    <div class="home-grid">
      <section class="card home-card">
        <div class="card-head">
          <div><h2 class="card-title">Your objects</h2><p class="card-sub">Open an object to see the records you can access.</p></div>
        </div>
        ${tilesHtml}
      </section>
      <section class="card home-card">
        <div class="card-head">
          <div><h2 class="card-title">Recently updated</h2><p class="card-sub">The latest changes in your workspace.</p></div>
        </div>
        ${recentHtml}
      </section>
    </div>`;
}

function renderApp({ route, data = null, loading = false, error = null }) {
  const activeApi = route.name === 'list' ? route.api : (route.name === 'detail' && data && data.object ? data.object.api_name : null);
  const title = pageTitleFor(route, data);
  let view;
  if (error) view = errorView(error);
  else if (loading) view = loadingView();
  else if (route.name === 'home') view = homeView(data);
  else if (route.name === 'list') view = listView(route, data);
  else if (route.name === 'detail') view = detailView(route, data);
  else if (route.name === 'setup') view = setupView(route);
  else view = loadingView();

  root.innerHTML = `
    <div class="app-shell">
      ${sidebarHtml(activeApi)}
      <div class="sidebar-backdrop" data-action="close-sidebar"></div>
      <div class="main-shell">
        ${topbarHtml(title)}
        <main class="view" id="view">${view}</main>
      </div>
    </div>
    <div id="modal-root"></div>
    <div id="toast-root" class="toast-root"></div>`;

  if (!loading && !error && route.name === 'list' && state.list) renderListRows();
  if (state.modal) renderModal();
  else document.body.classList.remove('modal-open');
  if (!loading && state.pendingToast) {
    const pending = state.pendingToast;
    state.pendingToast = null;
    showToast(pending.message, pending.type || 'success');
  }
}

async function route() {
  if (!state.user) return;
  const seq = ++routeSeq;
  closeModal();
  state.ui.sidebarOpen = false;
  const r = parseHash();
  state.route = r;
  if (r.name !== 'list') state.list = null;
  if (r.name !== 'detail') state.detail = null;
  renderApp({ route: r, loading: true });

  try {
    if (r.name === 'home') {
      const data = await api('/api/home');
      if (seq !== routeSeq) return;
      renderApp({ route: r, data });
    } else if (r.name === 'list') {
      const data = await api(`/api/objects/${encodeURIComponent(r.api)}`);
      if (seq !== routeSeq) return;
      state.list = { api: r.api, data, search: '' };
      renderApp({ route: r, data });
    } else if (r.name === 'detail') {
      const data = await api(`/api/records/${encodeURIComponent(r.id)}`);
      if (seq !== routeSeq) return;
      state.detail = { id: r.id, data };
      renderApp({ route: r, data });
    } else if (r.name === 'setup') {
      await renderSetupRoute(r, seq);
    }
  } catch (err) {
    if (seq !== routeSeq) return;
    if (err instanceof ApiError && err.status === 401) return;
    renderApp({ route: r, error: (err && err.message) || 'Could not load this page.' });
  }
}
