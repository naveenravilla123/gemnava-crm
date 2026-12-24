"""Shared record service. Native adapters, the API, imports, and automations use it.

Business invariants (validation, auto-number, formula, sharing, field history,
audit, automation, master-detail delete rules) live here, not in route handlers.
"""

import json

from . import audit
from . import metadata as meta
from . import platform
from . import security
from .database import iso_from_now, now_iso
from .errors import ApiError


def _loads(raw):
    try:
        value = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def enqueue_job(conn, org_id, job_type, payload, dedupe_key=None, run_after=None, max_attempts=3):
    if dedupe_key:
        existing = conn.execute(
            "SELECT id FROM jobs WHERE org_id = ? AND dedupe_key = ? AND status IN ('queued', 'running', 'completed')",
            (org_id, dedupe_key),
        ).fetchone()
        if existing:
            return existing["id"]
    job_id = meta.new_id("job")
    now = now_iso()
    conn.execute(
        """INSERT INTO jobs (id, org_id, job_type, status, dedupe_key, payload, attempts, max_attempts, run_after, created_at, updated_at)
           VALUES (?, ?, ?, 'queued', ?, ?, 0, ?, ?, ?, ?)""",
        (job_id, org_id, job_type, dedupe_key, json.dumps(payload or {}), max_attempts, run_after or now, now, now),
    )
    return job_id


def finalize_data(conn, obj, data):
    return data


def _rt_for_create(conn, obj, record_type_id):
    if record_type_id:
        rt = conn.execute(
            "SELECT * FROM record_types WHERE id = ? AND object_id = ? AND active = 1", (record_type_id, obj["id"])
        ).fetchone()
        if not rt:
            raise ApiError(400, "Choose an active record type for this object.")
        return rt
    default_rt = conn.execute(
        "SELECT * FROM record_types WHERE object_id = ? AND active = 1 AND is_default = 1", (obj["id"],)
    ).fetchone()
    return default_rt


def _log_changes(conn, obj, record_id, old, new, actor_id):
    changes = {}
    for key in set(old.keys()) | set(new.keys()):
        if old.get(key) != new.get(key):
            changes[key] = (old.get(key), new.get(key))
    if changes:
        audit.log_field_history(conn, obj["org_id"], record_id, obj["id"], changes, actor_id)
    return changes


def create_record(conn, user, obj, payload, record_type_id=None, system=False, owner_id=None, depth=0):
    """Create a record with full validation, audit, and automation."""
    if not isinstance(payload, dict):
        raise ApiError(400, "Request body must be a JSON object.")
    obj_perm, all_fields, _visible, field_perms = meta.context_for_object(conn, user, obj)
    if not system and not obj_perm["can_create"]:
        raise ApiError(403, f"You do not have permission to create {obj['plural_label']}.")
    rt = _rt_for_create(conn, obj, record_type_id)
    data = meta.clean_record_data(
        conn, user, obj, all_fields, field_perms, payload, system=system,
        record_type_id=rt["id"] if rt else None,
    )
    owner = owner_id or user["id"]
    if owner_id:
        owner_ok = conn.execute(
            "SELECT 1 FROM tenant_memberships WHERE user_id = ? AND org_id = ? AND active = 1", (owner_id, obj["org_id"])
        ).fetchone()
        if not owner_ok:
            raise ApiError(400, "Owner must be an active member of this tenant.")

    data = platform.run_automations(conn, obj, None, data, user["id"], "before_save", depth=depth)
    record_id = meta.new_id("rec")
    now = now_iso()
    conn.execute(
        """INSERT INTO records
           (id, org_id, object_id, owner_id, data, created_by_id, updated_by_id, created_at, updated_at, version, record_type_id)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)""",
        (record_id, obj["org_id"], obj["id"], owner, json.dumps(data, ensure_ascii=False),
         user["id"], user["id"], now, now, rt["id"] if rt else None),
    )
    audit.log_field_history(conn, obj["org_id"], record_id, obj["id"],
                            {k: (None, v) for k, v in data.items() if v not in (None, "", [])}, user["id"])
    audit.log_event(conn, obj["org_id"], user["id"], "record.create", obj["api_name"], record_id,
                    f"Created {obj['label']}: {meta.record_title(obj['api_name'], data) or record_id}")
    data = platform.run_automations(conn, obj, record_id, data, user["id"], "after_save", depth=depth)
    return conn.execute("SELECT * FROM records WHERE id = ?", (record_id,)).fetchone()


def update_record(conn, user, obj, record, payload, system=False, depth=0):
    """Update a record, keeping history of changed fields."""
    if not isinstance(payload, dict):
        raise ApiError(400, "Request body must be a JSON object.")
    obj_perm, all_fields, _visible, field_perms = meta.context_for_object(conn, user, obj)
    if not system:
        access = security.record_access(conn, user, obj, record, obj_perm)
        if not access["can_edit"]:
            raise ApiError(403, "You do not have edit access to this record.")
    existing = _loads(record["data"])
    data = meta.clean_record_data(
        conn, user, obj, all_fields, field_perms, payload, existing=existing, existing_id=record["id"],
        system=system, record_type_id=record["record_type_id"] if "record_type_id" in record.keys() else None,
    )
    data = platform.run_automations(conn, obj, record["id"], data, user["id"], "before_save", depth=depth)
    _log_changes(conn, obj, record["id"], existing, data, user["id"])
    conn.execute(
        "UPDATE records SET data = ?, updated_by_id = ?, updated_at = ?, version = version + 1 WHERE id = ?",
        (json.dumps(data, ensure_ascii=False), user["id"], now_iso(), record["id"]),
    )
    audit.log_event(conn, obj["org_id"], user["id"], "record.update", obj["api_name"], record["id"],
                    f"Updated {obj['label']}: {meta.record_title(obj['api_name'], data) or record['id']}")
    data = platform.run_automations(conn, obj, record["id"], data, user["id"], "after_save", depth=depth)
    return conn.execute("SELECT * FROM records WHERE id = ?", (record["id"],)).fetchone()


def _reference_fields_to(conn, obj):
    return conn.execute(
        """SELECT f.*, o.api_name AS child_api, o.label AS child_label, o.org_id AS child_org, o.id AS child_object_id
           FROM fields f JOIN objects o ON o.id = f.object_id
           WHERE f.reference_to = ? AND o.org_id = ? AND o.archived_at IS NULL""",
        (obj["api_name"], obj["org_id"]),
    ).fetchall()


def delete_record(conn, user, obj, record, system=False, depth=0):
    """Delete a record after enforcing child relationship delete rules."""
    obj_perm = security.effective_object_permission(conn, user, obj)
    if not system:
        access = security.record_access(conn, user, obj, record, obj_perm)
        if not access["can_delete"]:
            raise ApiError(403, "You do not have permission to delete this record.")
    if depth > 6:
        raise ApiError(400, "Delete stopped because relationships are too deep.")
    for field in _reference_fields_to(conn, obj):
        child_obj = meta.get_object_by_id(conn, field["child_object_id"])
        rows = conn.execute("SELECT * FROM records WHERE object_id = ?", (child_obj["id"],)).fetchall()
        linked = []
        for row in rows:
            data = _loads(row["data"])
            if data.get(field["api_name"]) == record["id"]:
                linked.append(row)
        if not linked:
            continue
        rule = field["delete_rule"]
        if field["type"] in ("master_detail", "one_to_one") and rule == "cascade":
            for row in linked:
                delete_record(conn, user, child_obj, row, system=True, depth=depth + 1)
        elif (field["type"] in ("master_detail", "one_to_one") and rule == "set_null") or (
            field["type"] == "lookup" and not field["required"]
        ):
            for row in linked:
                data = _loads(row["data"])
                data[field["api_name"]] = None
                conn.execute("UPDATE records SET data = ?, updated_at = ? WHERE id = ?",
                             (json.dumps(data, ensure_ascii=False), now_iso(), row["id"]))
        else:
            raise ApiError(400, f"Cannot delete this {obj['label']} because {len(linked)} {child_obj['plural_label']} depend on it.")
    data = _loads(record["data"])
    conn.execute("DELETE FROM records WHERE id = ?", (record["id"],))
    audit.log_event(conn, obj["org_id"], user["id"], "record.delete", obj["api_name"], record["id"],
                    f"Deleted {obj['label']}: {meta.record_title(obj['api_name'], data) or record['id']}")
    return True


def create_with_business(conn, user, obj, payload, record_type_id=None, system=False, owner_id=None):
    """Create a record and run its business hooks (SLA, totals, order copy, campaign checks)."""
    from . import business
    rec = create_record(conn, user, obj, payload, record_type_id=record_type_id, system=system, owner_id=owner_id)
    rec = business.after_create(conn, user, obj, rec) or rec
    return conn.execute("SELECT * FROM records WHERE id = ?", (rec["id"],)).fetchone()


def update_with_business(conn, user, obj, record, payload, system=False):
    from . import business
    rec = update_record(conn, user, obj, record, payload, system=system)
    business.after_update(conn, user, obj, rec)
    return conn.execute("SELECT * FROM records WHERE id = ?", (rec["id"],)).fetchone()


def delete_with_business(conn, user, obj, record, system=False):
    from . import business
    business.before_delete(conn, user, obj, record)
    delete_record(conn, user, obj, record, system=system)
    business.after_delete(conn, user, obj, record)
    return True


def create_system_record(conn, org_id, obj, values, actor_id, depth=0):
    """Create a record from automation with server-side validation but no user permission check."""
    user = security.load_user(conn, actor_id, org_id)
    if not user:
        row = conn.execute(
            "SELECT user_id FROM tenant_memberships WHERE org_id = ? AND active = 1 ORDER BY created_at LIMIT 1", (org_id,)
        ).fetchone()
        if not row:
            raise ApiError(400, "No active user is available to own an automation record.")
        user = security.load_user(conn, row["user_id"], org_id)
    return create_record(conn, user, obj, values, system=True, depth=depth)
