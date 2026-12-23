"""Object metadata, validation, and record serialization."""

import json
import math
import re
import secrets
from datetime import datetime

from . import security
from .database import now_iso
from .errors import ApiError

FIELD_TYPES = {
    "text": "Text",
    "textarea": "Text Area",
    "email": "Email",
    "phone": "Phone",
    "url": "URL",
    "number": "Number",
    "currency": "Currency",
    "percent": "Percent",
    "date": "Date",
    "checkbox": "Checkbox",
    "picklist": "Picklist",
    "lookup": "Lookup Relationship",
}

CUSTOM_API_SUFFIX = "__c"
API_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*__c$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
OWD_VALUES = ("private", "read", "edit")
UNIQUE_BLOCKED_TYPES = ("textarea", "checkbox")


def new_id(prefix):
    return f"{prefix}_{secrets.token_hex(8)}"


def get_object_by_api(conn, api_name):
    return conn.execute("SELECT * FROM objects WHERE api_name = ?", (api_name,)).fetchone()


def get_object_by_id(conn, object_id):
    return conn.execute("SELECT * FROM objects WHERE id = ?", (object_id,)).fetchone()


def get_fields(conn, object_id):
    return conn.execute(
        "SELECT * FROM fields WHERE object_id = ? ORDER BY sort_order, label", (object_id,)
    ).fetchall()


def parse_picklist(raw):
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return []
    return parsed if isinstance(parsed, list) else []


def serialize_field(field, access=None):
    item = {
        "id": field["id"],
        "api_name": field["api_name"],
        "label": field["label"],
        "type": field["type"],
        "type_label": FIELD_TYPES.get(field["type"], field["type"]),
        "required": bool(field["required"]),
        "unique": bool(field["unique_flag"]),
        "reference_to": field["reference_to"],
        "picklist_values": parse_picklist(field["picklist_values"]),
        "is_system": bool(field["is_system"]),
    }
    if access is not None:
        item["can_read"] = bool(access.get("can_read"))
        item["can_edit"] = bool(access.get("can_edit"))
    return item


def serialize_object(obj, fields, permission=None, record_count=None):
    item = {
        "id": obj["id"],
        "api_name": obj["api_name"],
        "label": obj["label"],
        "plural_label": obj["plural_label"],
        "kind": obj["kind"],
        "description": obj["description"] or "",
        "owd": obj["owd"],
        "grant_hierarchy": bool(obj["grant_hierarchy"]),
        "is_system": bool(obj["is_system"]),
        "fields": fields,
        "field_count": len(fields),
    }
    if permission is not None:
        item["permissions"] = permission
    if record_count is not None:
        item["record_count"] = record_count
    return item


def context_for_object(conn, user, obj):
    """Return object permission, all fields, readable fields, and field perms."""
    obj_perm = security.effective_object_permission(conn, user, obj)
    all_fields = get_fields(conn, obj["id"])
    field_perms = security.effective_field_permissions(conn, user, obj, all_fields, obj_perm)
    visible_fields = [field for field in all_fields if field_perms[field["id"]]["can_read"]]
    return obj_perm, all_fields, visible_fields, field_perms


def serialize_visible_fields(fields, field_perms):
    return [serialize_field(field, field_perms[field["id"]]) for field in fields]


def record_title(api_name, data):
    """Pick a human-friendly title from raw record data."""
    if not isinstance(data, dict):
        return ""
    for key in ("Name", "Subject"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    first = data.get("FirstName")
    last = data.get("LastName")
    if isinstance(first, str) or isinstance(last, str):
        full = " ".join(part.strip() for part in (first, last) if isinstance(part, str) and part.strip())
        if full:
            return full
    for key in ("Title", "Email"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def lookup_title(conn, target_api, record_id, cache=None):
    if not record_id:
        return ""
    if cache is not None and record_id in cache:
        return cache[record_id]
    row = conn.execute(
        """
        SELECT r.data, o.api_name, o.label
        FROM records r JOIN objects o ON o.id = r.object_id
        WHERE r.id = ?
        """,
        (record_id,),
    ).fetchone()
    if not row:
        title = "Unknown record"
    else:
        try:
            data = json.loads(row["data"] or "{}")
        except ValueError:
            data = {}
        title = record_title(row["api_name"], data) or f"{row['label']} record"
    if cache is not None:
        cache[record_id] = title
    return title


def record_payload(conn, user, obj, visible_fields, record, obj_perm=None, lookup_cache=None, access=None):
    """Serialize a record with only readable fields. Return None when unreadable."""
    access = access or security.record_access(conn, user, obj, record, obj_perm)
    if not access["can_read"]:
        return None
    try:
        data = json.loads(record["data"] or "{}")
    except ValueError:
        data = {}
    values = {field["api_name"]: data.get(field["api_name"]) for field in visible_fields}
    display = {}
    for field in visible_fields:
        if field["type"] == "lookup":
            value = data.get(field["api_name"])
            display[field["api_name"]] = lookup_title(conn, field["reference_to"], value, lookup_cache) if value else ""
    owner = conn.execute("SELECT id, name FROM users WHERE id = ?", (record["owner_id"],)).fetchone()
    title = record_title(obj["api_name"], values) or "Untitled"
    return {
        "id": record["id"],
        "object_api": obj["api_name"],
        "object_label": obj["label"],
        "title": title,
        "values": values,
        "display": display,
        "owner": {"id": owner["id"], "name": owner["name"]} if owner else {"id": "", "name": "Unknown"},
        "created_at": record["created_at"],
        "updated_at": record["updated_at"],
        "access": access,
    }


def lookup_options(conn, user, fields, field_perms):
    """List accessible target records for each editable lookup field."""
    targets = []
    for field in fields:
        target_api = field["reference_to"]
        if (
            field["type"] == "lookup"
            and target_api
            and field_perms.get(field["id"], {}).get("can_edit")
            and target_api not in targets
        ):
            targets.append(target_api)

    result = {}
    for target_api in targets:
        target_obj = get_object_by_api(conn, target_api)
        items = []
        if target_obj:
            target_perm = security.effective_object_permission(conn, user, target_obj)
            if target_perm["can_read"]:
                rows = conn.execute(
                    "SELECT * FROM records WHERE object_id = ? ORDER BY created_at", (target_obj["id"],)
                ).fetchall()
                for row in rows:
                    access = security.record_access(conn, user, target_obj, row, target_perm)
                    if not access["can_read"]:
                        continue
                    try:
                        data = json.loads(row["data"] or "{}")
                    except ValueError:
                        data = {}
                    items.append({"id": row["id"], "label": record_title(target_obj["api_name"], data) or "Untitled"})
        items.sort(key=lambda item: item["label"].casefold())
        result[target_api] = items
    return result


def _field_error(api_name, message, status=400):
    raise ApiError(status, message, {api_name: message})


def _clean_value(conn, user, field, value):
    api_name = field["api_name"]
    label = field["label"]
    ftype = field["type"]
    required = bool(field["required"])

    def missing():
        if required:
            _field_error(api_name, f"{label} is required.")

    if value is None:
        missing()
        if ftype == "checkbox":
            return False
        if ftype in ("number", "currency", "percent", "date", "picklist", "lookup"):
            return None
        return ""

    if ftype in ("text", "textarea", "email", "phone", "url"):
        if not isinstance(value, str):
            _field_error(api_name, f"{label} must be text.")
        cleaned = value.strip()
        if not cleaned:
            missing()
            return ""
        limit = 5000 if ftype == "textarea" else 255
        if len(cleaned) > limit:
            _field_error(api_name, f"{label} must be {limit} characters or fewer.")
        if ftype == "email" and not EMAIL_RE.match(cleaned):
            _field_error(api_name, f"{label} must be a valid email address.")
        if ftype == "url" and not cleaned.lower().startswith(("http://", "https://")):
            _field_error(api_name, f"{label} must start with http:// or https://.")
        return cleaned

    if ftype in ("number", "currency", "percent"):
        if isinstance(value, bool):
            _field_error(api_name, f"{label} must be a number.")
        if isinstance(value, str) and not value.strip():
            missing()
            return None
        try:
            number = float(value)
        except (TypeError, ValueError):
            _field_error(api_name, f"{label} must be a number.")
        if not math.isfinite(number):
            _field_error(api_name, f"{label} must be a number.")
        if ftype == "percent" and not (0 <= number <= 100):
            _field_error(api_name, f"{label} must be between 0 and 100.")
        return int(number) if number.is_integer() else round(number, 6)

    if ftype == "date":
        if not isinstance(value, str) or not value.strip():
            missing()
            return None
        cleaned = value.strip()
        try:
            if len(cleaned) != 10:
                raise ValueError
            datetime.strptime(cleaned, "%Y-%m-%d")
        except ValueError:
            _field_error(api_name, f"{label} must be a date in YYYY-MM-DD format.")
        return cleaned

    if ftype == "checkbox":
        if not isinstance(value, bool):
            _field_error(api_name, f"{label} must be true or false.")
        if required and not value:
            _field_error(api_name, f"{label} must be checked.")
        return value

    if ftype == "picklist":
        if not isinstance(value, str) or not value.strip():
            missing()
            return None
        cleaned = value.strip()
        options = parse_picklist(field["picklist_values"])
        if cleaned not in options:
            _field_error(api_name, f"{label} must be one of: {', '.join(options)}.")
        return cleaned

    if ftype == "lookup":
        if not isinstance(value, str) or not value.strip():
            missing()
            return None
        cleaned = value.strip()
        target_obj = get_object_by_api(conn, field["reference_to"] or "")
        if not target_obj:
            _field_error(api_name, f"{label} points to a missing object.")
        target = conn.execute("SELECT * FROM records WHERE id = ? AND object_id = ?", (cleaned, target_obj["id"])).fetchone()
        if not target:
            _field_error(api_name, f"{label} must reference an existing {target_obj['label']}.")
        target_perm = security.effective_object_permission(conn, user, target_obj)
        access = security.record_access(conn, user, target_obj, target, target_perm)
        if not access["can_read"]:
            _field_error(api_name, f"You do not have access to the selected {target_obj['label']}.", 403)
        return cleaned

    _field_error(api_name, f"{label} has an unsupported field type.")


def _unique_key(value):
    if isinstance(value, str):
        return value.strip().casefold()
    return value


def clean_record_data(conn, user, obj, all_fields, field_perms, payload, existing=None, existing_id=None):
    """Validate and clean record input for create or update.

    - Unknown fields are rejected.
    - Fields without field-level Edit are rejected if supplied.
    - Required, type, picklist, lookup, and uniqueness rules are enforced.
    - When existing is given, omitted fields stay unchanged.
    """
    if not isinstance(payload, dict):
        raise ApiError(400, "Request body must be a JSON object.")

    creating = existing is None
    fields_by_api = {field["api_name"]: field for field in all_fields}
    for key in payload:
        field = fields_by_api.get(key)
        if not field:
            raise ApiError(400, f"Unknown field: {key}")
        if not field_perms.get(field["id"], {}).get("can_edit"):
            raise ApiError(403, f"You do not have permission to edit {field['label']}.")

    candidate = {} if creating else dict(existing)

    for field in all_fields:
        api_name = field["api_name"]
        editable = bool(field_perms.get(field["id"], {}).get("can_edit"))

        if api_name in payload:
            candidate[api_name] = _clean_value(conn, user, field, payload[api_name])
            continue

        if creating:
            if field["required"] and editable:
                _field_error(api_name, f"{field['label']} is required.")
            if field["required"] and not editable:
                message = f"{field['label']} is required, but you do not have permission to edit it."
                _field_error(api_name, message, 400)
            if field["type"] == "checkbox" and editable:
                candidate[api_name] = False

    for field in all_fields:
        if not field["unique_flag"]:
            continue
        api_name = field["api_name"]
        value = candidate.get(api_name)
        if value is None or value == "":
            continue
        target_key = _unique_key(value)
        rows = conn.execute("SELECT id, data FROM records WHERE object_id = ?", (obj["id"],)).fetchall()
        for row in rows:
            if existing_id and row["id"] == existing_id:
                continue
            try:
                other = json.loads(row["data"] or "{}")
            except ValueError:
                other = {}
            if _unique_key(other.get(api_name)) == target_key:
                _field_error(api_name, f"{field['label']} must be unique. Another record already uses this value.")

    return candidate


def normalize_custom_api_name(raw, label="API name"):
    name = str(raw or "").strip()
    if not name:
        raise ApiError(400, f"{label} is required.")
    if not name.endswith(CUSTOM_API_SUFFIX):
        name += CUSTOM_API_SUFFIX
    if len(name) > 60 or not API_NAME_RE.match(name):
        raise ApiError(
            400,
            f"{label} must start with a letter, use only letters, numbers, and underscores, and end with __c.",
        )
    return name


def _next_sort_order(conn, table, where, params):
    row = conn.execute(f"SELECT COALESCE(MAX(sort_order), 0) AS n FROM {table} WHERE {where}", params).fetchone()
    return int(row["n"]) + 1


def create_object_definition(
    conn,
    org_id,
    label,
    plural_label,
    api_name,
    kind="custom",
    description="",
    owd="private",
    grant_hierarchy=True,
    is_system=False,
    sort_order=None,
):
    now = now_iso()
    object_id = new_id("obj")
    if sort_order is None:
        sort_order = _next_sort_order(conn, "objects", "org_id = ?", (org_id,))
    conn.execute(
        """
        INSERT INTO objects
            (id, org_id, api_name, label, plural_label, kind, description, owd,
             grant_hierarchy, is_system, sort_order, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            object_id,
            org_id,
            api_name,
            label,
            plural_label,
            kind,
            description,
            owd,
            1 if grant_hierarchy else 0,
            1 if is_system else 0,
            sort_order,
            now,
        ),
    )
    create_field_definition(
        conn,
        object_id,
        label="Name",
        api_name="Name",
        ftype="text",
        required=True,
        sort_order=1,
        is_system=True,
    )
    return get_object_by_id(conn, object_id)


def create_field_definition(
    conn,
    object_id,
    label,
    api_name,
    ftype,
    required=False,
    unique_flag=False,
    reference_to=None,
    picklist_values=None,
    sort_order=None,
    is_system=False,
):
    field_id = new_id("fld")
    if sort_order is None:
        sort_order = _next_sort_order(conn, "fields", "object_id = ?", (object_id,))
    picklist_json = json.dumps(picklist_values, ensure_ascii=False) if picklist_values is not None else None
    conn.execute(
        """
        INSERT INTO fields
            (id, object_id, api_name, label, type, required, unique_flag,
             reference_to, picklist_values, sort_order, is_system)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            field_id,
            object_id,
            api_name,
            label,
            ftype,
            1 if required else 0,
            1 if unique_flag else 0,
            reference_to,
            picklist_json,
            sort_order,
            1 if is_system else 0,
        ),
    )
    return conn.execute("SELECT * FROM fields WHERE id = ?", (field_id,)).fetchone()
