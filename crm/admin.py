"""Setup administration helpers: profiles, permission sets, roles,
relationships, login history, and SMTP mail settings.

All functions expect a tenant System Administrator user. They write audit
events and let the caller commit the transaction.
"""

import os
import secrets
import smtplib
from email.message import EmailMessage

from . import audit
from . import metadata as meta
from . import security
from .database import now_iso
from .errors import ApiError

VISIBILITIES = ("DEFAULT_ON", "DEFAULT_OFF", "HIDDEN")
RELATIONSHIP_TYPES = ("lookup", "master_detail", "one_to_one", "many_to_many")


def _subject_table(subject_type):
    if subject_type == security.SUBJECT_PROFILE:
        return "profiles"
    if subject_type == security.SUBJECT_PERMISSION_SET:
        return "permission_sets"
    raise ApiError(404, "Permission subject not found.")


def _subject_row(conn, org_id, subject_type, subject_id):
    table = _subject_table(subject_type)
    row = conn.execute(f"SELECT * FROM {table} WHERE id = ? AND org_id = ?", (subject_id, org_id)).fetchone()
    if not row:
        raise ApiError(404, "Permission subject not found.")
    return row


def _object_catalog(conn, org_id):
    rows = conn.execute(
        """SELECT o.id, o.api_name, o.label, o.kind, o.archived_at,
                  (SELECT COUNT(*) FROM fields f WHERE f.object_id = o.id) AS field_count
           FROM objects o WHERE o.org_id = ? AND o.archived_at IS NULL ORDER BY o.sort_order, o.label""",
        (org_id,),
    ).fetchall()
    return [{"id": r["id"], "api_name": r["api_name"], "label": r["label"], "kind": r["kind"],
             "field_count": r["field_count"]} for r in rows]


def _app_catalog(conn, org_id):
    apps = []
    for app in conn.execute(
        "SELECT * FROM apps WHERE org_id = ? AND status != 'archived' ORDER BY sort_order, label", (org_id,)
    ).fetchall():
        tabs = conn.execute(
            """SELECT t.object_id, t.label, o.api_name AS object_api, o.label AS object_label
               FROM app_tabs t JOIN objects o ON o.id = t.object_id
               WHERE t.app_id = ? AND o.archived_at IS NULL ORDER BY t.sort_order, t.label""",
            (app["id"],),
        ).fetchall()
        apps.append({
            "id": app["id"], "api_name": app["api_name"], "label": app["label"], "status": app["status"],
            "tabs": [{"object_id": t["object_id"], "object_api": t["object_api"], "label": t["label"],
                      "object_label": t["object_label"]} for t in tabs],
        })
    return apps


def serialize_subject_full(conn, org_id, subject_type, subject_id):
    row = _subject_row(conn, org_id, subject_type, subject_id)
    is_profile = subject_type == security.SUBJECT_PROFILE
    is_admin = bool(row["is_admin"]) if is_profile else False
    allow_login = bool(row["allow_login"]) if is_profile and "allow_login" in row.keys() else None
    base = {
        "id": row["id"], "name": row["name"], "description": row["description"], "kind": subject_type,
        "is_admin": is_admin, "read_only": is_admin, "allow_login": allow_login,
    }
    if is_profile:
        assignments = conn.execute(
            """SELECT u.id, u.name, u.email FROM tenant_memberships m JOIN users u ON u.id = m.user_id
               WHERE m.org_id = ? AND m.profile_id = ? AND m.active = 1 ORDER BY u.name""",
            (org_id, subject_id),
        ).fetchall()
    else:
        assignments = conn.execute(
            """SELECT u.id, u.name, u.email FROM membership_permission_sets mps
               JOIN tenant_memberships m ON m.id = mps.membership_id
               JOIN users u ON u.id = m.user_id
               WHERE m.org_id = ? AND mps.permission_set_id = ? AND m.active = 1 ORDER BY u.name""",
            (org_id, subject_id),
        ).fetchall()
    base["assigned_users"] = [{"id": u["id"], "name": u["name"], "email": u["email"]} for u in assignments]

    base["object_permissions"] = [
        {"object_id": r["object_id"], **{key: bool(r[key]) for key in security.PERM_KEYS}}
        for r in conn.execute(
            "SELECT * FROM object_permissions WHERE subject_type = ? AND subject_id = ?",
            (subject_type, subject_id),
        ).fetchall()
    ]
    base["field_permissions"] = [
        {"field_id": r["field_id"], "can_read": bool(r["can_read"]), "can_edit": bool(r["can_edit"])}
        for r in conn.execute(
            "SELECT field_id, can_read, can_edit FROM field_permissions WHERE subject_type = ? AND subject_id = ?",
            (subject_type, subject_id),
        ).fetchall()
    ]
    app_rows = conn.execute(
        "SELECT app_id, can_access FROM app_permissions WHERE subject_type = ? AND subject_id = ?",
        (subject_type, subject_id),
    ).fetchall()
    saved_apps = {r["app_id"]: bool(r["can_access"]) for r in app_rows}
    base["app_permissions"] = []
    for app in _app_catalog(conn, org_id):
        if is_admin:
            can_access = True
        elif is_profile:
            can_access = saved_apps.get(app["id"], True)
        else:
            can_access = saved_apps.get(app["id"], False)
        base["app_permissions"].append({"app_id": app["id"], "can_access": can_access})
    base["tab_permissions"] = [
        {"app_id": r["app_id"], "object_id": r["object_id"], "visibility": r["visibility"]}
        for r in conn.execute(
            "SELECT app_id, object_id, visibility FROM tab_permissions WHERE subject_type = ? AND subject_id = ?",
            (subject_type, subject_id),
        ).fetchall()
    ]
    return base


def profiles_payload(conn, user):
    rows = conn.execute(
        "SELECT id FROM profiles WHERE org_id = ? ORDER BY is_admin DESC, name", (user["org_id"],)
    ).fetchall()
    return {
        "profiles": [serialize_subject_full(conn, user["org_id"], security.SUBJECT_PROFILE, r["id"]) for r in rows],
        "apps": _app_catalog(conn, user["org_id"]),
        "objects": _object_catalog(conn, user["org_id"]),
    }


def permission_sets_payload(conn, user):
    rows = conn.execute("SELECT id FROM permission_sets WHERE org_id = ? ORDER BY name", (user["org_id"],)).fetchall()
    users = conn.execute(
        """SELECT u.id, u.name, u.email, u.active AS user_active, m.active AS membership_active
           FROM tenant_memberships m JOIN users u ON u.id = m.user_id
           WHERE m.org_id = ? AND m.active = 1 AND u.active = 1 ORDER BY u.name""",
        (user["org_id"],),
    ).fetchall()
    return {
        "permission_sets": [serialize_subject_full(conn, user["org_id"], security.SUBJECT_PERMISSION_SET, r["id"]) for r in rows],
        "apps": _app_catalog(conn, user["org_id"]),
        "objects": _object_catalog(conn, user["org_id"]),
        "users": [{"id": u["id"], "name": u["name"], "email": u["email"]} for u in users],
    }


def _clean_name(body, label, max_len=80, required=True):
    value = body.get("name")
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ApiError(400, f"{label} must be text.")
    value = value.strip()
    if required and not value:
        raise ApiError(400, f"{label} is required.")
    if len(value) > max_len:
        raise ApiError(400, f"{label} must be {max_len} characters or fewer.")
    return value


def _clean_description(body, max_len=500):
    value = body.get("description", "")
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ApiError(400, "Description must be text.")
    return value.strip()[:max_len]


def create_subject(conn, user, subject_type, body, clone_from=None):
    body = body if isinstance(body, dict) else {}
    clone_from = clone_from or body.get("clone_from_id") or body.get("clone_from")
    table = _subject_table(subject_type)
    name = _clean_name(body, "Name")
    description = _clean_description(body)
    if conn.execute(
        f"SELECT 1 FROM {table} WHERE org_id = ? AND lower(name) = lower(?)", (user["org_id"], name)
    ).fetchone():
        raise ApiError(400, f"A {subject_type.replace('_', ' ')} named {name} already exists.")
    source = _subject_row(conn, user["org_id"], subject_type, clone_from) if clone_from else None
    new_id = meta.new_id("profile" if subject_type == security.SUBJECT_PROFILE else "ps")
    allow_login = body.get("allow_login", None)
    if allow_login is not None and not isinstance(allow_login, bool):
        raise ApiError(400, "Login allowed must be true or false.")
    if subject_type == security.SUBJECT_PROFILE:
        final_login = allow_login if allow_login is not None else (bool(source["allow_login"]) if source else True)
        conn.execute(
            "INSERT INTO profiles (id, org_id, name, description, is_admin, allow_login) VALUES (?, ?, ?, ?, 0, ?)",
            (new_id, user["org_id"], name, description or (f"Cloned from {source['name']}" if source else ""),
             1 if final_login else 0),
        )
    else:
        conn.execute(
            "INSERT INTO permission_sets (id, org_id, name, description) VALUES (?, ?, ?, ?)",
            (new_id, user["org_id"], name, description or (f"Cloned from {source['name']}" if source else "")),
        )
    if source:
        for row in conn.execute(
            "SELECT * FROM object_permissions WHERE subject_type = ? AND subject_id = ?", (subject_type, clone_from)
        ).fetchall():
            conn.execute(
                """INSERT INTO object_permissions (subject_type, subject_id, object_id, can_create, can_read,
                                                    can_edit, can_delete, view_all, modify_all)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (subject_type, new_id, row["object_id"], row["can_create"], row["can_read"], row["can_edit"],
                 row["can_delete"], row["view_all"], row["modify_all"]),
            )
        for row in conn.execute(
            "SELECT field_id, can_read, can_edit FROM field_permissions WHERE subject_type = ? AND subject_id = ?",
            (subject_type, clone_from),
        ).fetchall():
            conn.execute(
                "INSERT INTO field_permissions (subject_type, subject_id, field_id, can_read, can_edit) VALUES (?, ?, ?, ?, ?)",
                (subject_type, new_id, row["field_id"], row["can_read"], row["can_edit"]),
            )
        for row in conn.execute(
            "SELECT app_id, can_access FROM app_permissions WHERE subject_type = ? AND subject_id = ?",
            (subject_type, clone_from),
        ).fetchall():
            conn.execute(
                "INSERT INTO app_permissions (app_id, subject_type, subject_id, can_access) VALUES (?, ?, ?, ?)",
                (row["app_id"], subject_type, new_id, row["can_access"]),
            )
        for row in conn.execute(
            "SELECT app_id, object_id, visibility FROM tab_permissions WHERE subject_type = ? AND subject_id = ?",
            (subject_type, clone_from),
        ).fetchall():
            conn.execute(
                """INSERT INTO tab_permissions (subject_type, subject_id, app_id, object_id, visibility)
                   VALUES (?, ?, ?, ?, ?)""",
                (subject_type, new_id, row["app_id"], row["object_id"], row["visibility"]),
            )
    audit.log_event(
        conn, user["org_id"], user["id"], f"{subject_type}.create", subject_type, new_id,
        f"Created {subject_type.replace('_', ' ')} {name}" + (f" from {source['name']}" if source else ""),
    )
    return serialize_subject_full(conn, user["org_id"], subject_type, new_id)


def update_subject(conn, user, subject_type, subject_id, body):
    body = body if isinstance(body, dict) else {}
    row = _subject_row(conn, user["org_id"], subject_type, subject_id)
    is_profile = subject_type == security.SUBJECT_PROFILE
    if is_profile and row["is_admin"]:
        raise ApiError(400, "The System Administrator profile is locked and cannot be changed.")
    table = _subject_table(subject_type)
    name = _clean_name(body, "Name", required=False) or row["name"]
    description = _clean_description(body) if "description" in body else row["description"]
    if conn.execute(
        f"SELECT 1 FROM {table} WHERE org_id = ? AND lower(name) = lower(?) AND id != ?",
        (user["org_id"], name, subject_id),
    ).fetchone():
        raise ApiError(400, f"A {subject_type.replace('_', ' ')} named {name} already exists.")
    conn.execute(f"UPDATE {table} SET name = ?, description = ? WHERE id = ?", (name, description, subject_id))

    if is_profile and "allow_login" in body:
        allow_login = body.get("allow_login")
        if not isinstance(allow_login, bool):
            raise ApiError(400, "Login allowed must be true or false.")
        conn.execute("UPDATE profiles SET allow_login = ? WHERE id = ?", (1 if allow_login else 0, subject_id))
        if not allow_login:
            conn.execute(
                """DELETE FROM sessions WHERE active_org_id = ? AND user_id IN (
                       SELECT user_id FROM tenant_memberships WHERE org_id = ? AND profile_id = ?)""",
                (user["org_id"], user["org_id"], subject_id),
            )

    if "object_permissions" in body:
        grants = body.get("object_permissions")
        if not isinstance(grants, list):
            raise ApiError(400, "object_permissions must be a list.")
        clean = {}
        for item in grants:
            if not isinstance(item, dict):
                raise ApiError(400, "Each object permission must be an object.")
            obj = meta.get_object_by_id(conn, str(item.get("object_id") or ""))
            if not obj or obj["org_id"] != user["org_id"]:
                raise ApiError(400, "One of the selected objects does not exist.")
            clean[obj["id"]] = security.normalize_object_grant(item)
        conn.execute(
            "DELETE FROM object_permissions WHERE subject_type = ? AND subject_id = ?", (subject_type, subject_id)
        )
        for object_id, grant in clean.items():
            if any(grant.values()):
                conn.execute(
                    """INSERT INTO object_permissions (subject_type, subject_id, object_id, can_create, can_read,
                                                        can_edit, can_delete, view_all, modify_all)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (subject_type, subject_id, object_id, int(grant["can_create"]), int(grant["can_read"]),
                     int(grant["can_edit"]), int(grant["can_delete"]), int(grant["view_all"]),
                     int(grant["modify_all"])),
                )

    if "field_permissions" in body:
        grants = body.get("field_permissions")
        if not isinstance(grants, list):
            raise ApiError(400, "field_permissions must be a list.")
        clean = {}
        for item in grants:
            if not isinstance(item, dict):
                raise ApiError(400, "Each field permission must be an object.")
            field = conn.execute(
                """SELECT f.id, f.type, f.readonly FROM fields f JOIN objects o ON o.id = f.object_id
                   WHERE f.id = ? AND o.org_id = ?""",
                (str(item.get("field_id") or ""), user["org_id"]),
            ).fetchone()
            if not field:
                raise ApiError(400, "One of the selected fields does not exist.")
            protected = bool(field["readonly"]) or field["type"] in meta.READONLY_TYPES
            can_edit = bool(item.get("can_edit")) and not protected
            can_read = bool(item.get("can_read")) or can_edit
            clean[field["id"]] = {"can_read": can_read, "can_edit": can_edit}
        conn.execute(
            "DELETE FROM field_permissions WHERE subject_type = ? AND subject_id = ?", (subject_type, subject_id)
        )
        for field_id, grant in clean.items():
            if grant["can_read"]:
                conn.execute(
                    "INSERT INTO field_permissions (subject_type, subject_id, field_id, can_read, can_edit) VALUES (?, ?, ?, ?, ?)",
                    (subject_type, subject_id, field_id, int(grant["can_read"]), int(grant["can_edit"])),
                )

    if "app_permissions" in body:
        grants = body.get("app_permissions")
        if not isinstance(grants, list):
            raise ApiError(400, "app_permissions must be a list.")
        clean = {}
        for item in grants:
            if not isinstance(item, dict):
                raise ApiError(400, "Each app permission must be an object.")
            app_id = str(item.get("app_id") or "")
            if not conn.execute(
                "SELECT 1 FROM apps WHERE id = ? AND org_id = ?", (app_id, user["org_id"])
            ).fetchone():
                raise ApiError(400, "One of the selected apps does not exist.")
            can_access = item.get("can_access", True)
            if not isinstance(can_access, bool):
                raise ApiError(400, "App access must be true or false.")
            clean[app_id] = can_access
        conn.execute(
            "DELETE FROM app_permissions WHERE subject_type = ? AND subject_id = ?", (subject_type, subject_id)
        )
        for app_id, can_access in clean.items():
            if subject_type == security.SUBJECT_PERMISSION_SET and not can_access:
                continue
            conn.execute(
                "INSERT INTO app_permissions (app_id, subject_type, subject_id, can_access) VALUES (?, ?, ?, ?)",
                (app_id, subject_type, subject_id, 1 if can_access else 0),
            )

    if "tab_permissions" in body:
        grants = body.get("tab_permissions")
        if not isinstance(grants, list):
            raise ApiError(400, "tab_permissions must be a list.")
        clean = {}
        for item in grants:
            if not isinstance(item, dict):
                raise ApiError(400, "Each tab permission must be an object.")
            app_id = str(item.get("app_id") or "")
            object_id = str(item.get("object_id") or "")
            visibility = str(item.get("visibility") or "DEFAULT_ON").upper()
            if visibility not in VISIBILITIES:
                raise ApiError(400, "Tab visibility must be DEFAULT_ON, DEFAULT_OFF, or HIDDEN.")
            if not conn.execute("SELECT 1 FROM apps WHERE id = ? AND org_id = ?", (app_id, user["org_id"])).fetchone():
                raise ApiError(400, "One of the selected apps does not exist.")
            if not conn.execute("SELECT 1 FROM objects WHERE id = ? AND org_id = ?", (object_id, user["org_id"])).fetchone():
                raise ApiError(400, "One of the selected tabs does not exist.")
            clean[(app_id, object_id)] = visibility
        conn.execute(
            "DELETE FROM tab_permissions WHERE subject_type = ? AND subject_id = ?", (subject_type, subject_id)
        )
        for (app_id, object_id), visibility in clean.items():
            if subject_type == security.SUBJECT_PERMISSION_SET and visibility != "DEFAULT_ON":
                continue
            conn.execute(
                """INSERT INTO tab_permissions (subject_type, subject_id, app_id, object_id, visibility)
                   VALUES (?, ?, ?, ?, ?)""",
                (subject_type, subject_id, app_id, object_id, visibility),
            )

    if subject_type == security.SUBJECT_PERMISSION_SET and "user_ids" in body:
        user_ids = body.get("user_ids")
        if not isinstance(user_ids, list):
            raise ApiError(400, "user_ids must be a list.")
        clean_ids = sorted({str(item) for item in user_ids})
        conn.execute(
            """DELETE FROM membership_permission_sets WHERE permission_set_id = ? AND membership_id IN (
                   SELECT id FROM tenant_memberships WHERE org_id = ?)""",
            (subject_id, user["org_id"]),
        )
        for target_user_id in clean_ids:
            membership = conn.execute(
                """SELECT m.id FROM tenant_memberships m JOIN users u ON u.id = m.user_id
                   WHERE m.org_id = ? AND m.user_id = ? AND m.active = 1 AND u.active = 1""",
                (user["org_id"], target_user_id),
            ).fetchone()
            if not membership:
                raise ApiError(400, "Choose active users in this tenant.")
            conn.execute(
                "INSERT OR IGNORE INTO membership_permission_sets (membership_id, permission_set_id) VALUES (?, ?)",
                (membership["id"], subject_id),
            )

    audit.log_event(
        conn, user["org_id"], user["id"], f"{subject_type}.update", subject_type, subject_id, f"Updated {name}"
    )
    return serialize_subject_full(conn, user["org_id"], subject_type, subject_id)


def delete_subject(conn, user, subject_type, subject_id):
    row = _subject_row(conn, user["org_id"], subject_type, subject_id)
    if subject_type == security.SUBJECT_PROFILE:
        if row["is_admin"]:
            raise ApiError(400, "The System Administrator profile is locked and cannot be deleted.")
        assigned = conn.execute(
            """SELECT COUNT(*) AS n FROM tenant_memberships WHERE org_id = ? AND profile_id = ?""",
            (user["org_id"], subject_id),
        ).fetchone()["n"] + conn.execute(
            "SELECT COUNT(*) AS n FROM users WHERE org_id = ? AND profile_id = ?", (user["org_id"], subject_id)
        ).fetchone()["n"]
        if assigned:
            raise ApiError(400, "Reassign users to another profile before deleting this profile.")
        conn.execute("DELETE FROM layout_assignments WHERE org_id = ? AND profile_id = ?", (user["org_id"], subject_id))
        conn.execute("DELETE FROM profiles WHERE id = ?", (subject_id,))
    else:
        conn.execute(
            """DELETE FROM membership_permission_sets WHERE permission_set_id = ? AND membership_id IN (
                   SELECT id FROM tenant_memberships WHERE org_id = ?)""",
            (subject_id, user["org_id"]),
        )
        conn.execute("DELETE FROM permission_sets WHERE id = ?", (subject_id,))
    for table in ("object_permissions", "field_permissions", "app_permissions", "tab_permissions"):
        conn.execute(f"DELETE FROM {table} WHERE subject_type = ? AND subject_id = ?", (subject_type, subject_id))
    audit.log_event(
        conn, user["org_id"], user["id"], f"{subject_type}.delete", subject_type, subject_id, f"Deleted {row['name']}"
    )
    return {"ok": True, "deleted": subject_id}


# ------------------------------------------------------------------- roles

def _role_items(conn, org_id):
    rows = conn.execute("SELECT * FROM roles WHERE org_id = ? ORDER BY name", (org_id,)).fetchall()
    counts = {
        r["role_id"]: r["n"]
        for r in conn.execute(
            "SELECT role_id, COUNT(*) AS n FROM tenant_memberships WHERE org_id = ? GROUP BY role_id", (org_id,)
        ).fetchall()
    }
    return [{"id": r["id"], "name": r["name"], "description": r["description"], "parent_id": r["parent_id"],
             "user_count": counts.get(r["id"], 0)} for r in rows]


def roles_payload(conn, user):
    users = conn.execute(
        """SELECT u.id, u.name, u.email, u.active AS user_active, m.active AS membership_active, m.role_id
           FROM tenant_memberships m JOIN users u ON u.id = m.user_id
           WHERE m.org_id = ? ORDER BY u.name""",
        (user["org_id"],),
    ).fetchall()
    return {
        "roles": _role_items(conn, user["org_id"]),
        "users": [{"id": u["id"], "name": u["name"], "email": u["email"], "role_id": u["role_id"],
                   "active": bool(u["user_active"] and u["membership_active"])} for u in users],
    }


def _role_row(conn, org_id, role_id):
    row = conn.execute("SELECT * FROM roles WHERE id = ? AND org_id = ?", (role_id, org_id)).fetchone()
    if not row:
        raise ApiError(404, "Role not found.")
    return row


def _clean_role_body(conn, org_id, body, existing=None):
    name = _clean_name(body, "Role name", required=existing is None) or existing["name"]
    if conn.execute(
        "SELECT 1 FROM roles WHERE org_id = ? AND lower(name) = lower(?) AND id != ?",
        (org_id, name, existing["id"] if existing else ""),
    ).fetchone():
        raise ApiError(400, f"A role named {name} already exists.")
    if "description" in body:
        description = _clean_description(body)
    else:
        description = existing["description"] if existing else ""
    parent_id = body.get("parent_id", existing["parent_id"] if existing else None)
    parent_id = str(parent_id).strip() if parent_id else None
    if parent_id:
        parent = _role_row(conn, org_id, parent_id)
        if existing and parent["id"] == existing["id"]:
            raise ApiError(400, "A role cannot report to itself.")
        if existing:
            current = parent["id"]
            seen = set()
            while current:
                if current == existing["id"]:
                    raise ApiError(400, "A role cannot report to one of its children.")
                if current in seen:
                    break
                seen.add(current)
                row = conn.execute("SELECT parent_id FROM roles WHERE id = ?", (current,)).fetchone()
                current = row["parent_id"] if row else None
    return name, description, parent_id


def create_role(conn, user, body):
    body = body if isinstance(body, dict) else {}
    name, description, parent_id = _clean_role_body(conn, user["org_id"], body)
    role_id = meta.new_id("role")
    conn.execute(
        "INSERT INTO roles (id, org_id, name, parent_id, description) VALUES (?, ?, ?, ?, ?)",
        (role_id, user["org_id"], name, parent_id, description),
    )
    audit.log_event(conn, user["org_id"], user["id"], "role.create", "role", role_id, f"Created role {name}")
    return next(r for r in _role_items(conn, user["org_id"]) if r["id"] == role_id)


def update_role(conn, user, role_id, body):
    body = body if isinstance(body, dict) else {}
    existing = _role_row(conn, user["org_id"], role_id)
    name, description, parent_id = _clean_role_body(conn, user["org_id"], body, existing)
    conn.execute(
        "UPDATE roles SET name = ?, description = ?, parent_id = ? WHERE id = ?",
        (name, description, parent_id, role_id),
    )
    audit.log_event(conn, user["org_id"], user["id"], "role.update", "role", role_id, f"Updated role {name}")
    return next(r for r in _role_items(conn, user["org_id"]) if r["id"] == role_id)


def delete_role(conn, user, role_id):
    row = _role_row(conn, user["org_id"], role_id)
    if conn.execute("SELECT 1 FROM roles WHERE parent_id = ? AND org_id = ?", (role_id, user["org_id"])).fetchone():
        raise ApiError(400, "Move child roles before deleting this role.")
    if conn.execute(
        "SELECT 1 FROM tenant_memberships WHERE org_id = ? AND role_id = ?", (user["org_id"], role_id)
    ).fetchone() or conn.execute(
        "SELECT 1 FROM users WHERE org_id = ? AND role_id = ?", (user["org_id"], role_id)
    ).fetchone():
        raise ApiError(400, "Reassign users before deleting this role.")
    if conn.execute(
        """SELECT 1 FROM sharing_rules WHERE org_id = ?
           AND (shared_to_role_id = ? OR (rule_type = 'owner' AND criteria = ?))""",
        (user["org_id"], role_id, role_id),
    ).fetchone():
        raise ApiError(400, "This role is used by a sharing rule. Remove that rule first.")
    conn.execute("DELETE FROM roles WHERE id = ?", (role_id,))
    audit.log_event(conn, user["org_id"], user["id"], "role.delete", "role", role_id, f"Deleted role {row['name']}")
    return {"ok": True, "deleted": role_id}


# ----------------------------------------------------------- relationships

def list_relationships(conn, user):
    org_id = user["org_id"]
    objects = {r["api_name"]: r for r in conn.execute(
        "SELECT id, api_name, label, plural_label, kind FROM objects WHERE org_id = ? AND archived_at IS NULL",
        (org_id,),
    ).fetchall()}
    rows = conn.execute(
        """SELECT f.id, f.api_name AS field_api, f.label, f.type AS relationship_type, f.delete_rule,
                  f.reference_to, f.is_system, o.api_name AS source_object_api, o.label AS source_object_label
           FROM fields f JOIN objects o ON o.id = f.object_id
           WHERE o.org_id = ? AND o.archived_at IS NULL AND f.type IN ('lookup', 'master_detail', 'one_to_one')
           ORDER BY o.sort_order, f.sort_order, f.label""",
        (org_id,),
    ).fetchall()
    rels = []
    for r in rows:
        target = r["reference_to"]
        if target == meta.USER_TARGET:
            target_label = "User"
        else:
            target_obj = objects.get(target)
            target_label = target_obj["label"] if target_obj else target
        rels.append({
            "id": r["id"], "field_id": r["id"], "field_api": r["field_api"], "label": r["label"],
            "relationship_type": r["relationship_type"],
            "type_label": {"lookup": "Lookup", "master_detail": "Master-Detail", "one_to_one": "One-to-One"}.get(
                r["relationship_type"], r["relationship_type"]),
            "delete_rule": r["delete_rule"], "reference_to": target, "target_label": target_label,
            "source_object_api": r["source_object_api"], "source_object_label": r["source_object_label"],
            "is_system": bool(r["is_system"]),
        })
    return {
        "relationships": rels,
        "objects": [{"api_name": o["api_name"], "label": o["label"]} for o in objects.values()],
    }


def _unique_field_api(conn, object_id, base):
    base = "".join(ch for ch in str(base) if ch.isalnum() or ch == "_") or "Link"
    if base[0].isdigit():
        base = "X" + base
    if base.endswith("__c"):
        base = base[:-3]
    base = base[:52]
    candidate = base + "__c"
    index = 2
    while conn.execute(
        "SELECT 1 FROM fields WHERE object_id = ? AND api_name = ?", (object_id, candidate)
    ).fetchone():
        candidate = f"{base}{index}__c"
        index += 1
    return meta.normalize_custom_api_name(candidate, "Field API name")


def _add_relationship_field(conn, obj, target, label, rel_type, api_name=None, delete_rule=None):
    if api_name:
        api = meta.normalize_custom_api_name(api_name, "Field API name")
        if conn.execute(
            "SELECT 1 FROM fields WHERE object_id = ? AND api_name = ?", (obj["id"], api)
        ).fetchone():
            raise ApiError(400, f"A field with API name {api} already exists on {obj['label']}.")
    else:
        prefix = target["api_name"] if target else "User"
        base = prefix.replace("__c", "") + "_" + label.replace(" ", "_")
        api = _unique_field_api(conn, obj["id"], base)
    rule = delete_rule or ("cascade" if rel_type == "master_detail" else "restrict")
    if rule not in ("restrict", "cascade", "set_null"):
        raise ApiError(400, "Delete rule must be restrict, cascade, or set_null.")
    if rel_type == "master_detail" and rule == "set_null":
        raise ApiError(400, "Master-detail relationships cannot use set_null.")
    return meta.create_field_definition(
        conn, obj["id"], label=label, api_name=api, ftype=rel_type,
        required=rel_type in ("master_detail", "one_to_one"),
        reference_to=target["api_name"] if target else meta.USER_TARGET,
        delete_rule=rule, reference_cardinality="one_to_one" if rel_type == "one_to_one" else "many_to_one",
        description="", layout_object=obj,
    )


def create_relationship(conn, user, body):
    body = body if isinstance(body, dict) else {}
    org_id = user["org_id"]
    source_api = str(body.get("source_object_api") or "").strip()
    target_api = str(body.get("target_object_api") or "").strip()
    rel_type = str(body.get("relationship_type") or "lookup").strip()
    if rel_type not in RELATIONSHIP_TYPES:
        raise ApiError(400, "Relationship type must be lookup, master_detail, one_to_one, or many_to_many.")
    source = meta.get_object_by_api(conn, source_api, org_id)
    if not source or source["archived_at"]:
        raise ApiError(400, "Choose a valid source object.")
    if target_api == meta.USER_TARGET:
        target = None
        target_label = "User"
    else:
        target = meta.get_object_by_api(conn, target_api, org_id)
        if not target or target["archived_at"]:
            raise ApiError(400, "Choose a valid target object.")
        target_label = target["label"]
        if target["id"] == source["id"]:
            raise ApiError(400, "A relationship cannot reference its own object.")
    label = str(body.get("label") or target_label or "").strip()
    if not label:
        raise ApiError(400, "Relationship label is required.")
    if len(label) > 80:
        raise ApiError(400, "Relationship label must be 80 characters or fewer.")
    api_name = str(body.get("api_name") or "").strip() or None

    if rel_type == "many_to_many":
        junction_api = str(body.get("junction_object_api") or "").strip()
        if not junction_api:
            raise ApiError(400, "Choose a junction object for a many-to-many relationship.")
        junction = meta.get_object_by_api(conn, junction_api, org_id)
        if not junction or junction["archived_at"]:
            raise ApiError(400, "Choose a valid junction object.")
        if junction["id"] in (source["id"], target["id"]):
            raise ApiError(400, "The junction object must be different from the source and target objects.")
        first = _add_relationship_field(
            conn, junction, source, source["label"], "master_detail",
            api_name=_unique_field_api(conn, junction["id"], source["api_name"].replace("__c", "") + "_Rel"),
            delete_rule="cascade",
        )
        second = _add_relationship_field(
            conn, junction, target, target["label"], "master_detail",
            api_name=_unique_field_api(conn, junction["id"], target["api_name"].replace("__c", "") + "_Rel"),
            delete_rule="cascade",
        )
        audit.log_event(
            conn, org_id, user["id"], "relationship.create", junction["api_name"], first["id"],
            f"Created many-to-many relationship {source['label']} <-> {target['label']} through {junction['label']}",
        )
        return {
            "ok": True, "relationship_type": "many_to_many",
            "fields": [meta.serialize_field(first), meta.serialize_field(second)],
            "junction_object_api": junction["api_name"],
        }

    field = _add_relationship_field(
        conn, source, target, label, rel_type, api_name=api_name, delete_rule=body.get("delete_rule"),
    )
    audit.log_event(
        conn, org_id, user["id"], "relationship.create", source["api_name"], field["id"],
        f"Added {rel_type} field {field['api_name']} to {source['label']}",
    )
    return {"ok": True, "relationship_type": rel_type, "field": meta.serialize_field(field)}


# ----------------------------------------------------------- login history

def record_login(conn, org_id, user_id, identifier, success, reason="", ip_address="", user_agent=""):
    conn.execute(
        """INSERT INTO login_history (id, org_id, user_id, identifier, success, failure_reason,
                                        ip_address, user_agent, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (meta.new_id("login"), org_id, user_id, str(identifier or "")[:200], 1 if success else 0,
         str(reason or "")[:200], str(ip_address or "")[:80], str(user_agent or "")[:300], now_iso()),
    )


def login_history_payload(conn, user, limit=100):
    rows = conn.execute(
        """SELECT h.*, u.name AS user_name, u.email AS user_email
           FROM login_history h LEFT JOIN users u ON u.id = h.user_id
           WHERE h.org_id = ? OR h.org_id IS NULL
           ORDER BY h.created_at DESC, h.rowid DESC LIMIT ?""",
        (user["org_id"], limit),
    ).fetchall()
    return {"attempts": [{
        "id": r["id"], "identifier": r["identifier"], "success": bool(r["success"]),
        "failure_reason": r["failure_reason"], "ip_address": r["ip_address"], "user_agent": r["user_agent"],
        "created_at": r["created_at"],
        "user": {"id": r["user_id"], "name": r["user_name"], "email": r["user_email"]} if r["user_id"] else None,
    } for r in rows]}


# --------------------------------------------------------------- mail setup

def _smtp_settings(raw=None):
    env = raw if raw is not None else os.environ
    host = str(env.get("SMTP_HOST") or "").strip()
    try:
        port = int(env.get("SMTP_PORT") or 587)
    except (TypeError, ValueError):
        port = 587
    username = str(env.get("SMTP_USERNAME") or env.get("SMTP_USER") or "").strip()
    password = str(env.get("SMTP_PASSWORD") or env.get("SMTP_PASS") or "")
    from_address = str(env.get("SMTP_FROM") or "").strip()
    if not from_address and "@" in username:
        from_address = username
    secure_raw = str(env.get("SMTP_SECURE") or "").strip().lower()
    if secure_raw:
        secure = secure_raw in ("1", "true", "yes", "on", "ssl", "tls")
    else:
        secure = port == 465
    return {
        "host": host, "port": port, "username": username, "password": password,
        "from_address": from_address, "secure": secure,
        "configured": bool(host and from_address),
    }


def security_settings_payload():
    settings = _smtp_settings()
    return {
        "smtp_configured": settings["configured"],
        "smtp_host": settings["host"],
        "smtp_port": settings["port"],
        "smtp_secure": settings["secure"],
        "smtp_from": settings["from_address"],
        "smtp_username_set": bool(settings["username"]),
        "smtp_password_set": bool(settings["password"]),
        "required_env": ["SMTP_HOST", "SMTP_PORT", "SMTP_USERNAME", "SMTP_PASSWORD", "SMTP_FROM", "SMTP_SECURE"],
    }


def send_test_email(conn, user):
    settings = _smtp_settings()
    if not settings["configured"]:
        raise ApiError(503, "SMTP is not configured. Set SMTP_HOST, SMTP_PORT, SMTP_FROM, SMTP_USERNAME, and SMTP_PASSWORD on the server.")
    message = EmailMessage()
    message["Subject"] = "Gemnava CRM SMTP test"
    message["From"] = settings["from_address"]
    message["To"] = user["email"]
    message.set_content(
        "This is a test email from Gemnava CRM.\n\n"
        f"Signed in user: {user['name']} ({user['email']})\n"
        "If you received this message, the server mail settings work.\n"
    )
    try:
        if settings["secure"]:
            client = smtplib.SMTP_SSL(settings["host"], settings["port"], timeout=15)
        else:
            client = smtplib.SMTP(settings["host"], settings["port"], timeout=15)
        with client:
            client.ehlo()
            if not settings["secure"] and client.has_extn("starttls"):
                client.starttls()
                client.ehlo()
            if settings["username"]:
                client.login(settings["username"], settings["password"])
            client.send_message(message)
    except smtplib.SMTPAuthenticationError:
        raise ApiError(502, "SMTP authentication failed. Check SMTP_USERNAME and SMTP_PASSWORD.")
    except (smtplib.SMTPException, OSError) as exc:
        raise ApiError(502, f"SMTP test failed ({exc.__class__.__name__}). Check the server SMTP settings.")
    audit.log_event(conn, user["org_id"], user["id"], "security.smtp_test", "smtp", settings["host"],
                    f"Sent SMTP test email to {user['email']}")
    return {"ok": True, "message": f"Test email sent to {user['email']}."}
