"""Additive schema migrations for GemNava CRM.

Every migration is safe to run on a clean database and on an older database.
Columns are added only when missing. New tables use CREATE TABLE IF NOT EXISTS.
Backfills are idempotent. A row in schema_migrations marks each applied version.
"""

from .database import db_connect, now_iso

EXTRA_TABLES = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tenant_memberships (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    org_id TEXT NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    profile_id TEXT NOT NULL REFERENCES profiles(id),
    role_id TEXT NOT NULL REFERENCES roles(id),
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    UNIQUE (user_id, org_id)
);

CREATE TABLE IF NOT EXISTS membership_permission_sets (
    membership_id TEXT NOT NULL REFERENCES tenant_memberships(id) ON DELETE CASCADE,
    permission_set_id TEXT NOT NULL REFERENCES permission_sets(id) ON DELETE CASCADE,
    PRIMARY KEY (membership_id, permission_set_id)
);

CREATE TABLE IF NOT EXISTS record_types (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    object_id TEXT NOT NULL REFERENCES objects(id) ON DELETE CASCADE,
    api_name TEXT NOT NULL,
    label TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1,
    is_default INTEGER NOT NULL DEFAULT 0,
    picklist_values TEXT NOT NULL DEFAULT '{}',
    business_process TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE (object_id, api_name)
);

CREATE TABLE IF NOT EXISTS layouts (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    object_id TEXT NOT NULL REFERENCES objects(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    is_default INTEGER NOT NULL DEFAULT 0,
    sections TEXT NOT NULL DEFAULT '[]',
    related_lists TEXT NOT NULL DEFAULT '[]',
    actions TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (object_id, name)
);

CREATE TABLE IF NOT EXISTS layout_assignments (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    object_id TEXT NOT NULL REFERENCES objects(id) ON DELETE CASCADE,
    layout_id TEXT NOT NULL REFERENCES layouts(id) ON DELETE CASCADE,
    profile_id TEXT,
    record_type_id TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS validation_rules (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    object_id TEXT NOT NULL REFERENCES objects(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    error_message TEXT NOT NULL,
    formula TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    UNIQUE (object_id, name)
);

CREATE TABLE IF NOT EXISTS automation_rules (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    object_id TEXT NOT NULL REFERENCES objects(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    trigger TEXT NOT NULL DEFAULT 'after_save',
    condition TEXT NOT NULL DEFAULT '',
    actions TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'draft',
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (object_id, name)
);

CREATE TABLE IF NOT EXISTS automation_runs (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    rule_id TEXT NOT NULL,
    record_id TEXT NOT NULL,
    status TEXT NOT NULL,
    message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sharing_rules (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    object_id TEXT NOT NULL REFERENCES objects(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    rule_type TEXT NOT NULL CHECK (rule_type IN ('owner', 'criteria')),
    criteria TEXT NOT NULL DEFAULT '',
    shared_to_role_id TEXT,
    shared_to_user_id TEXT,
    access TEXT NOT NULL DEFAULT 'read' CHECK (access IN ('read', 'edit')),
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS apps (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    api_name TEXT NOT NULL,
    label TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    icon TEXT NOT NULL DEFAULT 'cube',
    color TEXT NOT NULL DEFAULT '#2563eb',
    landing TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'published', 'archived')),
    is_system INTEGER NOT NULL DEFAULT 0,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (org_id, api_name)
);

CREATE TABLE IF NOT EXISTS app_tabs (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id) ON DELETE CASCADE,
    object_id TEXT REFERENCES objects(id) ON DELETE CASCADE,
    label TEXT NOT NULL,
    tab_type TEXT NOT NULL DEFAULT 'object',
    sort_order INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS app_permissions (
    app_id TEXT NOT NULL REFERENCES apps(id) ON DELETE CASCADE,
    subject_type TEXT NOT NULL CHECK (subject_type IN ('profile', 'permission_set')),
    subject_id TEXT NOT NULL,
    can_access INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (app_id, subject_type, subject_id)
);

CREATE TABLE IF NOT EXISTS tab_permissions (
    subject_type TEXT NOT NULL CHECK (subject_type IN ('profile', 'permission_set')),
    subject_id TEXT NOT NULL,
    app_id TEXT NOT NULL REFERENCES apps(id) ON DELETE CASCADE,
    object_id TEXT NOT NULL REFERENCES objects(id) ON DELETE CASCADE,
    visibility TEXT NOT NULL DEFAULT 'DEFAULT_ON' CHECK (visibility IN ('DEFAULT_ON', 'DEFAULT_OFF', 'HIDDEN')),
    PRIMARY KEY (subject_type, subject_id, app_id, object_id)
);

CREATE TABLE IF NOT EXISTS login_history (
    id TEXT PRIMARY KEY,
    org_id TEXT,
    user_id TEXT,
    identifier TEXT NOT NULL DEFAULT '',
    success INTEGER NOT NULL DEFAULT 0,
    failure_reason TEXT NOT NULL DEFAULT '',
    ip_address TEXT NOT NULL DEFAULT '',
    user_agent TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS list_views (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    object_id TEXT NOT NULL REFERENCES objects(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    columns TEXT NOT NULL DEFAULT '[]',
    filters TEXT NOT NULL DEFAULT '[]',
    sort_by TEXT NOT NULL DEFAULT '',
    sort_dir TEXT NOT NULL DEFAULT 'asc',
    shared INTEGER NOT NULL DEFAULT 0,
    owner_id TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (object_id, owner_id, name)
);

CREATE TABLE IF NOT EXISTS audit_events (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    actor_id TEXT,
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL DEFAULT '',
    entity_id TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    details TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS field_history (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    record_id TEXT NOT NULL,
    object_id TEXT NOT NULL,
    field_api TEXT NOT NULL,
    old_value TEXT,
    new_value TEXT,
    actor_id TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS autonumbers (
    object_id TEXT NOT NULL,
    field_id TEXT NOT NULL,
    next_value INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (object_id, field_id)
);

CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    job_type TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'completed', 'failed')),
    dedupe_key TEXT,
    payload TEXT NOT NULL DEFAULT '{}',
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    last_error TEXT NOT NULL DEFAULT '',
    run_after TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS import_jobs (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    object_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'create',
    status TEXT NOT NULL DEFAULT 'validated',
    dry_run INTEGER NOT NULL DEFAULT 1,
    total INTEGER NOT NULL DEFAULT 0,
    created_count INTEGER NOT NULL DEFAULT 0,
    updated_count INTEGER NOT NULL DEFAULT 0,
    error_count INTEGER NOT NULL DEFAULT 0,
    results TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS metadata_packages (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    name TEXT NOT NULL,
    version TEXT NOT NULL DEFAULT '1.0',
    action TEXT NOT NULL DEFAULT 'export',
    summary TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    created_by TEXT
);

CREATE TABLE IF NOT EXISTS tenant_provision_runs (
    id TEXT PRIMARY KEY,
    idempotency_key TEXT UNIQUE,
    tenant_id TEXT NOT NULL,
    slug TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'completed',
    steps TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);
"""

# (table, column, definition)
EXTRA_COLUMNS = [
    ("orgs", "slug", "TEXT"),
    ("orgs", "timezone", "TEXT NOT NULL DEFAULT 'UTC'"),
    ("orgs", "locale", "TEXT NOT NULL DEFAULT 'en-US'"),
    ("orgs", "currency", "TEXT NOT NULL DEFAULT 'USD'"),
    ("orgs", "brand_color", "TEXT NOT NULL DEFAULT '#2563eb'"),
    ("orgs", "logo_text", "TEXT NOT NULL DEFAULT ''"),
    ("orgs", "settings", "TEXT NOT NULL DEFAULT '{}'"),
    ("orgs", "status", "TEXT NOT NULL DEFAULT 'active'"),
    ("users", "is_platform_admin", "INTEGER NOT NULL DEFAULT 0"),
    ("users", "title", "TEXT NOT NULL DEFAULT ''"),
    ("sessions", "active_org_id", "TEXT"),
    ("records", "org_id", "TEXT"),
    ("records", "version", "INTEGER NOT NULL DEFAULT 1"),
    ("records", "record_type_id", "TEXT"),
    ("objects", "archived_at", "TEXT"),
    ("objects", "name_field_type", "TEXT NOT NULL DEFAULT 'text'"),
    ("objects", "auto_number_format", "TEXT NOT NULL DEFAULT ''"),
    ("fields", "default_value", "TEXT"),
    ("fields", "precision", "INTEGER"),
    ("fields", "scale", "INTEGER"),
    ("fields", "formula", "TEXT"),
    ("fields", "auto_format", "TEXT"),
    ("fields", "controlling_field", "TEXT"),
    ("fields", "delete_rule", "TEXT NOT NULL DEFAULT 'restrict'"),
    ("fields", "reference_cardinality", "TEXT NOT NULL DEFAULT 'many_to_one'"),
    ("fields", "description", "TEXT NOT NULL DEFAULT ''"),
    ("fields", "readonly", "INTEGER NOT NULL DEFAULT 0"),
    ("profiles", "allow_login", "INTEGER NOT NULL DEFAULT 1"),
    ("roles", "description", "TEXT NOT NULL DEFAULT ''"),
    ("sharing_rules", "include_subordinates", "INTEGER NOT NULL DEFAULT 1"),
    ("app_permissions", "can_access", "INTEGER NOT NULL DEFAULT 1"),
]

EXTRA_INDEXES = """
CREATE UNIQUE INDEX IF NOT EXISTS idx_orgs_slug ON orgs(slug) WHERE slug IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_memberships_user ON tenant_memberships(user_id);
CREATE INDEX IF NOT EXISTS idx_memberships_org ON tenant_memberships(org_id);
CREATE INDEX IF NOT EXISTS idx_records_org_object ON records(org_id, object_id);
CREATE INDEX IF NOT EXISTS idx_record_shares_user ON record_shares(user_id);
CREATE INDEX IF NOT EXISTS idx_audit_org_created ON audit_events(org_id, created_at);
CREATE INDEX IF NOT EXISTS idx_history_record ON field_history(record_id, created_at);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status, run_after);
CREATE INDEX IF NOT EXISTS idx_layouts_object ON layouts(object_id);
CREATE INDEX IF NOT EXISTS idx_apps_org ON apps(org_id);
CREATE INDEX IF NOT EXISTS idx_login_history_org_created ON login_history(org_id, created_at);
CREATE INDEX IF NOT EXISTS idx_tab_permissions_subject ON tab_permissions(subject_type, subject_id);
"""


def _table_columns(conn, table):
    return {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def run_migrations(conn):
    """Apply additive schema changes and idempotent backfills."""
    conn.executescript(EXTRA_TABLES)
    for table, column, definition in EXTRA_COLUMNS:
        if column not in _table_columns(conn, table):
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
    conn.executescript(EXTRA_INDEXES)

    now = now_iso()
    # Slug backfill for tenants that existed before slugs.
    for row in conn.execute("SELECT id, name, slug FROM orgs").fetchall():
        if not row["slug"]:
            base = "".join(ch.lower() if ch.isalnum() else "-" for ch in row["name"]).strip("-")
            slug = base or row["id"].replace("_", "-")
            exists = conn.execute("SELECT 1 FROM orgs WHERE slug = ? AND id != ?", (slug, row["id"])).fetchone()
            conn.execute("UPDATE orgs SET slug = ? WHERE id = ?", (f"{slug}-{row['id'][-4:]}" if exists else slug, row["id"]))

    # Every user gets a membership for their original org, with the legacy role,
    # profile and permission sets. This backfills an existing single-org database.
    users = conn.execute("SELECT id, org_id, profile_id, role_id, active, created_at FROM users").fetchall()
    for user in users:
        membership = conn.execute(
            "SELECT id FROM tenant_memberships WHERE user_id = ? AND org_id = ?",
            (user["id"], user["org_id"]),
        ).fetchone()
        if membership:
            membership_id = membership["id"]
        else:
            membership_id = "mem_" + user["id"]
            conn.execute(
                """INSERT INTO tenant_memberships
                   (id, user_id, org_id, profile_id, role_id, active, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (membership_id, user["id"], user["org_id"], user["profile_id"], user["role_id"],
                 user["active"], user["created_at"] or now),
            )
        legacy = conn.execute(
            "SELECT permission_set_id FROM permission_set_assignments WHERE user_id = ?", (user["id"],)
        ).fetchall()
        if legacy:
            has_new = conn.execute(
                "SELECT 1 FROM membership_permission_sets WHERE membership_id = ? LIMIT 1", (membership_id,)
            ).fetchone()
            if not has_new:
                for ps in legacy:
                    conn.execute(
                        "INSERT OR IGNORE INTO membership_permission_sets (membership_id, permission_set_id) VALUES (?, ?)",
                        (membership_id, ps["permission_set_id"]),
                    )

    # Records get their tenant id from their object.
    conn.execute(
        """UPDATE records SET org_id = (
               SELECT o.org_id FROM objects o WHERE o.id = records.object_id
           ) WHERE org_id IS NULL"""
    )

    _mark(conn, "0001_tenant_platform", now)
    conn.commit()


def _mark(conn, version, now):
    conn.execute("INSERT OR IGNORE INTO schema_migrations (version, applied_at) VALUES (?, ?)", (version, now))


def migrate_db(db_path):
    conn = db_connect(db_path)
    try:
        run_migrations(conn)
    finally:
        conn.close()
