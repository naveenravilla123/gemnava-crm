"""Append-only audit trail and field history helpers."""

import json

from .database import now_iso
from .metadata import new_id


def log_event(conn, org_id, actor_id, action, entity_type="", entity_id="", summary="", details=None):
    conn.execute(
        """INSERT INTO audit_events
           (id, org_id, actor_id, action, entity_type, entity_id, summary, details, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (new_id("aud"), org_id, actor_id, action, entity_type or "", entity_id or "",
         summary or "", json.dumps(details or {}, ensure_ascii=False), now_iso()),
    )


def log_field_history(conn, org_id, record_id, object_id, changes, actor_id):
    """Record old and new values for changed fields. changes = {api: (old, new)}."""
    now = now_iso()
    for api_name, (old, new) in changes.items():
        if old == new:
            continue
        conn.execute(
            """INSERT INTO field_history
               (id, org_id, record_id, object_id, field_api, old_value, new_value, actor_id, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (new_id("fh"), org_id, record_id, object_id, api_name,
             json.dumps(old, ensure_ascii=False) if old is not None else None,
             json.dumps(new, ensure_ascii=False) if new is not None else None,
             actor_id, now),
        )


def list_audit(conn, org_id, limit=100):
    rows = conn.execute(
        """SELECT a.*, u.name AS actor_name
           FROM audit_events a LEFT JOIN users u ON u.id = a.actor_id
           WHERE a.org_id = ? ORDER BY a.created_at DESC LIMIT ?""",
        (org_id, int(limit)),
    ).fetchall()
    return [
        {
            "id": row["id"],
            "actor_id": row["actor_id"],
            "actor_name": row["actor_name"] or "System",
            "action": row["action"],
            "entity_type": row["entity_type"],
            "entity_id": row["entity_id"],
            "summary": row["summary"],
            "details": json.loads(row["details"] or "{}"),
            "created_at": row["created_at"],
        }
        for row in rows
    ]


def list_field_history(conn, org_id, record_id, field_labels=None):
    rows = conn.execute(
        """SELECT h.*, u.name AS actor_name
           FROM field_history h LEFT JOIN users u ON u.id = h.actor_id
           WHERE h.org_id = ? AND h.record_id = ? ORDER BY h.created_at DESC, h.rowid DESC""",
        (org_id, record_id),
    ).fetchall()
    labels = field_labels or {}
    items = []
    for row in rows:
        items.append({
            "id": row["id"],
            "field_api": row["field_api"],
            "field_label": labels.get(row["field_api"], row["field_api"]),
            "old_value": _decode(row["old_value"]),
            "new_value": _decode(row["new_value"]),
            "actor_name": row["actor_name"] or "Unknown",
            "created_at": row["created_at"],
        })
    return items


def _decode(raw):
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return raw
