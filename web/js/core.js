/* Gemnava CRM — core state, icons, API client, and formatting helpers. */

const root = document.getElementById('root');

const DEMO_ACCOUNTS = [
  { name: 'Jordan Lee', email: 'admin@gemnava.demo', role: 'System Administrator', profile: 'Full setup access' },
  { name: 'Alex Morgan', email: 'alex@gemnava.demo', role: 'VP of Sales', profile: 'Sales User + Sales Operations' },
  { name: 'Maya Chen', email: 'maya@gemnava.demo', role: 'Sales Representative', profile: 'Sales User + Sales Operations' },
  { name: 'Daniel Ortiz', email: 'daniel@gemnava.demo', role: 'Sales Representative', profile: 'Sales User only' },
  { name: 'Priya Nair', email: 'priya@gemnava.demo', role: 'Service Agent', profile: 'Service Agent + Service Team Lead' },
  { name: 'Noah Williams', email: 'noah@harbor.demo', role: 'Marketing Manager', profile: 'Harbor Facilities Co. · Marketing User' },
];

const FIELD_TYPE_OPTIONS = [
  ['text', 'Text'], ['textarea', 'Text Area'], ['email', 'Email'], ['phone', 'Phone'], ['url', 'URL'],
  ['integer', 'Number (integer)'], ['decimal', 'Number (decimal)'], ['currency', 'Currency'], ['percent', 'Percent'],
  ['date', 'Date'], ['datetime', 'Date/Time'],
  ['checkbox', 'Checkbox'], ['picklist', 'Picklist'], ['multipicklist', 'Multi-select Picklist'],
  ['lookup', 'Lookup Relationship'], ['master_detail', 'Master-Detail Relationship'], ['one_to_one', 'One-to-One Relationship'],
  ['formula', 'Formula'], ['autonumber', 'Auto Number'],
];
const LOOKUP_TYPES = ['lookup', 'master_detail', 'one_to_one'];
const READONLY_TYPES = ['formula', 'autonumber'];
const FIELD_TYPE_LABELS = Object.fromEntries(FIELD_TYPE_OPTIONS);
const OWD_LABELS = { private: 'Private', read: 'Public Read Only', edit: 'Public Read/Write' };

const ICONS = {
  home: '<path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V21h14V9.5"/><path d="M9.5 21v-6.5h5V21"/>',
  account: '<path d="M4 21V5a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v16"/><path d="M16 9h2a2 2 0 0 1 2 2v10"/><path d="M2 21h20"/><path d="M8 7h1M11 7h1M8 11h1M11 11h1M8 15h1M11 15h1"/>',
  contact: '<circle cx="12" cy="8" r="3.5"/><path d="M4.5 21a7.5 7.5 0 0 1 15 0"/>',
  trend: '<path d="M3 17l6-6 4 4 8-9"/><path d="M15 6h6v6"/>',
  case: '<path d="M4 14v-2a8 8 0 0 1 16 0v2"/><rect x="2" y="13" width="4" height="6" rx="1.5"/><rect x="18" y="13" width="4" height="6" rx="1.5"/><path d="M18 19a4 4 0 0 1-4 3h-2"/>',
  cube: '<path d="M12 2.8l8 4.6v9.2l-8 4.6-8-4.6V7.4z"/><path d="M4 7.4l8 4.6 8-4.6"/><path d="M12 12v9.2"/>',
  settings: '<path d="M4 6h9M17 6h3M4 12h3M11 12h9M4 18h7M15 18h5"/><circle cx="15" cy="6" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="13" cy="18" r="2"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/>',
  edit: '<path d="M4 20h4l10.5-10.5a2.1 2.1 0 0 0-3-3L5 17v3z"/><path d="M14.5 6.5l3 3"/>',
  trash: '<path d="M4 7h16"/><path d="M9 7V4h6v3"/><path d="M6 7l1 13h10l1-13"/><path d="M10 11v6M14 11v6"/>',
  share: '<circle cx="18" cy="5" r="2.5"/><circle cx="6" cy="12" r="2.5"/><circle cx="18" cy="19" r="2.5"/><path d="M8.3 10.8l7.4-4.6M8.3 13.2l7.4 4.6"/>',
  x: '<path d="M6 6l12 12M18 6L6 18"/>',
  logout: '<path d="M10 4H5a1 1 0 0 0-1 1v14a1 1 0 0 0 1 1h5"/><path d="M15 8l4 4-4 4"/><path d="M19 12H9"/>',
  menu: '<path d="M4 7h16M4 12h16M4 17h16"/>',
  shield: '<path d="M12 3l7 3v5c0 4.5-2.8 8-7 10-4.2-2-7-5.5-7-10V6z"/><path d="M9 12l2 2 4-4"/>',
  users: '<circle cx="9" cy="8" r="3"/><path d="M3 20a6 6 0 0 1 12 0"/><path d="M16 5.5a3 3 0 0 1 0 5.8"/><path d="M17 14.5a5.2 5.2 0 0 1 4 5.5"/>',
  layers: '<path d="M12 3l9 5-9 5-9-5z"/><path d="M3 12l9 5 9-5"/><path d="M3 16l9 5 9-5"/>',
  'arrow-left': '<path d="M19 12H5M11 6l-6 6 6 6"/>',
  lock: '<rect x="5" y="10" width="14" height="10" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3"/>',
  check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  alert: '<path d="M12 3.5l9.5 16.5h-19z"/><path d="M12 9v4.5M12 17h.01"/>',
  database: '<ellipse cx="12" cy="5.5" rx="8" ry="3"/><path d="M4 5.5v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6"/><path d="M4 11.5v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6"/>',
  'chevron-right': '<path d="M9 5l7 7-7 7"/>',
  key: '<circle cx="8" cy="15" r="4"/><path d="M11 12l8-8M15 8l3 3M18 5l2 2"/>',
  sliders: '<path d="M4 7h10M18 7h2M4 17h2M10 17h10"/><circle cx="16" cy="7" r="2"/><circle cx="8" cy="17" r="2"/>',
};

const state = {
  user: null,
  org: null,
  objects: [],
  tenants: [],
  apps: [],
  activeApp: null,
  appData: null,
  c360: null,
  route: { name: 'home' },
  ui: { sidebarOpen: false },
  list: null,
  detail: null,
  modal: null,
  pendingToast: null,
  toastTimer: null,
  loginNotice: '',
  setup: freshSetup(),
};

function freshSetup() {
  return {
    overview: null,
    objectsData: null,
    usersData: null,
    meta: null,
    security: { overview: null, selected: null, detail: null, tab: 'objects', fieldObjectId: null },
    appsData: null,
    appsMeta: null,
    dataData: null,
    packagesData: null,
    auditData: null,
    jobsData: null,
    mktData: null,
    relationshipsData: null,
    layoutsData: null,
    layoutsObjectApi: null,
    layoutEditorId: null,
    profilesData: null,
    profileSelectedId: null,
    permissionSetsData: null,
    psSelectedId: null,
    rolesData: null,
    roleSelectedId: null,
    sharingData: null,
    sharingObjectApi: null,
    loginHistoryData: null,
    effectiveData: null,
    effectiveUserId: null,
    securitySettingsData: null,
  };
}

class ApiError extends Error {
  constructor(message, status = 0, fields = {}) {
    super(message);
    this.status = status;
    this.fields = fields || {};
  }
}

async function api(path, options = {}) {
  const init = { method: options.method || 'GET', credentials: 'same-origin', headers: {} };
  if (options.body !== undefined) {
    init.headers['Content-Type'] = 'application/json';
    init.body = JSON.stringify(options.body);
  }
  let res;
  try {
    res = await fetch(path, init);
  } catch (err) {
    throw new ApiError('Cannot reach the server. Check that Gemnava CRM is running.', 0);
  }
  let data = null;
  const text = await res.text();
  if (text) { try { data = JSON.parse(text); } catch (err) { data = null; } }
  if (!res.ok) {
    if (res.status === 401 && !options.silent401) handleSessionLost();
    throw new ApiError((data && data.error) || `Request failed (${res.status}).`, res.status, data && data.fields);
  }
  return data;
}

function applySessionData(data) {
  state.user = data.user || null;
  state.org = data.org || null;
  state.tenants = data.tenants || [];
  state.apps = data.apps || [];
  let wanted = null;
  try { wanted = localStorage.getItem(`gemnava_app_${state.org ? state.org.id : ''}`); } catch (err) { wanted = null; }
  state.activeApp = (wanted && state.apps.some((app) => app.api_name === wanted)) ? wanted : null;
}

async function loadSession() {
  try {
    const res = await fetch('/api/me', { credentials: 'same-origin' });
    if (!res.ok) return false;
    const data = await res.json();
    applySessionData(data);
    return true;
  } catch (err) {
    return false;
  }
}

async function loadNavObjects() {
  const data = await api('/api/objects');
  state.objects = data.objects || [];
}

function activeAppObject() {
  return (state.apps || []).find((app) => app.api_name === state.activeApp) || null;
}

function setActiveApp(apiName) {
  state.activeApp = apiName || null;
  try {
    const key = `gemnava_app_${state.org ? state.org.id : ''}`;
    if (apiName) localStorage.setItem(key, apiName); else localStorage.removeItem(key);
  } catch (err) { /* storage can be blocked */ }
}

/* ---------- small helpers ---------- */

const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
function esc(value) { return String(value == null ? '' : value).replace(/[&<>"']/g, (ch) => ESC_MAP[ch]); }
function attr(value) { return esc(value); }

function icon(name, extra = '') {
  return `<svg class="icon ${extra}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name] || ''}</svg>`;
}

function initials(name) {
  const parts = String(name || '').trim().split(/\s+/).filter(Boolean);
  if (!parts.length) return '?';
  return (parts[0][0] + (parts.length > 1 ? parts[parts.length - 1][0] : '')).toUpperCase();
}

function avatarClass(name) {
  let total = 0;
  for (const ch of String(name || '')) total += ch.codePointAt(0);
  return `c${(total % 5) + 1}`;
}

function avatar(name, size = '') {
  return `<span class="avatar ${size} ${avatarClass(name)}" aria-hidden="true">${esc(initials(name))}</span>`;
}

function objectIcon(obj) {
  if (obj.api_name === 'Account') return 'account';
  if (obj.api_name === 'Contact') return 'contact';
  if (obj.api_name === 'Opportunity') return 'trend';
  if (obj.api_name === 'Case') return 'case';
  return 'cube';
}

function cardTone(iconName) {
  if (iconName === 'contact') return 'tone-blue';
  if (iconName === 'trend') return 'tone-green';
  if (iconName === 'case') return 'tone-amber';
  if (iconName === 'cube') return 'tone-gray';
  return '';
}

function toApiName(label) {
  let base = String(label || '').trim().replace(/[^A-Za-z0-9]+/g, '_').replace(/^_+|_+$/g, '');
  if (!base) return '';
  if (/^[0-9]/.test(base)) base = 'X' + base;
  return base + '__c';
}

function trimNum(value) {
  const num = Number(value);
  if (!Number.isFinite(num)) return esc(value);
  return String(Math.round(num * 100) / 100);
}

function formatCurrency(value) {
  const num = Number(value);
  if (!Number.isFinite(num)) return '—';
  return new Intl.NumberFormat('en-US', {
    style: 'currency', currency: 'USD',
    minimumFractionDigits: Number.isInteger(num) ? 0 : 2,
    maximumFractionDigits: 2,
  }).format(num);
}

function formatNumber(value) {
  const num = Number(value);
  if (!Number.isFinite(num)) return '—';
  return new Intl.NumberFormat('en-US', { maximumFractionDigits: 2 }).format(num);
}

function formatDateOnly(value) {
  const date = new Date(String(value) + 'T00:00:00');
  if (Number.isNaN(date.getTime())) return esc(value);
  return date.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
}

function formatDateTime(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return esc(value);
  return date.toLocaleString('en-US', { month: 'short', day: 'numeric', year: 'numeric', hour: 'numeric', minute: '2-digit' });
}

function timeAgo(value) {
  const date = new Date(value);
  const diff = Date.now() - date.getTime();
  if (Number.isNaN(diff)) return '';
  const mins = Math.max(0, Math.round(diff / 60000));
  if (mins < 1) return 'Just now';
  if (mins < 60) return `${mins}m ago`;
  const hours = Math.round(mins / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.round(hours / 24);
  if (days < 7) return `${days}d ago`;
  return date.toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
}

function badgeClass(value) {
  const v = String(value || '').toLowerCase();
  if (['closed won', 'completed', 'customer', 'active'].includes(v)) return 'pill-green';
  if (['closed lost', 'escalated', 'high', 'on hold'].includes(v)) return 'pill-red';
  if (['working', 'in progress', 'negotiation', 'proposal', 'medium'].includes(v)) return 'pill-amber';
  if (['new', 'prospecting', 'qualification', 'planning'].includes(v)) return 'pill-blue';
  return 'pill-gray';
}

function isValueEmpty(field, value) {
  if (!field) return value == null || value === '';
  if (field.type === 'checkbox') return false;
  return value == null || value === '';
}

function formatValue(field, value, display) {
  const type = field ? field.type : 'text';
  if (LOOKUP_TYPES.includes(type)) {
    if (!value) return '—';
    return `<a class="cell-link" href="#/r/${encodeURIComponent(value)}">${esc(display || 'View record')}</a>`;
  }
  if (type === 'checkbox') return value === true ? 'Yes' : 'No';
  if (value == null || value === '') return '—';
  if (type === 'currency') return esc(formatCurrency(value));
  if (type === 'percent') return `${esc(trimNum(value))}%`;
  if (type === 'number' || type === 'integer' || type === 'decimal') return esc(formatNumber(value));
  if (type === 'date') return esc(formatDateOnly(value));
  if (type === 'datetime') return esc(formatDateTime(value));
  if (type === 'multipicklist') {
    const list = Array.isArray(value) ? value : String(value).split(';').filter(Boolean);
    return list.length ? list.map((item) => `<span class="pill pill-gray">${esc(item)}</span>`).join(' ') : '—';
  }
  if (type === 'email') return `<a class="cell-link" href="mailto:${attr(value)}">${esc(value)}</a>`;
  if (type === 'url') {
    const href = /^https?:\/\//i.test(String(value)) ? String(value) : `https://${value}`;
    return `<a class="cell-link" href="${attr(href)}" target="_blank" rel="noopener noreferrer">${esc(value)}</a>`;
  }
  return esc(value);
}

function greeting() {
  const hour = new Date().getHours();
  if (hour < 12) return 'Good morning';
  if (hour < 18) return 'Good afternoon';
  return 'Good evening';
}

function showToast(message, type = 'success') {
  clearTimeout(state.toastTimer);
  const host = document.getElementById('toast-root');
  if (!host) return;
  host.innerHTML = `<div class="toast ${type === 'error' ? 'error' : ''}">${icon(type === 'error' ? 'alert' : 'check')}<span>${esc(message)}</span></div>`;
  state.toastTimer = setTimeout(() => { host.innerHTML = ''; }, 4200);
}
