"""Metadata platform services: apps, layouts, record types, list views, rules."""

import json
import re
from datetime import timedelta

from . import audit
from . import formulas
from . import metadata as meta
from .database import now_iso
from .errors import ApiError

OBJECT_ACTIONS = ["New", "Edit", "Delete", "Share"]


def _loads(raw, fallback):
    try:
        value = json.loads(raw) if raw else fallback
    except (TypeError, ValueError):
        return fallback
    return value if isinstance(value, type(fallback)) else fallback


def _slug_api(label, suffix=""):
    slug = re.sub(r"[^A-Za-z0-9]+", "_", str(label or "")).strip("_") or "Item"
    if slug[0].isdigit():
        slug = "X" + slug
    return slug + suffix


# ----------------------------------------------------------------- layouts

def _default_sections(obj, fields):
    api_names = [field["api_name"] for field in fields]
    return [{"label": "Information", "columns": 2, "fields": api_names}]


def _related_lists(conn, obj):
    rows = conn.execute(
        """SELECT o.api_name, o.plural_label, f.api_name AS field_api
           FROM fields f JOIN objects o ON o.id = f.object_id
           WHERE f.type IN ('lookup', 'master_detail') AND f.reference_to = ?
             AND o.org_id = ? AND o.archived_at IS NULL
           ORDER BY o.sort_order, o.label""",
        (obj["api_name"], obj["org_id"]),
    ).fetchall()
    return [
        {"object_api": row["api_name"], "label": row["plural_label"], "field_api": row["field_api"]}
        for row in rows
    ]


def _insert_layout(conn, org_id, object_id, name, sections, related_lists=None, actions=None,
                   description="", is_default=False):
    layout_id = meta.new_id("lay")
    now = now_iso()
    conn.execute(
        """INSERT INTO layouts (id, org_id, object_id, name, description, is_default, sections,
                                related_lists, actions, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (layout_id, org_id, object_id, name, description, 1 if is_default else 0,
         json.dumps(sections, ensure_ascii=False),
         json.dumps(related_lists or [], ensure_ascii=False),
         json.dumps(actions or OBJECT_ACTIONS, ensure_ascii=False), now, now),
    )
    return conn.execute("SELECT * FROM layouts WHERE id = ?", (layout_id,)).fetchone()


def ensure_default_layout(conn, org_id, obj):
    """Create one default layout when the object has none. Idempotent."""
    existing = conn.execute(
        "SELECT * FROM layouts WHERE object_id = ? AND is_default = 1 ORDER BY created_at LIMIT 1",
        (obj["id"],),
    ).fetchone()
    if existing:
        return existing
    any_layout = conn.execute("SELECT * FROM layouts WHERE object_id = ? ORDER BY created_at LIMIT 1", (obj["id"],)).fetchone()
    fields = meta.get_fields(conn, obj["id"])
    sections = any_layout and _loads(any_layout["sections"], []) or _default_sections(obj, fields)
    if any_layout:
        conn.execute("UPDATE layouts SET is_default = 1 WHERE id = ?", (any_layout["id"],))
        conn.execute(
            "INSERT OR IGNORE INTO layout_assignments (id, org_id, object_id, layout_id, profile_id, record_type_id, created_at) VALUES (?, ?, ?, ?, NULL, NULL, ?)",
            (meta.new_id("la"), org_id, obj["id"], any_layout["id"], now_iso()),
        ) if False else None
        return conn.execute("SELECT * FROM layouts WHERE id = ?", (any_layout["id"],)).fetchone()
    return _insert_layout(conn, org_id, obj["id"], "Default", sections, _related_lists(conn, obj),
                          OBJECT_ACTIONS, "Default page layout", is_default=True)


def backfill_default_layouts(conn, org_id):
    objects = conn.execute("SELECT * FROM objects WHERE org_id = ? AND archived_at IS NULL", (org_id,)).fetchall()
    created = 0
    for obj in objects:
        before = conn.execute("SELECT 1 FROM layouts WHERE object_id = ? AND is_default = 1", (obj["id"],)).fetchone()
        if not before:
            ensure_default_layout(conn, org_id, obj)
            created += 1
    return created


def add_field_to_default_layout(conn, org_id, obj, field_api):
    """Add a new field exactly once to the object's default layout, keeping order."""
    layout = ensure_default_layout(conn, org_id, obj)
    sections = _loads(layout["sections"], [])
    already = any(field_api in section.get("fields", []) for section in sections)
    if already:
        return False
    if not sections:
        sections = [{"label": "Information", "columns": 2, "fields": []}]
    sections[-1].setdefault("fields", []).append(field_api)
    conn.execute(
        "UPDATE layouts SET sections = ?, updated_at = ? WHERE id = ?",
        (json.dumps(sections, ensure_ascii=False), now_iso(), layout["id"]),
    )
    return True


def resolve_layout(conn, obj, profile_id=None, record_type_id=None):
    """Deterministic precedence: exact -> profile default -> record-type default -> object default."""
    layouts = {row["id"]: row for row in conn.execute(
        "SELECT * FROM layouts WHERE object_id = ?", (obj["id"],)
    ).fetchall()}
    if not layouts:
        return ensure_default_layout(conn, obj["org_id"], obj)
    assignments = conn.execute(
        "SELECT * FROM layout_assignments WHERE object_id = ?", (obj["id"],)
    ).fetchall()
    best, best_score = None, 0
    for row in assignments:
        layout = layouts.get(row["layout_id"])
        if not layout:
            continue
        score = 0
        if row["profile_id"] and row["record_type_id"] and row["profile_id"] == profile_id and row["record_type_id"] == record_type_id:
            score = 4
        elif row["profile_id"] and not row["record_type_id"] and row["profile_id"] == profile_id:
            score = 3
        elif not row["profile_id"] and row["record_type_id"] and row["record_type_id"] == record_type_id:
            score = 2
        elif not row["profile_id"] and not row["record_type_id"]:
            score = 1
        if score > best_score:
            best, best_score = layout, score
    if best:
        return best
    for layout in layouts.values():
        if layout["is_default"]:
            return layout
    return next(iter(layouts.values()))


def serialize_layout(conn, layout, obj, visible_apis=None, profile_id=None):
    sections = _loads(layout["sections"], [])
    fields_by_api = {f["api_name"]: f for f in meta.get_fields(conn, obj["id"])}
    out_sections = []
    for section in sections:
        names = section.get("fields", [])
        if visible_apis is not None:
            names = [name for name in names if name in visible_apis]
        out_sections.append({
            "label": section.get("label", "Information"),
            "columns": int(section.get("columns", 2) or 2),
            "fields": [name for name in names if name in fields_by_api],
        })
    return {
        "id": layout["id"],
        "object_api": obj["api_name"],
        "name": layout["name"],
        "description": layout["description"],
        "is_default": bool(layout["is_default"]),
        "sections": out_sections,
        "related_lists": _related_lists(conn, obj),
        "actions": _loads(layout["actions"], OBJECT_ACTIONS),
        "updated_at": layout["updated_at"],
    }


def effective_layout(conn, obj, visible_apis=None, profile_id=None, record_type_id=None):
    layout = resolve_layout(conn, obj, profile_id, record_type_id)
    return serialize_layout(conn, layout, obj, visible_apis, profile_id)


def list_layouts(conn, obj):
    backfilled = ensure_default_layout(conn, obj["org_id"], obj)
    return [row for row in conn.execute(
        "SELECT * FROM layouts WHERE object_id = ? ORDER BY is_default DESC, name", (obj["id"],)
    ).fetchall()]


def create_layout(conn, obj, body, clone_from=None):
    body = body or {}
    name = str(body.get("name") or "").strip()
    if not name:
        raise ApiError(400, "Layout name is required.")
    if conn.execute("SELECT 1 FROM layouts WHERE object_id = ? AND lower(name) = lower(?)", (obj["id"], name)).fetchone():
        raise ApiError(400, f"A layout named {name} already exists on {obj['label']}.")
    fields_by_api = {f["api_name"] for f in meta.get_fields(conn, obj["id"])}
    if clone_from:
        source = conn.execute("SELECT * FROM layouts WHERE id = ? AND object_id = ?", (clone_from, obj["id"])).fetchone()
        if not source:
            raise ApiError(404, "Layout to clone was not found.")
        sections = _loads(source["sections"], [])
        actions = _loads(source["actions"], OBJECT_ACTIONS)
        description = body.get("description", source["description"])
    else:
        raw_sections = body.get("sections")
        if raw_sections is None:
            sections = _default_sections(obj, meta.get_fields(conn, obj["id"]))
        elif isinstance(raw_sections, list):
            sections = []
            for section in raw_sections:
                if not isinstance(section, dict):
                    raise ApiError(400, "Each layout section must be an object.")
                names = section.get("fields") or []
                if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
                    raise ApiError(400, "Section fields must be a list of field API names.")
                unknown = [n for n in names if n not in fields_by_api]
                if unknown:
                    raise ApiError(400, f"Unknown layout fields: {', '.join(unknown)}.")
                sections.append({"label": str(section.get("label") or "Section"), "columns": max(1, min(4, int(section.get("columns", 2) or 2))), "fields": names})
        else:
            raise ApiError(400, "sections must be a list.")
        actions = body.get("actions") if isinstance(body.get("actions"), list) else OBJECT_ACTIONS
        description = str(body.get("description") or "")
    layout = _insert_layout(conn, obj["org_id"], obj["id"], name, sections, _related_lists(conn, obj), actions, description, False)
    return serialize_layout(conn, layout, obj)


def update_layout(conn, obj, layout_id, body):
    row = conn.execute("SELECT * FROM layouts WHERE id = ? AND object_id = ?", (layout_id, obj["id"])).fetchone()
    if not row:
        raise ApiError(404, "Layout not found.")
    name = str(body.get("name") or row["name"]).strip()
    if not name:
        raise ApiError(400, "Layout name is required.")
    clash = conn.execute(
        "SELECT 1 FROM layouts WHERE object_id = ? AND lower(name) = lower(?) AND id != ?", (obj["id"], name, layout_id)
    ).fetchone()
    if clash:
        raise ApiError(400, f"A layout named {name} already exists on {obj['label']}.")
    fields_by_api = {f["api_name"] for f in meta.get_fields(conn, obj["id"])}
    sections = _loads(row["sections"], [])
    if "sections" in body:
        if not isinstance(body["sections"], list):
            raise ApiError(400, "sections must be a list.")
        sections = []
        for section in body["sections"]:
            if not isinstance(section, dict):
                raise ApiError(400, "Each layout section must be an object.")
            names = section.get("fields") or []
            if not isinstance(names, list) or any(n not in fields_by_api for n in names):
                raise ApiError(400, "Section fields must list valid field API names.")
            sections.append({"label": str(section.get("label") or "Section"), "columns": max(1, min(4, int(section.get("columns", 2) or 2))), "fields": names})
    actions = body.get("actions") if isinstance(body.get("actions"), list) else _loads(row["actions"], OBJECT_ACTIONS)
    description = str(body.get("description", row["description"]))
    conn.execute(
        "UPDATE layouts SET name = ?, description = ?, sections = ?, actions = ?, updated_at = ? WHERE id = ?",
        (name, description, json.dumps(sections, ensure_ascii=False), json.dumps(actions), now_iso(), layout_id),
    )
    return serialize_layout(conn, conn.execute("SELECT * FROM layouts WHERE id = ?", (layout_id,)).fetchone(), obj)


def assign_layout(conn, obj, body):
    """Assign a layout to a profile and/or record type. Send null to clear an assignment."""
    layout_id = str(body.get("layout_id") or "")
    profile_id = body.get("profile_id") or None
    record_type_id = body.get("record_type_id") or None
    layout = conn.execute("SELECT * FROM layouts WHERE id = ? AND object_id = ?", (layout_id, obj["id"])).fetchone()
    if not layout:
        raise ApiError(400, "Choose a layout for this object.")
    if profile_id and not conn.execute("SELECT 1 FROM profiles WHERE id = ? AND org_id = ?", (profile_id, obj["org_id"])).fetchone():
        raise ApiError(400, "Choose a profile in this tenant.")
    if record_type_id and not conn.execute("SELECT 1 FROM record_types WHERE id = ? AND object_id = ?", (record_type_id, obj["id"])).fetchone():
        raise ApiError(400, "Choose a record type for this object.")
    if not profile_id and not record_type_id:
        # Object default assignment
        conn.execute("UPDATE layouts SET is_default = 0 WHERE object_id = ?", (obj["id"],))
        conn.execute("UPDATE layouts SET is_default = 1 WHERE id = ?", (layout_id,))
        conn.execute("DELETE FROM layout_assignments WHERE object_id = ? AND profile_id IS NULL AND record_type_id IS NULL", (obj["id"],))
        return {"ok": True}
    conn.execute(
        "DELETE FROM layout_assignments WHERE object_id = ? AND COALESCE(profile_id, '') = ? AND COALESCE(record_type_id, '') = ?",
        (obj["id"], profile_id or "", record_type_id or ""),
    )
    conn.execute(
        "INSERT INTO layout_assignments (id, org_id, object_id, layout_id, profile_id, record_type_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (meta.new_id("la"), obj["org_id"], obj["id"], layout_id, profile_id, record_type_id, now_iso()),
    )
    return {"ok": True}


def delete_layout(conn, obj, layout_id):
    """Delete one layout. Promote another layout when the default is deleted."""
    row = conn.execute("SELECT * FROM layouts WHERE id = ? AND object_id = ?", (layout_id, obj["id"])).fetchone()
    if not row:
        raise ApiError(404, "Layout not found.")
    count = conn.execute("SELECT COUNT(*) AS n FROM layouts WHERE object_id = ?", (obj["id"],)).fetchone()["n"]
    if count <= 1:
        raise ApiError(400, "An object needs at least one layout.")
    conn.execute("DELETE FROM layout_assignments WHERE layout_id = ?", (layout_id,))
    conn.execute("DELETE FROM layouts WHERE id = ?", (layout_id,))
    if row["is_default"]:
        replacement = conn.execute(
            "SELECT id FROM layouts WHERE object_id = ? ORDER BY name LIMIT 1", (obj["id"],)
        ).fetchone()
        conn.execute("UPDATE layouts SET is_default = 1 WHERE id = ?", (replacement["id"],))
    return {"ok": True, "deleted": layout_id}


def remove_field_from_layouts(conn, object_id, field_api):
    """Remove a deleted field API name from every layout on an object."""
    for row in conn.execute("SELECT id, sections FROM layouts WHERE object_id = ?", (object_id,)).fetchall():
        try:
            sections = json.loads(row["sections"] or "[]")
        except ValueError:
            sections = []
        changed = False
        for section in sections:
            names = section.get("fields") or []
            if field_api in names:
                section["fields"] = [name for name in names if name != field_api]
                changed = True
        if changed:
            conn.execute("UPDATE layouts SET sections = ? WHERE id = ?", (json.dumps(sections, ensure_ascii=False), row["id"]))


def list_layout_assignments(conn, obj):
    rows = conn.execute(
        """SELECT la.*, l.name AS layout_name, p.name AS profile_name, rt.label AS record_type_label
           FROM layout_assignments la
           JOIN layouts l ON l.id = la.layout_id
           LEFT JOIN profiles p ON p.id = la.profile_id
           LEFT JOIN record_types rt ON rt.id = la.record_type_id
           WHERE la.object_id = ? ORDER BY l.name""",
        (obj["id"],),
    ).fetchall()
    return [{
        "id": row["id"], "layout_id": row["layout_id"], "layout_name": row["layout_name"],
        "profile_id": row["profile_id"], "profile_name": row["profile_name"],
        "record_type_id": row["record_type_id"], "record_type_label": row["record_type_label"],
    } for row in rows]


# ------------------------------------------------------------ record types

def serialize_record_type(row):
    return {
        "id": row["id"], "object_id": row["object_id"], "api_name": row["api_name"], "label": row["label"],
        "description": row["description"], "active": bool(row["active"]), "is_default": bool(row["is_default"]),
        "picklist_values": _loads(row["picklist_values"], {}), "business_process": row["business_process"],
    }


def list_record_types(conn, obj, include_inactive=False):
    sql = "SELECT * FROM record_types WHERE object_id = ?"
    if not include_inactive:
        sql += " AND active = 1"
    sql += " ORDER BY is_default DESC, label"
    return [serialize_record_type(row) for row in conn.execute(sql, (obj["id"],)).fetchall()]


def create_record_type(conn, obj, body):
    label = str(body.get("label") or "").strip()
    if not label:
        raise ApiError(400, "Record type label is required.")
    api_name = str(body.get("api_name") or "").strip() or _slug_api(label)
    if conn.execute("SELECT 1 FROM record_types WHERE object_id = ? AND api_name = ?", (obj["id"], api_name)).fetchone():
        raise ApiError(400, f"A record type with API name {api_name} already exists.")
    overrides = body.get("picklist_values") or {}
    if not isinstance(overrides, dict):
        raise ApiError(400, "picklist_values must map field API names to value lists.")
    fields_by_api = {f["api_name"]: f for f in meta.get_fields(conn, obj["id"])}
    clean = {}
    for api, values in overrides.items():
        field = fields_by_api.get(api)
        if not field or field["type"] != "picklist":
            raise ApiError(400, f"{api} is not a picklist field on {obj['label']}.")
        if not isinstance(values, list) or not values or any(not isinstance(v, str) for v in values):
            raise ApiError(400, f"Picklist values for {api} must be a non-empty list of text.")
        allowed = set(meta.parse_picklist(field["picklist_values"]))
        bad = [v for v in values if v not in allowed]
        if bad:
            raise ApiError(400, f"Record type values must be standard values: {', '.join(bad)}.")
        clean[api] = values
    is_default = bool(body.get("is_default"))
    if is_default:
        conn.execute("UPDATE record_types SET is_default = 0 WHERE object_id = ?", (obj["id"],))
    rt_id = meta.new_id("rt")
    conn.execute(
        """INSERT INTO record_types (id, org_id, object_id, api_name, label, description, active, is_default,
                                     picklist_values, business_process, created_at)
           VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?)""",
        (rt_id, obj["org_id"], obj["id"], api_name, label, str(body.get("description") or ""),
         1 if is_default else 0, json.dumps(clean), str(body.get("business_process") or ""), now_iso()),
    )
    return serialize_record_type(conn.execute("SELECT * FROM record_types WHERE id = ?", (rt_id,)).fetchone())


def update_record_type(conn, obj, rt_id, body):
    row = conn.execute("SELECT * FROM record_types WHERE id = ? AND object_id = ?", (rt_id, obj["id"])).fetchone()
    if not row:
        raise ApiError(404, "Record type not found.")
    label = str(body.get("label") or row["label"]).strip()
    active = bool(body.get("active", bool(row["active"])))
    if body.get("is_default"):
        conn.execute("UPDATE record_types SET is_default = 0 WHERE object_id = ?", (obj["id"],))
    overrides = row["picklist_values"]
    if "picklist_values" in body:
        fields_by_api = {f["api_name"]: f for f in meta.get_fields(conn, obj["id"])}
        clean = {}
        for api, values in (body.get("picklist_values") or {}).items():
            field = fields_by_api.get(api)
            if not field or field["type"] != "picklist" or not isinstance(values, list):
                raise ApiError(400, f"Invalid record type picklist override for {api}.")
            allowed = set(meta.parse_picklist(field["picklist_values"]))
            if any(v not in allowed for v in values):
                raise ApiError(400, f"Record type values for {api} must be standard values.")
            clean[api] = values
        overrides = json.dumps(clean)
    conn.execute(
        "UPDATE record_types SET label = ?, description = ?, active = ?, business_process = ?, picklist_values = ?, is_default = ? WHERE id = ?",
        (label, str(body.get("description", row["description"])), 1 if active else 0,
         str(body.get("business_process", row["business_process"])), overrides,
         1 if body.get("is_default", bool(row["is_default"])) else 0, rt_id),
    )
    return serialize_record_type(conn.execute("SELECT * FROM record_types WHERE id = ?", (rt_id,)).fetchone())


# ---------------------------------------------------------------- list views

def serialize_list_view(conn, row):
    owner = conn.execute("SELECT name FROM users WHERE id = ?", (row["owner_id"],)).fetchone()
    return {
        "id": row["id"], "object_id": row["object_id"], "name": row["name"],
        "columns": _loads(row["columns"], []), "filters": _loads(row["filters"], []),
        "sort_by": row["sort_by"], "sort_dir": row["sort_dir"], "shared": bool(row["shared"]),
        "owner_id": row["owner_id"], "owner_name": owner["name"] if owner else "Unknown",
        "created_at": row["created_at"], "updated_at": row["updated_at"],
    }


def list_views_for(conn, obj, user, all_views=False):
    rows = conn.execute(
        """SELECT * FROM list_views WHERE object_id = ? AND org_id = ?
           ORDER BY shared DESC, name""",
        (obj["id"], obj["org_id"]),
    ).fetchall()
    if all_views:
        return [serialize_list_view(conn, row) for row in rows]
    result = []
    for row in rows:
        if row["shared"] or row["owner_id"] == user["id"]:
            result.append(serialize_list_view(conn, row))
    return result


def get_list_view(conn, obj, view_id, user):
    row = conn.execute("SELECT * FROM list_views WHERE id = ? AND object_id = ?", (view_id, obj["id"])).fetchone()
    if not row:
        raise ApiError(404, "List view not found.")
    if not row["shared"] and row["owner_id"] != user["id"]:
        raise ApiError(403, "This list view is private.")
    return row


def _clean_view_fields(conn, obj, body, row=None):
    fields_by_api = {f["api_name"]: f for f in meta.get_fields(conn, obj["id"])}
    name = str(body.get("name") or (row["name"] if row else "")).strip()
    if not name:
        raise ApiError(400, "List view name is required.")
    columns = body.get("columns", _loads(row["columns"], []) if row else [])
    if not isinstance(columns, list) or any(not isinstance(c, str) or c not in fields_by_api for c in columns):
        raise ApiError(400, "Columns must be valid field API names.")
    filters = body.get("filters", _loads(row["filters"], []) if row else [])
    ops = ("eq", "neq", "contains", "gt", "lt", "in", "not_empty")
    if not isinstance(filters, list):
        raise ApiError(400, "Filters must be a list.")
    clean_filters = []
    for item in filters:
        if not isinstance(item, dict) or item.get("field") not in fields_by_api or item.get("op") not in ops:
            raise ApiError(400, "Each filter needs a valid field and operator (eq, neq, contains, gt, lt, in, not_empty).")
        clean_filters.append({"field": item["field"], "op": item["op"], "value": item.get("value", "")})
    sort_by = str(body.get("sort_by", row["sort_by"] if row else ""))
    if sort_by and sort_by not in fields_by_api:
        raise ApiError(400, "sort_by must be a valid field API name.")
    sort_dir = str(body.get("sort_dir", row["sort_dir"] if row else "asc")).lower()
    if sort_dir not in ("asc", "desc"):
        raise ApiError(400, "sort_dir must be asc or desc.")
    return name, columns, clean_filters, sort_by, sort_dir, bool(body.get("shared", bool(row["shared"]) if row else False))


def create_list_view(conn, obj, user, body):
    name, columns, filters, sort_by, sort_dir, shared = _clean_view_fields(conn, obj, body)
    if conn.execute(
        "SELECT 1 FROM list_views WHERE object_id = ? AND owner_id = ? AND lower(name) = lower(?)",
        (obj["id"], user["id"], name),
    ).fetchone():
        raise ApiError(400, f"You already have a list view named {name}.")
    view_id = meta.new_id("lv")
    now = now_iso()
    conn.execute(
        """INSERT INTO list_views (id, org_id, object_id, name, columns, filters, sort_by, sort_dir, shared, owner_id, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (view_id, obj["org_id"], obj["id"], name, json.dumps(columns), json.dumps(filters), sort_by, sort_dir,
         1 if shared else 0, user["id"], now, now),
    )
    return serialize_list_view(conn, conn.execute("SELECT * FROM list_views WHERE id = ?", (view_id,)).fetchone())


def update_list_view(conn, obj, user, view_id, body):
    row = get_list_view(conn, obj, view_id, user)
    if row["owner_id"] != user["id"] and not meta.is_admin_context(user):
        raise ApiError(403, "Only the owner can edit this list view.")
    name, columns, filters, sort_by, sort_dir, shared = _clean_view_fields(conn, obj, body, row)
    conn.execute(
        "UPDATE list_views SET name = ?, columns = ?, filters = ?, sort_by = ?, sort_dir = ?, shared = ?, updated_at = ? WHERE id = ?",
        (name, json.dumps(columns), json.dumps(filters), sort_by, sort_dir, 1 if shared else 0, now_iso(), view_id),
    )
    return serialize_list_view(conn, conn.execute("SELECT * FROM list_views WHERE id = ?", (view_id,)).fetchone())


def delete_list_view(conn, obj, user, view_id):
    row = get_list_view(conn, obj, view_id, user)
    if row["owner_id"] != user["id"] and not meta.is_admin_context(user):
        raise ApiError(403, "Only the owner can delete this list view.")
    conn.execute("DELETE FROM list_views WHERE id = ?", (view_id,))


def apply_filters(records, filters):
    def match(record, item):
        data = record.get("values", {})
        value = data.get(item["field"])
        target = item.get("value")
        op = item["op"]
        if op == "not_empty":
            return value not in (None, "", [])
        if op == "eq":
            return str(value).casefold() == str(target).casefold()
        if op == "neq":
            return str(value).casefold() != str(target).casefold()
        if op == "contains":
            return str(target).casefold() in str(value or "").casefold()
        if op == "in":
            choices = target if isinstance(target, list) else [c.strip() for c in str(target or "").split(",")]
            return str(value).casefold() in {str(c).casefold() for c in choices}
        try:
            left, right = float(value), float(target)
        except (TypeError, ValueError):
            left, right = str(value or ""), str(target or "")
        return left > right if op == "gt" else left < right
    return [record for record in records if all(match(record, item) for item in filters)]


# --------------------------------------------------------------------- apps

def serialize_app(conn, row, objects_by_id=None, include_config=False):
    tabs = []
    rows = conn.execute(
        """SELECT t.*, o.api_name AS object_api, o.label AS object_label, o.archived_at
           FROM app_tabs t LEFT JOIN objects o ON o.id = t.object_id
           WHERE t.app_id = ? ORDER BY t.sort_order, t.label""",
        (row["id"],),
    ).fetchall()
    for tab in rows:
        if tab["tab_type"] == "object" and (not tab["object_api"] or tab["archived_at"]):
            continue
        tabs.append({
            "id": tab["id"], "object_id": tab["object_id"], "object_api": tab["object_api"],
            "object_label": tab["object_label"], "label": tab["label"], "tab_type": tab["tab_type"],
            "sort_order": tab["sort_order"],
        })
    item = {
        "id": row["id"], "api_name": row["api_name"], "label": row["label"], "description": row["description"],
        "icon": row["icon"], "color": row["color"], "landing": row["landing"], "status": row["status"],
        "is_system": bool(row["is_system"]), "sort_order": row["sort_order"], "tabs": tabs,
    }
    if include_config:
        item["permissions"] = [
            {"subject_type": p["subject_type"], "subject_id": p["subject_id"],
             "can_access": bool(p["can_access"]) if "can_access" in p.keys() else True}
            for p in conn.execute("SELECT subject_type, subject_id, can_access FROM app_permissions WHERE app_id = ?", (row["id"],)).fetchall()
        ]
    return item


def app_visible_to(conn, app_row, user):
    """Return True when the user can open an app.

    A profile grant with can_access=0 denies access for that profile. A permission
    set can add access when the profile denies it. When no row exists for the
    user's profile or permission sets, the app stays visible for older tenants.
    """
    if meta.is_admin_context(user):
        return True
    perms = conn.execute(
        "SELECT subject_type, subject_id, can_access FROM app_permissions WHERE app_id = ?", (app_row["id"],)
    ).fetchall()
    if not perms:
        return True
    from . import security
    subjects = set(security._subjects_for_user(conn, user))
    explicit = [bool(p["can_access"]) if "can_access" in p.keys() else True
                for p in perms if (p["subject_type"], p["subject_id"]) in subjects]
    if explicit:
        return any(explicit)
    return True


def app_tabs_for_user(conn, app_row, user):
    """Return tabs whose object the user can read. Admin sees every tab."""
    from . import security
    tabs = conn.execute(
        """SELECT t.*, o.api_name AS object_api, o.label AS object_label, o.archived_at
           FROM app_tabs t JOIN objects o ON o.id = t.object_id
           WHERE t.app_id = ? ORDER BY t.sort_order, t.label""",
        (app_row["id"],),
    ).fetchall()
    result = []
    for tab in tabs:
        if tab["object_api"] == "Work_Order__c" and not app_visible_to(conn, app_row, user):
            continue
        obj = conn.execute("SELECT * FROM objects WHERE id = ?", (tab["object_id"],)).fetchone()
        if not obj or obj["archived_at"]:
            continue
        obj_perm = security.effective_object_permission(conn, user, obj)
        if not obj_perm["can_read"]:
            continue
        if not security.effective_tab_visible(conn, user, app_row["id"], obj["id"]):
            continue
        result.append({
            "id": tab["id"], "object_id": tab["object_id"], "object_api": tab["object_api"],
            "object_label": tab["object_label"], "label": tab["label"], "sort_order": tab["sort_order"],
        })
    return result


def apps_for_user(conn, user, include_all=False):
    rows = conn.execute(
        "SELECT * FROM apps WHERE org_id = ? AND status = 'published' ORDER BY sort_order, label", (user["org_id"],)
    ).fetchall()
    result = []
    for row in rows:
        if include_all:
            result.append(serialize_app(conn, row, include_config=True))
            continue
        if not app_visible_to(conn, row, user):
            continue
        tabs = app_tabs_for_user(conn, row, user)
        item = serialize_app(conn, row)
        item["tabs"] = tabs
        result.append(item)
    return result


def _clean_app_body(conn, org_id, body, existing=None):
    label = str(body.get("label") or (existing["label"] if existing else "")).strip()
    if not label:
        raise ApiError(400, "App name is required.")
    api_name = str(body.get("api_name") or (existing["api_name"] if existing else "")).strip() or _slug_api(label)
    api_name = re.sub(r"[^A-Za-z0-9_]", "_", api_name)
    if not re.match(r"^[A-Za-z][A-Za-z0-9_]*$", api_name):
        raise ApiError(400, "App API name must start with a letter and use letters, numbers, or underscores.")
    clash = conn.execute("SELECT 1 FROM apps WHERE org_id = ? AND api_name = ? AND id != ?", (org_id, api_name, existing["id"] if existing else ""))
    if clash.fetchone():
        raise ApiError(400, f"An app with API name {api_name} already exists.")
    tabs = body.get("tabs", None)
    if tabs is not None:
        if not isinstance(tabs, list):
            raise ApiError(400, "tabs must be a list of object API names.")
        tabs = [str(t) for t in tabs]
        for api in tabs:
            obj = meta.get_object_by_api(conn, api, org_id)
            if not obj or obj["archived_at"]:
                raise ApiError(400, f"Unknown or archived object in tabs: {api}.")
    landing = str(body.get("landing") or (existing["landing"] if existing else "")).strip()
    if landing and not meta.get_object_by_api(conn, landing, org_id):
        raise ApiError(400, "Landing object must be an object in this tenant.")
    status = body.get("status", existing["status"] if existing else "draft")
    if status not in ("draft", "published", "archived"):
        raise ApiError(400, "App status must be draft, published, or archived.")
    icon = str(body.get("icon") or (existing["icon"] if existing else "cube"))[:40]
    color = str(body.get("color") or (existing["color"] if existing else "#2563eb"))[:20]
    description = str(body.get("description", existing["description"] if existing else ""))[:500]
    return label, api_name, description, icon, color, landing, status, tabs


def _write_app_tabs(conn, org_id, app_id, tab_apis):
    conn.execute("DELETE FROM app_tabs WHERE app_id = ?", (app_id,))
    for index, api in enumerate(tab_apis, start=1):
        obj = meta.get_object_by_api(conn, api, org_id)
        if not obj:
            continue
        conn.execute(
            "INSERT INTO app_tabs (id, app_id, object_id, label, tab_type, sort_order) VALUES (?, ?, ?, ?, 'object', ?)",
            (meta.new_id("tab"), app_id, obj["id"], obj["plural_label"], index),
        )


def _write_app_permissions(conn, app_id, permissions):
    conn.execute("DELETE FROM app_permissions WHERE app_id = ?", (app_id,))
    if permissions is None:
        return
    if not isinstance(permissions, list):
        raise ApiError(400, "permissions must be a list.")
    for item in permissions:
        if not isinstance(item, dict) or item.get("subject_type") not in ("profile", "permission_set"):
            raise ApiError(400, "Each app permission needs subject_type profile or permission_set and subject_id.")
        subject_type, subject_id = item["subject_type"], str(item.get("subject_id") or "")
        table = "profiles" if subject_type == "profile" else "permission_sets"
        if not conn.execute(f"SELECT 1 FROM {table} WHERE id = ?", (subject_id,)).fetchone():
            raise ApiError(400, "One of the selected app permission subjects does not exist.")
        can_access = item.get("can_access", True)
        if not isinstance(can_access, bool):
            raise ApiError(400, "App permission can_access must be true or false.")
        conn.execute(
            "INSERT OR IGNORE INTO app_permissions (app_id, subject_type, subject_id, can_access) VALUES (?, ?, ?, ?)",
            (app_id, subject_type, subject_id, 1 if can_access else 0),
        )


def create_app(conn, user, body):
    org_id = user["org_id"]
    label, api_name, description, icon, color, landing, status, tabs = _clean_app_body(conn, org_id, body or {})
    app_id = meta.new_id("app")
    now = now_iso()
    order = conn.execute("SELECT COALESCE(MAX(sort_order), 0) + 1 AS n FROM apps WHERE org_id = ?", (org_id,)).fetchone()["n"]
    conn.execute(
        """INSERT INTO apps (id, org_id, api_name, label, description, icon, color, landing, status, is_system, sort_order, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)""",
        (app_id, org_id, api_name, label, description, icon, color, landing, status, order, now, now),
    )
    if tabs is not None:
        _write_app_tabs(conn, org_id, app_id, tabs)
    _write_app_permissions(conn, app_id, body.get("permissions"))
    audit.log_event(conn, org_id, user["id"], "app.create", "app", app_id, f"Created app {label}")
    return serialize_app(conn, conn.execute("SELECT * FROM apps WHERE id = ?", (app_id,)).fetchone(), include_config=True)


def update_app(conn, user, app_id, body):
    row = conn.execute("SELECT * FROM apps WHERE id = ? AND org_id = ?", (app_id, user["org_id"])).fetchone()
    if not row:
        raise ApiError(404, "App not found.")
    label, api_name, description, icon, color, landing, status, tabs = _clean_app_body(conn, user["org_id"], body or {}, row)
    conn.execute(
        """UPDATE apps SET api_name = ?, label = ?, description = ?, icon = ?, color = ?, landing = ?, status = ?, updated_at = ?
           WHERE id = ?""",
        (api_name, label, description, icon, color, landing, status, now_iso(), app_id),
    )
    if tabs is not None:
        _write_app_tabs(conn, user["org_id"], app_id, tabs)
    if "permissions" in (body or {}):
        _write_app_permissions(conn, app_id, body.get("permissions"))
    audit.log_event(conn, user["org_id"], user["id"], "app.update", "app", app_id, f"Updated app {label}")
    return serialize_app(conn, conn.execute("SELECT * FROM apps WHERE id = ?", (app_id,)).fetchone(), include_config=True)


def app_action(conn, user, app_id, action):
    row = conn.execute("SELECT * FROM apps WHERE id = ? AND org_id = ?", (app_id, user["org_id"])).fetchone()
    if not row:
        raise ApiError(404, "App not found.")
    if action == "publish":
        tabs = conn.execute("SELECT COUNT(*) AS n FROM app_tabs WHERE app_id = ?", (app_id,)).fetchone()["n"]
        if not tabs:
            raise ApiError(400, "Add at least one tab before publishing the app.")
        new_status = "published"
    elif action == "archive":
        new_status = "archived"
    elif action == "activate":
        new_status = "draft"
    else:
        raise ApiError(400, "Unsupported app action.")
    conn.execute("UPDATE apps SET status = ?, updated_at = ? WHERE id = ?", (new_status, now_iso(), app_id))
    audit.log_event(conn, user["org_id"], user["id"], f"app.{action}", "app", app_id, f"App {row['label']} -> {new_status}")
    return serialize_app(conn, conn.execute("SELECT * FROM apps WHERE id = ?", (app_id,)).fetchone(), include_config=True)


def clone_app(conn, user, app_id, body):
    source = conn.execute("SELECT * FROM apps WHERE id = ? AND org_id = ?", (app_id, user["org_id"])).fetchone()
    if not source:
        raise ApiError(404, "App not found.")
    tabs = [tab["object_api"] for tab in conn.execute(
        "SELECT o.api_name AS object_api FROM app_tabs t JOIN objects o ON o.id = t.object_id WHERE t.app_id = ? ORDER BY t.sort_order",
        (app_id,),
    ).fetchall()]
    perms = [{"subject_type": p["subject_type"], "subject_id": p["subject_id"],
              "can_access": bool(p["can_access"])} for p in conn.execute(
        "SELECT subject_type, subject_id, can_access FROM app_permissions WHERE app_id = ?", (app_id,)
    ).fetchall()]
    name = str((body or {}).get("label") or f"{source['label']} Copy").strip()
    payload = {
        "label": name, "description": source["description"], "icon": source["icon"], "color": source["color"],
        "landing": source["landing"], "tabs": tabs, "permissions": perms, "status": "draft",
    }
    return create_app(conn, user, payload)


# -------------------------------------------------------- validation rules

def list_validation_rules(conn, obj):
    rows = conn.execute("SELECT * FROM validation_rules WHERE object_id = ? ORDER BY name", (obj["id"],)).fetchall()
    return [{"id": r["id"], "object_id": r["object_id"], "name": r["name"], "error_message": r["error_message"],
             "formula": r["formula"], "active": bool(r["active"]), "created_at": r["created_at"]} for r in rows]


def save_validation_rule(conn, obj, body, rule_id=None):
    fields_by_api = {f["api_name"] for f in meta.get_fields(conn, obj["id"])}
    name = str((body or {}).get("name") or "").strip()
    formula = str((body or {}).get("formula") or "").strip()
    message = str((body or {}).get("error_message") or "").strip()
    if not name or not message:
        raise ApiError(400, "Rule name and error message are required.")
    try:
        formulas.validate_formula(formula, fields_by_api)
    except formulas.FormulaError as exc:
        raise ApiError(400, f"Formula is not valid: {exc}") if not str(exc).startswith("Formula") else ApiError(400, str(exc) if str(exc).endswith(".") else str(exc) + ".")
    active = bool((body or {}).get("active", True))
    if rule_id:
        row = conn.execute("SELECT * FROM validation_rules WHERE id = ? AND object_id = ?", (rule_id, obj["id"])).fetchone()
        if not row:
            raise ApiError(404, "Validation rule not found.")
        conn.execute(
            "UPDATE validation_rules SET name = ?, error_message = ?, formula = ?, active = ? WHERE id = ?",
            (name, message, formula, 1 if active else 0, rule_id),
        )
    else:
        if conn.execute("SELECT 1 FROM validation_rules WHERE object_id = ? AND lower(name) = lower(?)", (obj["id"], name)).fetchone():
            raise ApiError(400, f"A validation rule named {name} already exists.")
        rule_id = meta.new_id("vr")
        conn.execute(
            "INSERT INTO validation_rules (id, org_id, object_id, name, error_message, formula, active, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (rule_id, obj["org_id"], obj["id"], name, message, formula, 1 if active else 0, now_iso()),
        )
    return next(r for r in list_validation_rules(conn, obj) if r["id"] == rule_id)


def evaluate_validation_rules(conn, obj, data):
    rules = conn.execute("SELECT * FROM validation_rules WHERE object_id = ? AND active = 1", (obj["id"],)).fetchall()
    for rule in rules:
        try:
            failed = formulas._truthy(formulas.evaluate(rule["formula"], data or {}))
        except formulas.FormulaError:
            failed = False
        if failed:
            fields_map = {}
            for field in meta.get_fields(conn, obj["id"]):
                if field["api_name"] in rule["formula"]:
                    fields_map[field["api_name"]] = rule["error_message"]
                    break
            if not fields_map:
                fields_map = {"_rule": rule["error_message"]}
            raise ApiError(400, rule["error_message"], fields_map)


# ------------------------------------------------------------ automation

def serialize_automation(row):
    return {
        "id": row["id"], "object_id": row["object_id"], "name": row["name"], "trigger": row["trigger"],
        "condition": row["condition"], "actions": _loads(row["actions"], []), "status": row["status"],
        "version": row["version"], "created_at": row["created_at"], "updated_at": row["updated_at"],
    }


def list_automations(conn, obj):
    return [serialize_automation(r) for r in conn.execute(
        "SELECT * FROM automation_rules WHERE object_id = ? ORDER BY name", (obj["id"],)
    ).fetchall()]


def _validate_actions(conn, obj, actions):
    if not isinstance(actions, list) or not actions:
        raise ApiError(400, "Add at least one action.")
    if len(actions) > 20:
        raise ApiError(400, "A rule can have at most 20 actions.")
    clean = []
    for action in actions:
        if not isinstance(action, dict):
            raise ApiError(400, "Each action must be an object.")
        atype = action.get("type")
        if atype == "field_update":
            field = action.get("field")
            if not field or not meta.get_object_field(conn, obj["id"], field):
                raise ApiError(400, f"Field update action needs a valid field on {obj['label']}.")
            clean.append({"type": atype, "field": field, "value": action.get("value")})
        elif atype == "create_record":
            target = meta.get_object_by_api(conn, str(action.get("object") or ""), obj["org_id"])
            if not target:
                raise ApiError(400, "Create record action needs a target object in this tenant.")
            values = action.get("values") or {}
            if not isinstance(values, dict):
                raise ApiError(400, "Create record values must be an object.")
            clean.append({"type": atype, "object": target["api_name"], "values": values})
        elif atype == "send_email":
            if not action.get("to") or not action.get("subject"):
                raise ApiError(400, "Send email action needs to and subject.")
            clean.append({"type": atype, "to": action.get("to"), "subject": action.get("subject"), "body": action.get("body") or ""})
        else:
            raise ApiError(400, "Action type must be field_update, create_record, or send_email.")
    return clean


def save_automation(conn, obj, body, rule_id=None):
    fields_by_api = {f["api_name"] for f in meta.get_fields(conn, obj["id"])}
    name = str((body or {}).get("name") or "").strip()
    trigger = str((body or {}).get("trigger") or "after_save")
    if not name or trigger not in ("before_save", "after_save"):
        raise ApiError(400, "Rule name and trigger (before_save or after_save) are required.")
    condition = str((body or {}).get("condition") or "").strip()
    try:
        formulas.validate_formula(condition or "TRUE", fields_by_api)
    except formulas.FormulaError as exc:
        raise ApiError(400, str(exc))
    actions = _validate_actions(conn, obj, (body or {}).get("actions"))
    status = str((body or {}).get("status") or "draft")
    if status not in ("draft", "published"):
        raise ApiError(400, "Status must be draft or published.")
    now = now_iso()
    if rule_id:
        row = conn.execute("SELECT * FROM automation_rules WHERE id = ? AND object_id = ?", (rule_id, obj["id"])).fetchone()
        if not row:
            raise ApiError(404, "Automation rule not found.")
        conn.execute(
            """UPDATE automation_rules SET name = ?, trigger = ?, condition = ?, actions = ?, status = ?,
               version = version + 1, updated_at = ? WHERE id = ?""",
            (name, trigger, condition, json.dumps(actions), status, now, rule_id),
        )
    else:
        if conn.execute("SELECT 1 FROM automation_rules WHERE object_id = ? AND lower(name) = lower(?)", (obj["id"], name)).fetchone():
            raise ApiError(400, f"An automation rule named {name} already exists.")
        rule_id = meta.new_id("auto")
        conn.execute(
            """INSERT INTO automation_rules (id, org_id, object_id, name, trigger, condition, actions, status, version, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)""",
            (rule_id, obj["org_id"], obj["id"], name, trigger, condition, json.dumps(actions), status, now, now),
        )
    return serialize_automation(conn.execute("SELECT * FROM automation_rules WHERE id = ?", (rule_id,)).fetchone())


def delete_automation(conn, obj, rule_id):
    row = conn.execute("SELECT * FROM automation_rules WHERE id = ? AND object_id = ?", (rule_id, obj["id"])).fetchone()
    if not row:
        raise ApiError(404, "Automation rule not found.")
    conn.execute("DELETE FROM automation_rules WHERE id = ?", (rule_id,))


def _log_run(conn, org_id, rule_id, record_id, status, message=""):
    conn.execute(
        "INSERT INTO automation_runs (id, org_id, rule_id, record_id, status, message, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (meta.new_id("run"), org_id, rule_id, record_id or "", status, message[:500], now_iso()),
    )


def run_automations(conn, obj, record_id, data, actor_id, trigger, depth=0):
    """Evaluate published rules for a record. Return the possibly updated data.

    Recursion depth is limited to 3 chained creates. A rule failure is recorded
    in automation_runs and does not hide the saved record.
    """
    from . import records as record_service
    rules = conn.execute(
        "SELECT * FROM automation_rules WHERE object_id = ? AND status = 'published' AND trigger = ? ORDER BY created_at",
        (obj["id"], trigger),
    ).fetchall()
    if not rules:
        return data
    for rule in rules:
        if not formulas.evaluate_condition(rule["condition"], data):
            continue
        actions = _loads(rule["actions"], [])
        try:
            if trigger == "before_save":
                for action in actions:
                    if action.get("type") == "field_update":
                        data[action["field"]] = _render_value(action.get("value"), data)
            else:
                for action in actions:
                    atype = action.get("type")
                    if atype == "field_update":
                        value = _render_value(action.get("value"), data)
                        if data.get(action["field"]) != value:
                            data[action["field"]] = value
                            conn.execute(
                                "UPDATE records SET data = ?, updated_at = ?, version = version + 1 WHERE id = ?",
                                (json.dumps(record_service.finalize_data(conn, obj, data), ensure_ascii=False), now_iso(), record_id),
                            )
                    elif atype == "create_record":
                        target = meta.get_object_by_api(conn, action["object"], obj["org_id"])
                        if target and depth < 3:
                            values = {key: _render_value(val, data) for key, val in action.get("values", {}).items()}
                            record_service.create_system_record(conn, obj["org_id"], target, values, actor_id, depth=depth + 1)
                    elif atype == "send_email":
                        payload = {"to": _render_value(action.get("to"), data), "subject": _render_value(action.get("subject"), data),
                                   "body": _render_value(action.get("body") or "", data), "source": f"automation:{rule['id']}"}
                        record_service.enqueue_job(conn, obj["org_id"], "email.send", payload, dedupe_key=f"auto:{rule['id']}:{record_id}:{action['subject'][:40]}")
            _log_run(conn, obj["org_id"], rule["id"], record_id, "success", f"Ran {len(actions)} action(s) on {trigger}.")
        except Exception as exc:  # keep the primary save; surface the failure in run history
            _log_run(conn, obj["org_id"], rule["id"], record_id, "failed", str(exc))
    return data


def _render_value(value, data):
    if isinstance(value, str):
        def repl(match):
            return str(data.get(match.group(1), "") or "")
        if value.startswith("{") and value.endswith("}") and value.count("{") == 1:
            raw = data.get(value[1:-1])
            return raw
        return re.sub(r"\{([A-Za-z0-9_]+)\}", repl, value)
    return value


def automation_runs(conn, org_id, limit=50):
    rows = conn.execute(
        """SELECT r.*, a.name AS rule_name, o.api_name AS object_api
           FROM automation_runs r LEFT JOIN automation_rules a ON a.id = r.rule_id
           LEFT JOIN objects o ON o.id = a.object_id
           WHERE r.org_id = ? ORDER BY r.created_at DESC LIMIT ?""",
        (org_id, int(limit)),
    ).fetchall()
    return [{"id": r["id"], "rule_id": r["rule_id"], "rule_name": r["rule_name"] or "Deleted rule",
             "object_api": r["object_api"], "record_id": r["record_id"], "status": r["status"],
             "message": r["message"], "created_at": r["created_at"]} for r in rows]
