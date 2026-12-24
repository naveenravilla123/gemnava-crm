"""Salesforce-style authorization for GemNava CRM.

The model has five layers:
1. Tenant membership: each user has one profile, one role, and any number of
   permission sets per tenant. The session holds the active tenant.
2. Object permissions: create, read, edit, delete, view all, modify all.
3. Field permissions (field-level security): read and edit for each field.
4. Record access: owner, org-wide default, manual share, sharing rules, hierarchy.
5. Protected fields: formula, auto-number, and read-only fields never edit.
"""

import json

from . import formulas

SUBJECT_PROFILE = "profile"
SUBJECT_PERMISSION_SET = "permission_set"
SUBJECT_TYPES = (SUBJECT_PROFILE, SUBJECT_PERMISSION_SET)

PERM_KEYS = (
    "can_create",
    "can_read",
    "can_edit",
    "can_delete",
    "view_all",
    "modify_all",
)


def load_user(conn, user_id, org_id=None):
    """Return a user view for one tenant membership, or None.

    The returned mapping keeps the fields used across the app (org_id,
    profile_id, role_id, name, active) and adds membership_id.
    """
    user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not user:
        return None
    memberships = conn.execute(
        """SELECT m.*, p.name AS profile_name, p.is_admin AS profile_is_admin, p.allow_login AS profile_allow_login,
                  r.name AS role_name
           FROM tenant_memberships m
           JOIN profiles p ON p.id = m.profile_id
           LEFT JOIN roles r ON r.id = m.role_id
           WHERE m.user_id = ? ORDER BY m.created_at, m.id""",
        (user_id,),
    ).fetchall()
    if not memberships:
        return None
    active = [m for m in memberships if m["active"]]
    chosen = None
    if org_id:
        chosen = next((m for m in active if m["org_id"] == org_id), None)
        if not chosen:
            return None
    else:
        chosen = next((m for m in active if m["org_id"] == user["org_id"]), None)
        if not chosen and active:
            chosen = active[0]
    if not chosen:
        return None
    return {
        "id": user["id"],
        "name": user["name"],
        "email": user["email"],
        "title": user["title"] if "title" in user.keys() else "",
        "active": user["active"],
        "is_platform_admin": bool(user["is_platform_admin"]) if "is_platform_admin" in user.keys() else False,
        "home_org_id": user["org_id"],
        "org_id": chosen["org_id"],
        "membership_id": chosen["id"],
        "membership_active": bool(chosen["active"]),
        "profile_id": chosen["profile_id"],
        "role_id": chosen["role_id"],
        "profile_name": chosen["profile_name"],
        "profile_is_admin": chosen["profile_is_admin"],
        "profile_allow_login": bool(chosen["profile_allow_login"]) if "profile_allow_login" in chosen.keys() else True,
        "role_name": chosen["role_name"] or "",
        "memberships": [
            {"org_id": m["org_id"], "membership_id": m["id"], "profile_id": m["profile_id"],
             "role_id": m["role_id"], "profile_name": m["profile_name"], "role_name": m["role_name"] or "",
             "active": bool(m["active"]), "profile_is_admin": bool(m["profile_is_admin"]),
             "profile_allow_login": bool(m["profile_allow_login"]) if "profile_allow_login" in m.keys() else True}
            for m in memberships
        ],
    }


def assigned_permission_set_ids(conn, user):
    rows = conn.execute(
        "SELECT permission_set_id FROM membership_permission_sets WHERE membership_id = ?",
        (user["membership_id"],),
    ).fetchall()
    return [row["permission_set_id"] for row in rows]


def is_admin(user):
    return bool(user["profile_is_admin"])


def normalize_object_grant(values):
    """Apply the simple implication rules used across the app.

    Any object right implies Read. Modify All implies View All.
    """
    grant = {key: bool(values.get(key, False)) for key in PERM_KEYS}
    if grant["modify_all"]:
        grant["view_all"] = True
    if any(grant[key] for key in ("can_create", "can_edit", "can_delete", "view_all", "modify_all")):
        grant["can_read"] = True
    return grant


def empty_object_grant():
    return {key: False for key in PERM_KEYS}


def full_object_grant():
    return {key: True for key in PERM_KEYS}


def _subjects_for_user(conn, user):
    subjects = [(SUBJECT_PROFILE, user["profile_id"])]
    for permission_set_id in assigned_permission_set_ids(conn, user):
        subjects.append((SUBJECT_PERMISSION_SET, permission_set_id))
    return subjects


def effective_object_permission(conn, user, obj):
    """Union the base profile grant with all assigned permission sets."""
    if is_admin(user):
        return full_object_grant()
    if obj["org_id"] != user["org_id"]:
        return empty_object_grant()

    raw = empty_object_grant()
    for subject_type, subject_id in _subjects_for_user(conn, user):
        row = conn.execute(
            """
            SELECT can_create, can_read, can_edit, can_delete, view_all, modify_all
            FROM object_permissions
            WHERE subject_type = ? AND subject_id = ? AND object_id = ?
            """,
            (subject_type, subject_id, obj["id"]),
        ).fetchone()
        if not row:
            continue
        for key in PERM_KEYS:
            raw[key] = raw[key] or bool(row[key])
    return normalize_object_grant(raw)


def _field_is_protected(field):
    readonly = bool(field["readonly"]) if "readonly" in field.keys() else False
    return readonly or field["type"] in ("formula", "autonumber")


def effective_field_permissions(conn, user, obj, fields, obj_perm=None):
    """Return {field_id: {can_read, can_edit}} after object and field checks."""
    obj_perm = obj_perm or effective_object_permission(conn, user, obj)
    result = {}

    if is_admin(user):
        for field in fields:
            protected = _field_is_protected(field)
            result[field["id"]] = {"can_read": True, "can_edit": not protected}
        return result

    raw = {field["id"]: {"can_read": False, "can_edit": False} for field in fields}
    for subject_type, subject_id in _subjects_for_user(conn, user):
        rows = conn.execute(
            """
            SELECT fp.field_id, fp.can_read, fp.can_edit
            FROM field_permissions fp
            JOIN fields f ON f.id = fp.field_id
            WHERE fp.subject_type = ? AND fp.subject_id = ? AND f.object_id = ?
            """,
            (subject_type, subject_id, obj["id"]),
        ).fetchall()
        for row in rows:
            if row["field_id"] not in raw:
                continue
            raw[row["field_id"]]["can_read"] = raw[row["field_id"]]["can_read"] or bool(row["can_read"])
            raw[row["field_id"]]["can_edit"] = raw[row["field_id"]]["can_edit"] or bool(row["can_edit"])

    for field in fields:
        field_id = field["id"]
        # Edit implies read. Both still require the matching object right.
        raw_read = raw[field_id]["can_read"] or raw[field_id]["can_edit"]
        raw_edit = raw[field_id]["can_edit"] and not _field_is_protected(field)
        result[field_id] = {
            "can_read": bool(obj_perm["can_read"] and raw_read),
            "can_edit": bool(obj_perm["can_edit"] and raw_edit),
        }
    return result


def effective_tab_visible(conn, user, app_id, object_id):
    """Return True when a user can see an app tab.

    Profile tab visibility defaults to DEFAULT_ON. HIDDEN always hides the tab.
    DEFAULT_OFF hides it unless an assigned permission set grants DEFAULT_ON.
    """
    if is_admin(user):
        return True
    profile_row = conn.execute(
        "SELECT visibility FROM tab_permissions WHERE subject_type = 'profile' AND subject_id = ? AND app_id = ? AND object_id = ?",
        (user["profile_id"], app_id, object_id),
    ).fetchone()
    profile_visibility = profile_row["visibility"] if profile_row else "DEFAULT_ON"
    if profile_visibility == "HIDDEN":
        return False
    if profile_visibility == "DEFAULT_ON":
        return True
    for permission_set_id in assigned_permission_set_ids(conn, user):
        row = conn.execute(
            """SELECT visibility FROM tab_permissions
               WHERE subject_type = 'permission_set' AND subject_id = ? AND app_id = ? AND object_id = ?""",
            (permission_set_id, app_id, object_id),
        ).fetchone()
        if row and row["visibility"] == "DEFAULT_ON":
            return True
    return False


def role_ancestors(conn, role_id):
    """Return every role above role_id (strict ancestors)."""
    ancestors = set()
    current = role_id
    while current:
        row = conn.execute("SELECT parent_id FROM roles WHERE id = ?", (current,)).fetchone()
        if not row or not row["parent_id"]:
            break
        parent = row["parent_id"]
        if parent in ancestors:
            break
        ancestors.add(parent)
        current = parent
    return ancestors


def _owner_role_id(conn, owner_id, org_id):
    row = conn.execute(
        "SELECT role_id FROM tenant_memberships WHERE user_id = ? AND org_id = ?", (owner_id, org_id)
    ).fetchone()
    return row["role_id"] if row else None


def _sharing_rule_access(conn, user, obj, record):
    """Evaluate active sharing rules. Return 'edit', 'read', or None."""
    rules = conn.execute(
        "SELECT * FROM sharing_rules WHERE object_id = ? AND org_id = ? AND active = 1", (obj["id"], obj["org_id"])
    ).fetchall()
    if not rules:
        return None
    try:
        data = json.loads(record["data"] or "{}")
    except ValueError:
        data = {}
    best = None
    user_roles = {user["role_id"]} | role_ancestors(conn, user["role_id"]) if user["role_id"] else set()
    for rule in rules:
        target_ok = False
        if rule["shared_to_user_id"]:
            target_ok = rule["shared_to_user_id"] == user["id"]
        elif rule["shared_to_role_id"]:
            include_subordinates = bool(rule["include_subordinates"]) if "include_subordinates" in rule.keys() else True
            if include_subordinates:
                target_ok = rule["shared_to_role_id"] in user_roles
            else:
                target_ok = rule["shared_to_role_id"] == user["role_id"]
        if not target_ok:
            continue
        matched = False
        if rule["rule_type"] == "owner":
            owner_role = _owner_role_id(conn, record["owner_id"], obj["org_id"])
            matched = bool(rule["criteria"]) and owner_role == rule["criteria"]
        else:
            matched = formulas.evaluate_condition(rule["criteria"], data)
        if matched:
            if rule["access"] == "edit":
                return "edit"
            best = "read"
    return best


def record_access(conn, user, obj, record, obj_perm=None):
    """Return the current user's access to one record.

    - System Administrator, View All, and public org-wide defaults grant read.
    - Owners and explicit shares grant edit when the user has object Edit.
    - Sharing rules (owner-based or criteria-based) grant read or edit.
    - Role hierarchy grants access to records owned by lower roles when enabled.
      For a private object, a manager gets read-only access through hierarchy.
    - Delete needs object Delete plus the same record-level management right.
    """
    obj_perm = obj_perm or effective_object_permission(conn, user, obj)
    denied = {"can_read": False, "can_edit": False, "can_delete": False, "can_share": False}
    if not obj_perm["can_read"]:
        return denied
    if obj["org_id"] != user["org_id"]:
        return denied

    owner_id = record["owner_id"]
    is_owner = owner_id == user["id"]
    share_row = conn.execute(
        "SELECT access FROM record_shares WHERE record_id = ? AND user_id = ?",
        (record["id"], user["id"]),
    ).fetchone()
    shared_access = share_row["access"] if share_row else None
    owd = obj["owd"]
    rule_access = _sharing_rule_access(conn, user, obj, record)

    hierarchy = False
    if obj["grant_hierarchy"] and not is_owner:
        owner_role = _owner_role_id(conn, owner_id, obj["org_id"])
        if owner_role and user["role_id"]:
            # A manager sees records owned by roles below their own role.
            hierarchy = user["role_id"] in role_ancestors(conn, owner_role)

    broad_read = bool(obj_perm["view_all"] or obj_perm["modify_all"])
    can_read = bool(
        broad_read or owd in ("read", "edit") or is_owner or shared_access or hierarchy or rule_access
    )
    if not can_read:
        return denied

    manage = bool(
        obj_perm["modify_all"]
        or owd == "edit"
        or is_owner
        or shared_access == "edit"
        or rule_access == "edit"
        or (hierarchy and owd == "edit")
    )
    can_edit = bool(obj_perm["can_edit"] and manage)
    can_delete = bool(obj_perm["can_delete"] and manage)
    can_share = bool(obj_perm["modify_all"] or (is_owner and obj_perm["can_edit"]))
    return {
        "can_read": True,
        "can_edit": can_edit,
        "can_delete": can_delete,
        "can_share": can_share,
    }
