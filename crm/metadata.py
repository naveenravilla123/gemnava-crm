"""Object metadata, validation, formula evaluation, and record serialization."""

import json
import math
import re
import secrets
from datetime import datetime, timezone

from . import formulas
from . import security
from .database import now_iso
from .errors import ApiError

FIELD_TYPES = {
    "text": "Text",
    "textarea": "Long Text",
    "email": "Email",
    "phone": "Phone",
    "url": "URL",
    "number": "Integer",
    "integer": "Integer",
    "decimal": "Decimal",
    "currency": "Currency",
    "percent": "Percent",
    "date": "Date",
    "datetime": "Date Time",
    "checkbox": "Checkbox",
    "picklist": "Picklist",
    "multipicklist": "Multi-Select Picklist",
    "lookup": "Lookup Relationship",
    "master_detail": "Master-Detail Relationship",
    "one_to_one": "One-to-One Relationship",
    "formula": "Formula",
    "autonumber": "Auto Number",
}

CUSTOM_API_SUFFIX = "__c"
API_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*__c$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
OWD_VALUES = ("private", "read", "edit")
UNIQUE_BLOCKED_TYPES = ("textarea", "checkbox", "multipicklist", "formula")
READONLY_TYPES = ("formula", "autonumber")
LOOKUP_TYPES = ("lookup", "master_detail", "one_to_one")
NUMBER_TYPES = ("number", "integer", "decimal", "currency", "percent")
USER_TARGET = "User"


def new_id(prefix):
    return f"{prefix}_{secrets.token_hex(8)}"


def is_admin_context(user):
    return bool(user["profile_is_admin"])


def get_object_by_api(conn, api_name, org_id=None):
    if org_id:
        return conn.execute("SELECT * FROM objects WHERE api_name = ? AND org_id = ?", (api_name, org_id)).fetchone()
    return conn.execute("SELECT * FROM objects WHERE api_name = ?", (api_name,)).fetchone()


def get_object_by_id(conn, object_id):
    return conn.execute("SELECT * FROM objects WHERE id = ?", (object_id,)).fetchone()


def get_object_field(conn, object_id, api_name):
    return conn.execute("SELECT * FROM fields WHERE object_id = ? AND api_name = ?", (object_id, api_name)).fetchone()


def get_fields(conn, object_id, include_system=True):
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


def field_readonly(field):
    return bool(field["readonly"]) if "readonly" in field.keys() else False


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
        "readonly": bool(field_readonly(field) or field["type"] in READONLY_TYPES),
        "default_value": field["default_value"],
        "precision": field["precision"],
        "scale": field["scale"],
        "formula": field["formula"],
        "auto_format": field["auto_format"],
        "controlling_field": field["controlling_field"],
        "delete_rule": field["delete_rule"],
        "reference_cardinality": field["reference_cardinality"],
        "description": field["description"] or "",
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
        "archived": bool(obj["archived_at"]) if "archived_at" in obj.keys() else False,
        "archived_at": obj["archived_at"] if "archived_at" in obj.keys() else None,
        "name_field_type": obj["name_field_type"] if "name_field_type" in obj.keys() else "text",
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
    for key in ("Name", "Subject", "Title"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    first = data.get("FirstName")
    last = data.get("LastName")
    if isinstance(first, str) or isinstance(last, str):
        full = " ".join(part.strip() for part in (first, last) if isinstance(part, str) and part.strip())
        if full:
            return full
    for key in ("Email", "Email__c", "Company", "CaseNumber", "SerialNumber"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def compute_formula_fields(conn, obj, data):
    """Compute formula field values from raw record data."""
    result = {}
    fields = conn.execute("SELECT * FROM fields WHERE object_id = ? AND type = 'formula'", (obj["id"],)).fetchall()
    if not fields:
        return result
    env = dict(data or {})
    for field in fields:
        try:
            result[field["api_name"]] = formulas.evaluate(field["formula"] or "", env)
        except formulas.FormulaError:
            result[field["api_name"]] = None
    return result


def _resolve_actor_name(conn, actor_id, org_id, cache):
    if not actor_id:
        return "Unknown"
    key = ("actor", actor_id)
    if key in cache:
        return cache[key]
    row = conn.execute(
        "SELECT u.name FROM users u JOIN tenant_memberships m ON m.user_id = u.id WHERE u.id = ? AND m.org_id = ?",
        (actor_id, org_id),
    ).fetchone()
    name = row["name"] if row else "Unknown historical user"
    cache[key] = name
    return name


def system_fields(conn, obj, record, cache=None):
    cache = cache if cache is not None else {}
    return {
        "Id": record["id"],
        "CreatedDate": record["created_at"],
        "CreatedById": record["created_by_id"],
        "CreatedByName": _resolve_actor_name(conn, record["created_by_id"], obj["org_id"], cache),
        "LastModifiedDate": record["updated_at"],
        "LastModifiedById": record["updated_by_id"],
        "LastModifiedByName": _resolve_actor_name(conn, record["updated_by_id"], obj["org_id"], cache),
        "SystemModstamp": record["updated_at"],
        "OwnerId": record["owner_id"],
        "Version": record["version"] if "version" in record.keys() else 1,
    }


def lookup_title(conn, target_api, record_id, cache=None, org_id=None):
    if not record_id:
        return ""
    if cache is not None and record_id in cache:
        return cache[record_id]
    if target_api == USER_TARGET:
        row = conn.execute("SELECT name, org_id FROM users WHERE id = ?", (record_id,)).fetchone()
        title = row["name"] if row else "Unknown user"
    else:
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


def record_payload(conn, user, obj, visible_fields, record, obj_perm=None, lookup_cache=None, access=None,
                   record_type=None):
    """Serialize a record with only readable fields. Return None when unreadable."""
    access = access or security.record_access(conn, user, obj, record, obj_perm)
    if not access["can_read"]:
        return None
    try:
        data = json.loads(record["data"] or "{}")
    except ValueError:
        data = {}
    computed = compute_formula_fields(conn, obj, data)
    values = {}
    for field in visible_fields:
        api_name = field["api_name"]
        if field["type"] == "formula":
            values[api_name] = computed.get(api_name)
        elif field["type"] == "autonumber" and not data.get(api_name):
            values[api_name] = autonumber_preview(conn, obj, field)
        else:
            values[api_name] = data.get(api_name)
    display = {}
    for field in visible_fields:
        if field["type"] in LOOKUP_TYPES:
            value = data.get(field["api_name"])
            display[field["api_name"]] = lookup_title(conn, field["reference_to"], value, lookup_cache) if value else ""
    owner = conn.execute("SELECT id, name FROM users WHERE id = ?", (record["owner_id"],)).fetchone()
    title = record_title(obj["api_name"], values) or "Untitled"
    cache = lookup_cache if lookup_cache is not None else {}
    payload = {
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
        "system": system_fields(conn, obj, record, cache),
    }
    if record_type:
        payload["record_type"] = record_type
    elif "record_type_id" in record.keys() and record["record_type_id"]:
        rt = conn.execute("SELECT * FROM record_types WHERE id = ?", (record["record_type_id"],)).fetchone()
        if rt:
            payload["record_type"] = {"id": rt["id"], "api_name": rt["api_name"], "label": rt["label"]}
    return payload


def autonumber_preview(conn, obj, field):
    row = conn.execute(
        "SELECT next_value FROM autonumbers WHERE object_id = ? AND field_id = ?", (obj["id"], field["id"])
    ).fetchone()
    return format_autonumber(field, obj, row["next_value"] if row else 1)


def format_autonumber(field, obj, value):
    fmt = field["auto_format"] or (obj["auto_number_format"] if "auto_number_format" in obj.keys() else "") or "REC-{0000}"
    now = datetime.now(timezone.utc)
    fmt = fmt.replace("{YYYY}", now.strftime("%Y")).replace("{MM}", now.strftime("%m"))
    match = re.search(r"\{0+\}", fmt)
    if match:
        width = len(match.group(0)) - 2
        fmt = fmt[:match.start()] + str(int(value)).zfill(width) + fmt[match.end():]
    return fmt


def next_autonumber(conn, obj, field):
    row = conn.execute(
        "SELECT next_value FROM autonumbers WHERE object_id = ? AND field_id = ?", (obj["id"], field["id"])
    ).fetchone()
    value = row["next_value"] if row else 1
    if row:
        conn.execute(
            "UPDATE autonumbers SET next_value = ? WHERE object_id = ? AND field_id = ?",
            (value + 1, obj["id"], field["id"]),
        )
    else:
        conn.execute(
            "INSERT INTO autonumbers (object_id, field_id, next_value) VALUES (?, ?, ?)",
            (obj["id"], field["id"], value + 1),
        )
    return format_autonumber(field, obj, value)


def lookup_options(conn, user, fields, field_perms, obj=None):
    """List accessible target records for each editable lookup field, scoped to the tenant."""
    targets = []
    for field in fields:
        target_api = field["reference_to"]
        if (
            field["type"] in LOOKUP_TYPES
            and target_api
            and field_perms.get(field["id"], {}).get("can_edit")
            and not field_readonly(field)
            and target_api not in targets
        ):
            targets.append(target_api)

    result = {}
    for target_api in targets:
        items = []
        if target_api == USER_TARGET:
            rows = conn.execute(
                "SELECT u.id AS id, u.name AS name FROM users u JOIN tenant_memberships m ON m.user_id = u.id WHERE m.org_id = ? AND m.active = 1 ORDER BY u.name",
                (user["org_id"],),
            ).fetchall()
            items = [{"id": row["id"], "label": row["name"]} for row in rows]
        else:
            target_obj = get_object_by_api(conn, target_api, user["org_id"])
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


def _parse_default(field):
    raw = field["default_value"]
    if raw is None or raw == "":
        return None
    ftype = field["type"]
    try:
        if ftype == "checkbox":
            return str(raw).lower() in ("true", "1", "yes")
        if ftype in NUMBER_TYPES:
            num = float(raw)
            return int(num) if ftype in ("number", "integer") else num
        if ftype == "multipicklist":
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, list) else []
        if ftype == "lookup" or ftype in LOOKUP_TYPES:
            return raw
    except (TypeError, ValueError):
        return None
    return raw


def _clean_value(conn, user, obj, field, value, system=False, picklist_override=None):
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
        if ftype in ("number", "integer", "decimal", "currency", "percent", "date", "datetime", "picklist", "multipicklist") or ftype in LOOKUP_TYPES:
            return None if ftype != "multipicklist" else []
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

    if ftype in ("number", "integer"):
        if isinstance(value, bool):
            _field_error(api_name, f"{label} must be a whole number.")
        if isinstance(value, str) and not value.strip():
            missing()
            return None
        try:
            number = float(value)
        except (TypeError, ValueError):
            _field_error(api_name, f"{label} must be a whole number.")
        if not math.isfinite(number) or not number.is_integer():
            _field_error(api_name, f"{label} must be a whole number.")
        return int(number)

    if ftype in ("decimal", "currency", "percent"):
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
        scale = field["scale"] if field["scale"] is not None else (2 if ftype in ("decimal", "currency") else 6)
        number = round(number, int(scale))
        return int(number) if float(number).is_integer() else number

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

    if ftype == "datetime":
        if not isinstance(value, str) or not value.strip():
            missing()
            return None
        cleaned = value.strip().replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(cleaned)
        except ValueError:
            _field_error(api_name, f"{label} must be a date and time in YYYY-MM-DDTHH:MM format.")
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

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
        options = picklist_override if picklist_override is not None else parse_picklist(field["picklist_values"])
        if cleaned not in options:
            _field_error(api_name, f"{label} must be one of: {', '.join(options)}.")
        return cleaned

    if ftype == "multipicklist":
        options = picklist_override if picklist_override is not None else parse_picklist(field["picklist_values"])
        if isinstance(value, str):
            value = [part.strip() for part in value.split(";") if part.strip()]
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            _field_error(api_name, f"{label} must be a list of values.")
        cleaned = []
        for item in value:
            item = item.strip()
            if not item:
                continue
            if item not in options:
                _field_error(api_name, f"{label} must use values from: {', '.join(options)}.")
            if item not in cleaned:
                cleaned.append(item)
        if required and not cleaned:
            missing()
        return cleaned

    if ftype in LOOKUP_TYPES:
        if not isinstance(value, str) or not value.strip():
            missing()
            return None
        cleaned = value.strip()
        if field["reference_to"] == USER_TARGET:
            target_user = conn.execute(
                "SELECT u.id FROM users u JOIN tenant_memberships m ON m.user_id = u.id WHERE u.id = ? AND m.org_id = ? AND u.active = 1",
                (cleaned, obj["org_id"]),
            ).fetchone()
            if not target_user:
                _field_error(api_name, f"{label} must reference an active user in this tenant.")
            return cleaned
        target_obj = get_object_by_api(conn, field["reference_to"] or "", obj["org_id"])
        if not target_obj:
            _field_error(api_name, f"{label} points to a missing object.")
        target = conn.execute("SELECT * FROM records WHERE id = ? AND object_id = ?", (cleaned, target_obj["id"])).fetchone()
        if not target:
            _field_error(api_name, f"{label} must reference an existing {target_obj['label']} in this tenant.")
        if not system:
            target_perm = security.effective_object_permission(conn, user, target_obj)
            access = security.record_access(conn, user, target_obj, target, target_perm)
            if not access["can_read"]:
                _field_error(api_name, f"You do not have access to the selected {target_obj['label']}.", 403)
        return cleaned

    _field_error(api_name, f"{label} has an unsupported field type.")


def _unique_key(value):
    if isinstance(value, str):
        return value.strip().casefold()
    if isinstance(value, list):
        return tuple(_unique_key(item) for item in value)
    return value


def clean_record_data(conn, user, obj, all_fields, field_perms, payload, existing=None, existing_id=None,
                      system=False, record_type_id=None):
    """Validate and clean record input for create, update, import, or business flows.

    - Unknown, protected, and non-editable fields are rejected.
    - Required, type, picklist, lookup, validation, uniqueness, and one-to-one rules run.
    - Auto-number and formula fields are generated on the server.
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
        if field["type"] in READONLY_TYPES or field_readonly(field):
            raise ApiError(403, f"{field['label']} is read-only and set by the server.")
        if not system and not field_perms.get(field["id"], {}).get("can_edit"):
            raise ApiError(403, f"You do not have permission to edit {field['label']}.")

    rt_picklists = {}
    if record_type_id:
        rt = conn.execute("SELECT * FROM record_types WHERE id = ? AND object_id = ?", (record_type_id, obj["id"])).fetchone()
        if rt:
            try:
                rt_picklists = json.loads(rt["picklist_values"] or "{}")
            except ValueError:
                rt_picklists = {}

    candidate = {} if creating else dict(existing)

    for field in all_fields:
        api_name = field["api_name"]
        ftype = field["type"]
        editable = True if system else bool(field_perms.get(field["id"], {}).get("can_edit"))
        if ftype in READONLY_TYPES or field_readonly(field):
            editable = False

        if api_name in payload:
            candidate[api_name] = _clean_value(conn, user, obj, field, payload[api_name], system=system,
                                               picklist_override=rt_picklists.get(api_name))
            continue

        if creating:
            if ftype == "autonumber":
                candidate[api_name] = next_autonumber(conn, obj, field)
                continue
            if ftype == "formula":
                continue
            default = _parse_default(field)
            if default is not None and editable and not field_readonly(field):
                if ftype in LOOKUP_TYPES:
                    try:
                        candidate[api_name] = _clean_value(conn, user, obj, field, default, system=system)
                    except ApiError:
                        pass
                else:
                    candidate[api_name] = _clean_value(conn, user, obj, field, default, system=system,
                                                       picklist_override=rt_picklists.get(api_name))
                continue
            if field["required"] and editable:
                _field_error(api_name, f"{field['label']} is required.")
            if field["required"] and not editable:
                message = f"{field['label']} is required, but you do not have permission to edit it."
                _field_error(api_name, message, 400)
            if ftype == "checkbox" and editable:
                candidate[api_name] = False
            if ftype == "multipicklist" and editable:
                candidate[api_name] = []

    # Unique and one-to-one constraints.
    for field in all_fields:
        api_name = field["api_name"]
        enforce = field["unique_flag"]
        if not enforce:
            continue
        value = candidate.get(api_name)
        if value is None or value == "" or value == []:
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

    for field in all_fields:
        if field["type"] == "one_to_one" and candidate.get(field["api_name"]):
            value = candidate[field["api_name"]]
            rows = conn.execute("SELECT id, data FROM records WHERE object_id = ?", (obj["id"],)).fetchall()
            for row in rows:
                if existing_id and row["id"] == existing_id:
                    continue
                try:
                    other = json.loads(row["data"] or "{}")
                except ValueError:
                    other = {}
                if other.get(field["api_name"]) == value:
                    _field_error(field["api_name"], f"{field['label']} is one-to-one. This record is already linked.")

    # Validation rules see formula results too.
    from . import platform
    full = dict(candidate)
    full.update(compute_formula_fields(conn, obj, candidate))
    platform.evaluate_validation_rules(conn, obj, full)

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
    name_field_type="text",
    auto_number_format="",
):
    from . import platform
    now = now_iso()
    object_id = new_id("obj")
    if sort_order is None:
        sort_order = _next_sort_order(conn, "objects", "org_id = ?", (org_id,))
    conn.execute(
        """
        INSERT INTO objects
            (id, org_id, api_name, label, plural_label, kind, description, owd,
             grant_hierarchy, is_system, sort_order, created_at, name_field_type, auto_number_format)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            object_id, org_id, api_name, label, plural_label, kind, description, owd,
            1 if grant_hierarchy else 0, 1 if is_system else 0, sort_order, now,
            "autonumber" if name_field_type == "autonumber" else "text",
            auto_number_format if name_field_type == "autonumber" else "",
        ),
    )
    create_field_definition(
        conn, object_id,
        label="Name" if name_field_type != "autonumber" else "Name",
        api_name="Name",
        ftype="autonumber" if name_field_type == "autonumber" else "text",
        required=True,
        sort_order=1,
        is_system=True,
        auto_format=auto_number_format or "REC-{0000}",
    )
    obj = get_object_by_id(conn, object_id)
    platform.ensure_default_layout(conn, org_id, obj)
    return obj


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
    default_value=None,
    precision=None,
    scale=None,
    formula=None,
    auto_format=None,
    controlling_field=None,
    delete_rule="restrict",
    reference_cardinality="many_to_one",
    description="",
    readonly=False,
    layout_object=None,
):
    field_id = new_id("fld")
    if sort_order is None:
        sort_order = _next_sort_order(conn, "fields", "object_id = ?", (object_id,))
    picklist_json = json.dumps(picklist_values, ensure_ascii=False) if picklist_values is not None else None
    conn.execute(
        """
        INSERT INTO fields
            (id, object_id, api_name, label, type, required, unique_flag,
             reference_to, picklist_values, sort_order, is_system, default_value, precision, scale,
             formula, auto_format, controlling_field, delete_rule, reference_cardinality, description, readonly)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            field_id, object_id, api_name, label, ftype,
            1 if required else 0, 1 if unique_flag else 0, reference_to, picklist_json,
            sort_order, 1 if is_system else 0, default_value, precision, scale,
            formula, auto_format, controlling_field, delete_rule or "restrict",
            reference_cardinality or "many_to_one", description or "", 1 if readonly else 0,
        ),
    )
    field = conn.execute("SELECT * FROM fields WHERE id = ?", (field_id,)).fetchone()
    obj = layout_object or get_object_by_id(conn, object_id)
    if obj and not is_system and api_name != "Name":
        from . import platform
        platform.add_field_to_default_layout(conn, obj["org_id"], obj, api_name)
    return field
