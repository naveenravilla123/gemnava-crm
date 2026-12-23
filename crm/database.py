"""SQLite connection and schema setup for Gemnava CRM."""

import os
import sqlite3
from datetime import datetime, timedelta, timezone


def now_iso(dt=None):
    """Return an ISO-8601 UTC timestamp that sorts as text."""
    dt = dt or datetime.now(timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def iso_from_now(**timedelta_kwargs):
    return now_iso(datetime.now(timezone.utc) + timedelta(**timedelta_kwargs))


SCHEMA = """
CREATE TABLE IF NOT EXISTS orgs (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS roles (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    parent_id TEXT REFERENCES roles(id),
    UNIQUE (org_id, name)
);

CREATE TABLE IF NOT EXISTS profiles (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    is_admin INTEGER NOT NULL DEFAULT 0,
    UNIQUE (org_id, name)
);

CREATE TABLE IF NOT EXISTS permission_sets (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    UNIQUE (org_id, name)
);

CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    email TEXT NOT NULL COLLATE NOCASE UNIQUE,
    password_hash TEXT NOT NULL,
    role_id TEXT NOT NULL REFERENCES roles(id),
    profile_id TEXT NOT NULL REFERENCES profiles(id),
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS permission_set_assignments (
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    permission_set_id TEXT NOT NULL REFERENCES permission_sets(id) ON DELETE CASCADE,
    PRIMARY KEY (user_id, permission_set_id)
);

CREATE TABLE IF NOT EXISTS objects (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    api_name TEXT NOT NULL,
    label TEXT NOT NULL,
    plural_label TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('standard', 'custom')),
    description TEXT NOT NULL DEFAULT '',
    owd TEXT NOT NULL DEFAULT 'private' CHECK (owd IN ('private', 'read', 'edit')),
    grant_hierarchy INTEGER NOT NULL DEFAULT 1,
    is_system INTEGER NOT NULL DEFAULT 0,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    UNIQUE (org_id, api_name)
);

CREATE TABLE IF NOT EXISTS fields (
    id TEXT PRIMARY KEY,
    object_id TEXT NOT NULL REFERENCES objects(id) ON DELETE CASCADE,
    api_name TEXT NOT NULL,
    label TEXT NOT NULL,
    type TEXT NOT NULL,
    required INTEGER NOT NULL DEFAULT 0,
    unique_flag INTEGER NOT NULL DEFAULT 0,
    reference_to TEXT,
    picklist_values TEXT,
    sort_order INTEGER NOT NULL DEFAULT 0,
    is_system INTEGER NOT NULL DEFAULT 0,
    UNIQUE (object_id, api_name)
);

CREATE TABLE IF NOT EXISTS object_permissions (
    subject_type TEXT NOT NULL CHECK (subject_type IN ('profile', 'permission_set')),
    subject_id TEXT NOT NULL,
    object_id TEXT NOT NULL REFERENCES objects(id) ON DELETE CASCADE,
    can_create INTEGER NOT NULL DEFAULT 0,
    can_read INTEGER NOT NULL DEFAULT 0,
    can_edit INTEGER NOT NULL DEFAULT 0,
    can_delete INTEGER NOT NULL DEFAULT 0,
    view_all INTEGER NOT NULL DEFAULT 0,
    modify_all INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (subject_type, subject_id, object_id)
);

CREATE TABLE IF NOT EXISTS field_permissions (
    subject_type TEXT NOT NULL CHECK (subject_type IN ('profile', 'permission_set')),
    subject_id TEXT NOT NULL,
    field_id TEXT NOT NULL REFERENCES fields(id) ON DELETE CASCADE,
    can_read INTEGER NOT NULL DEFAULT 0,
    can_edit INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (subject_type, subject_id, field_id)
);

CREATE TABLE IF NOT EXISTS records (
    id TEXT PRIMARY KEY,
    object_id TEXT NOT NULL REFERENCES objects(id) ON DELETE CASCADE,
    owner_id TEXT NOT NULL REFERENCES users(id),
    data TEXT NOT NULL DEFAULT '{}',
    created_by_id TEXT NOT NULL REFERENCES users(id),
    updated_by_id TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS record_shares (
    record_id TEXT NOT NULL REFERENCES records(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    access TEXT NOT NULL CHECK (access IN ('read', 'edit')),
    created_at TEXT NOT NULL,
    PRIMARY KEY (record_id, user_id)
);

CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_records_object ON records(object_id);
CREATE INDEX IF NOT EXISTS idx_records_owner ON records(owner_id);
CREATE INDEX IF NOT EXISTS idx_fields_object ON fields(object_id);
CREATE INDEX IF NOT EXISTS idx_roles_parent ON roles(parent_id);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
"""


def db_connect(db_path):
    """Open a connection with row access by name and foreign keys enabled."""
    conn = sqlite3.connect(db_path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path):
    """Create the schema if it does not exist, then return the path."""
    if db_path != ":memory:":
        folder = os.path.dirname(os.path.abspath(db_path))
        os.makedirs(folder, exist_ok=True)
    conn = db_connect(db_path)
    try:
        conn.executescript(SCHEMA)
        conn.commit()
    finally:
        conn.close()
    return db_path
