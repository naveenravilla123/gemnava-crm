"""Salesforce-style authorization for Gemnava CRM.

The model has four layers:
1. Object permissions: create, read, edit, delete, view all, modify all.
2. Field permissions (field-level security): read and edit for each field.
3. Record access: owner, org-wide default, manual share, role hierarchy.
4. Permission sets: additive grants on top of the user's profile.
"""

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


def load_user(conn, user_id):
    """Return a user row enriched with profile and role names."""
    return conn.execute(
        """
        SELECT u.*, p.name AS profile_name, p.is_admin AS profile_is_admin,
               r.name AS role_name
        FROM users u
        JOIN profiles p ON p.id = u.profile_id
        LEFT JOIN roles r ON r.id = u.role_id
        WHERE u.id = ?
        """,
        (user_id,),
    ).fetchone()


def assigned_permission_set_ids(conn, user_id):
    rows = conn.execute(
        "SELECT permission_set_id FROM permission_set_assignments WHERE user_id = ?",
        (user_id,),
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
    for permission_set_id in assigned_permission_set_ids(conn, user["id"]):
        subjects.append((SUBJECT_PERMISSION_SET, permission_set_id))
    return subjects


def effective_object_permission(conn, user, obj):
    """Union the base profile grant with all assigned permission sets."""
    if is_admin(user):
        return full_object_grant()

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


def effective_field_permissions(conn, user, obj, fields, obj_perm=None):
    """Return {field_id: {can_read, can_edit}} after object and field checks."""
    obj_perm = obj_perm or effective_object_permission(conn, user, obj)
    result = {}

    if is_admin(user):
        for field in fields:
            result[field["id"]] = {"can_read": True, "can_edit": True}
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
        result[field_id] = {
            "can_read": bool(obj_perm["can_read"] and raw_read),
            "can_edit": bool(obj_perm["can_edit"] and raw[field_id]["can_edit"]),
        }
    return result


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


def record_access(conn, user, obj, record, obj_perm=None):
    """Return the current user's access to one record.

    Simplified rules:
    - System Administrator, View All, and public org-wide defaults grant read.
    - Owners and explicit shares grant edit when the user has object Edit.
    - Role hierarchy grants access to records owned by lower roles when enabled.
      For a private object, a manager gets read-only access through hierarchy.
    - Delete needs object Delete plus owner, shared edit, Modify All, or edit
      from a public read/write default (or hierarchy on that default).
    """
    obj_perm = obj_perm or effective_object_permission(conn, user, obj)
    denied = {"can_read": False, "can_edit": False, "can_delete": False, "can_share": False}
    if not obj_perm["can_read"]:
        return denied

    owner_id = record["owner_id"]
    is_owner = owner_id == user["id"]
    share_row = conn.execute(
        "SELECT access FROM record_shares WHERE record_id = ? AND user_id = ?",
        (record["id"], user["id"]),
    ).fetchone()
    shared_access = share_row["access"] if share_row else None
    owd = obj["owd"]

    hierarchy = False
    if obj["grant_hierarchy"] and not is_owner:
        owner = conn.execute("SELECT role_id FROM users WHERE id = ?", (owner_id,)).fetchone()
        if owner and owner["role_id"] and user["role_id"]:
            # A manager sees records owned by roles below their own role.
            hierarchy = user["role_id"] in role_ancestors(conn, owner["role_id"])

    broad_read = bool(obj_perm["view_all"] or obj_perm["modify_all"])
    can_read = bool(
        broad_read or owd in ("read", "edit") or is_owner or shared_access or hierarchy
    )
    if not can_read:
        return denied

    manage = bool(
        obj_perm["modify_all"]
        or owd == "edit"
        or is_owner
        or shared_access == "edit"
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
