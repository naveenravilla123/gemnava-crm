"""Data import/export and versioned metadata package transport."""

import csv
import io
import json
from datetime import datetime, timezone

from . import audit
from . import metadata as meta
from . import platform
from . import records as record_service
from .database import now_iso
from .errors import ApiError

PACKAGE_FORMAT = "gemnava-metadata/1"
MAX_IMPORT_ROWS = 500
CSV_INJECTION_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _loads(raw, fallback):
    try:
        value = json.loads(raw) if raw else fallback
    except (TypeError, ValueError):
        return fallback
    return value if isinstance(value, type(fallback)) else fallback


# ------------------------------------------------------------------- imports

def object_capabilities(conn, user, api_name):
    obj = meta.get_object_by_api(conn, api_name, user["org_id"])
    if not obj or obj["archived_at"]:
        raise ApiError(404, f"Object not found: {api_name}")
    perm, all_fields, visible, field_perms = meta.context_for_object(conn, user, obj)
    writable = [f["api_name"] for f in all_fields if field_perms[f["id"]]["can_edit"]]
    readable = [f["api_name"] for f in visible]
    external_keys = [f["api_name"] for f in all_fields if f["unique_flag"] and field_perms[f["id"]]["can_edit"]]
    protected = [f["api_name"] for f in all_fields if f["api_name"] not in writable]
    return {
        "object_api": obj["api_name"], "label": obj["label"],
        "can_read": perm["can_read"], "can_create": perm["can_create"], "can_edit": perm["can_edit"],
        "writable_fields": writable, "readable_fields": readable, "readonly_fields": protected,
        "required_fields": [f["api_name"] for f in all_fields if f["required"] and f["api_name"] in writable],
        "lookup_fields": {f["api_name"]: f["reference_to"] for f in all_fields if f["type"] in meta.LOOKUP_TYPES},
        "external_keys": external_keys, "operations": ["create", "upsert"] if external_keys else ["create"],
    }


def _parse_rows(body):
    fmt = str(body.get("format") or "csv").lower()
    data = body.get("data")
    if fmt == "json":
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except ValueError:
                raise ApiError(400, "JSON data is not valid.")
        if isinstance(data, dict) and isinstance(data.get("records"), list):
            data = data["records"]
        if not isinstance(data, list) or any(not isinstance(row, dict) for row in data):
            raise ApiError(400, "JSON import data must be a list of objects.")
        return [dict(row) for row in data]
    if fmt != "csv":
        raise ApiError(400, "Format must be csv or json.")
    if not isinstance(data, str) or not data.strip():
        raise ApiError(400, "CSV data is required.")
    text = data.lstrip("\ufeff")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ApiError(400, "CSV data needs a header row.")
    rows = []
    for raw in reader:
        rows.append({str(k).strip(): ("" if v is None else v) for k, v in raw.items() if k is not None})
    return rows


def _map_headers(rows, all_fields, mapping):
    fields_by_api = {f["api_name"]: f for f in all_fields}
    lower_map = {f["api_name"].casefold(): f["api_name"] for f in all_fields}
    lower_map.update({f["label"].casefold(): f["api_name"] for f in all_fields})
    mapping = mapping or {}
    mapped_rows = []
    for row in rows:
        mapped, unknown = {}, []
        for header, value in row.items():
            target = mapping.get(header)
            if target is None:
                target = header if header in fields_by_api else lower_map.get(str(header).strip().casefold())
            if not target or target not in fields_by_api:
                unknown.append(header)
                continue
            field_meta = fields_by_api[target]
            if field_meta["type"] in meta.READONLY_TYPES or meta.field_readonly(field_meta):
                # Generated and protected fields are never imported; exports can round-trip.
                continue
            if isinstance(value, str):
                value = value.strip()
            if value == "" and target in fields_by_api:
                field = fields_by_api[target]
                if field["type"] == "checkbox":
                    value = False
                elif field["required"] or field["type"] not in ("text", "textarea", "email", "phone", "url", "picklist", "multipicklist"):
                    value = None
            if target and fields_by_api[target]["type"] == "multipicklist" and isinstance(value, str):
                value = [part.strip() for part in value.split(";") if part.strip()]
            mapped[target] = value
        mapped_rows.append((mapped, unknown))
    return mapped_rows


def import_records(conn, user, api_name, body):
    body = body or {}
    obj = meta.get_object_by_api(conn, api_name, user["org_id"])
    if not obj or obj["archived_at"]:
        raise ApiError(404, f"Object not found: {api_name}")
    caps = object_capabilities(conn, user, obj["api_name"])
    mode = str(body.get("mode") or "create").lower()
    if mode not in ("create", "upsert"):
        raise ApiError(400, "mode must be create or upsert.")
    dry_run = bool(body.get("dry_run", True))
    external_key = str(body.get("external_key") or "").strip() or None
    if mode == "create" and not caps["can_create"]:
        raise ApiError(403, f"You do not have permission to create {obj['plural_label']}.")
    if mode == "upsert":
        if not caps["can_edit"] or not caps["can_create"]:
            raise ApiError(403, "Upsert needs create and edit access to this object.")
        if not external_key:
            raise ApiError(400, "Upsert needs a declared external key field.")
        if external_key not in caps["writable_fields"]:
            raise ApiError(400, "The external key field is not writable for you.")
        field = meta.get_object_field(conn, obj["id"], external_key)
        if not field or not field["unique_flag"]:
            raise ApiError(400, "The external key field must be a unique field.")
    rows = _parse_rows(body)
    if not rows:
        raise ApiError(400, "No rows to import.")
    if len(rows) > MAX_IMPORT_ROWS:
        raise ApiError(400, f"Import a maximum of {MAX_IMPORT_ROWS} rows per request. Split the file and retry.")
    all_fields = meta.get_fields(conn, obj["id"])
    fields_by_api = {f["api_name"]: f for f in all_fields}
    mapped = _map_headers(rows, all_fields, body.get("mapping") if isinstance(body.get("mapping"), dict) else None)

    # Snapshot of existing values by external key for upsert lookup.
    existing_by_key = {}
    if mode == "upsert":
        for row in conn.execute("SELECT * FROM records WHERE object_id = ?", (obj["id"],)).fetchall():
            data = _loads(row["data"], {})
            value = data.get(external_key)
            if value not in (None, ""):
                existing_by_key[meta._unique_key(value)] = row

    results = []
    created = updated = errors = 0
    if dry_run:
        conn.execute("SAVEPOINT imp_dry")
    for index, (payload, unknown) in enumerate(mapped, start=1):
        if unknown:
            errors += 1
            results.append({"row": index, "status": "error", "error": f"Unknown column(s): {', '.join(map(str, unknown))}."})
            continue
        savepoint = f"imp_{index}"
        conn.execute(f"SAVEPOINT {savepoint}")
        try:
            target_row = None
            if mode == "upsert":
                key_value = payload.get(external_key)
                if key_value in (None, ""):
                    raise ApiError(400, f"External key {external_key} is required for upsert.")
                target_row = existing_by_key.get(meta._unique_key(key_value))
            if target_row is not None:
                record_service.update_with_business(conn, user, obj, target_row, payload)
                result = {"row": index, "status": "would_update" if dry_run else "updated",
                          "id": target_row["id"], "external_key": payload.get(external_key)}
                updated += 1
            else:
                rec = record_service.create_with_business(conn, user, obj, payload)
                if mode == "upsert" and rec:
                    data = _loads(rec["data"], {})
                    if data.get(external_key) not in (None, ""):
                        existing_by_key[meta._unique_key(data.get(external_key))] = rec
                result = {"row": index, "status": "would_create" if dry_run else "created",
                          "id": rec["id"], "external_key": payload.get(external_key)}
                created += 1
            conn.execute(f"RELEASE SAVEPOINT {savepoint}")
            results.append(result)
        except ApiError as exc:
            errors += 1
            conn.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
            conn.execute(f"RELEASE SAVEPOINT {savepoint}")
            detail = {"row": index, "status": "error", "error": exc.message}
            if exc.fields:
                detail["fields"] = exc.fields
            results.append(detail)
        except Exception as exc:
            errors += 1
            conn.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
            conn.execute(f"RELEASE SAVEPOINT {savepoint}")
            results.append({"row": index, "status": "error", "error": str(exc)[:300]})
    if dry_run:
        # Dry runs leave no rows behind, including auto-number counters and history.
        conn.execute("ROLLBACK TO SAVEPOINT imp_dry")
        conn.execute("RELEASE SAVEPOINT imp_dry")
        job_id = None
    else:
        job_id = meta.new_id("imp")
        conn.execute(
            """INSERT INTO import_jobs (id, org_id, object_id, actor_id, mode, status, dry_run, total, created_count,
                                        updated_count, error_count, results, created_at)
               VALUES (?, ?, ?, ?, ?, 'completed', 0, ?, ?, ?, ?, ?, ?)""",
            (job_id, user["org_id"], obj["id"], user["id"], mode, len(mapped), created, updated, errors,
             json.dumps(results[:200], ensure_ascii=False), now_iso()),
        )
        audit.log_event(conn, user["org_id"], user["id"], "data.import", obj["api_name"], job_id,
                        f"Imported {obj['plural_label']}: {created} created, {updated} updated, {errors} errors")
    return {
        "ok": True, "dry_run": dry_run, "object_api": obj["api_name"], "mode": mode,
        "external_key": external_key, "job_id": job_id, "total": len(mapped),
        "created": created, "updated": updated, "errors": errors,
        "capabilities": caps, "results": results[:200],
    }


def import_jobs_for(conn, org_id, limit=25):
    rows = conn.execute(
        """SELECT j.*, o.api_name AS object_api, u.name AS actor_name
           FROM import_jobs j LEFT JOIN objects o ON o.id = j.object_id LEFT JOIN users u ON u.id = j.actor_id
           WHERE j.org_id = ? ORDER BY j.created_at DESC LIMIT ?""",
        (org_id, int(limit)),
    ).fetchall()
    return [{"id": r["id"], "object_api": r["object_api"], "actor_name": r["actor_name"], "mode": r["mode"],
             "status": r["status"], "dry_run": bool(r["dry_run"]), "total": r["total"],
             "created": r["created_count"], "updated": r["updated_count"], "errors": r["error_count"],
             "created_at": r["created_at"]} for r in rows]


# ------------------------------------------------------------------- exports

def _csv_safe(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        value = "; ".join(str(item) for item in value)
    text = str(value)
    if text.startswith(CSV_INJECTION_PREFIXES):
        return "'" + text
    return text


def export_records(conn, user, api_name, body=None, query_string=None):
    body = body or {}
    obj = meta.get_object_by_api(conn, api_name, user["org_id"])
    if not obj or obj["archived_at"]:
        raise ApiError(404, f"Object not found: {api_name}")
    obj_perm, all_fields, visible, field_perms = meta.context_for_object(conn, user, obj)
    if not obj_perm["can_read"]:
        raise ApiError(403, f"You do not have access to {obj['plural_label']}.")
    visible_apis = [f["api_name"] for f in visible]
    requested = body.get("fields")
    if requested is None and isinstance(query_string, dict) and query_string.get("fields"):
        requested = [part.strip() for part in str(query_string.get("fields", [""])[0]).split(",") if part.strip()]
    if requested is not None:
        if not isinstance(requested, list) or any(not isinstance(name, str) for name in requested):
            raise ApiError(400, "fields must be a list of field API names.")
        denied = [name for name in requested if name not in visible_apis]
        if denied:
            raise ApiError(403, f"You cannot export these fields: {', '.join(denied)}.")
        export_fields = [f for f in visible if f["api_name"] in requested]
    else:
        export_fields = list(visible)
    rows = conn.execute(
        "SELECT * FROM records WHERE object_id = ? ORDER BY updated_at DESC, created_at DESC", (obj["id"],)
    ).fetchall()
    records = []
    for row in rows:
        payload = meta.record_payload(conn, user, obj, visible, row, obj_perm)
        if payload is not None:
            records.append(payload)
    filters = body.get("filters")
    if isinstance(filters, str) and filters.strip():
        try:
            filters = json.loads(filters)
        except ValueError:
            raise ApiError(400, "filters must be valid JSON.")
    if isinstance(filters, list) and filters:
        records = platform.apply_filters(records, filters)
    q = str(body.get("q") or (query_string or {}).get("q", [""])[0] or "").strip().casefold()
    if q:
        def matches(record):
            parts = [record.get("title"), record.get("owner", {}).get("name")]
            parts += [str(v) for v in record.get("values", {}).values() if v not in (None, "")]
            parts += [str(v) for v in record.get("display", {}).values() if v]
            return q in " ".join(parts).casefold()
        records = [r for r in records if matches(r)]
    fmt = str(body.get("format") or (query_string or {}).get("format", ["csv"])[0] or "csv").lower()
    if fmt == "json":
        return {"ok": True, "format": "json", "object_api": obj["api_name"], "count": len(records),
                "records": [{"id": r["id"], "title": r["title"], "owner": r["owner"],
                             "values": {f["api_name"]: r["values"].get(f["api_name"]) for f in export_fields},
                             "display": {f["api_name"]: r.get("display", {}).get(f["api_name"], "") for f in export_fields if f["type"] in meta.LOOKUP_TYPES},
                             "updated_at": r["updated_at"]} for r in records]}
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["Record ID", "Title"] + [f["label"] for f in export_fields] + ["Owner", "Created Date", "Last Modified Date"])
    for record in records:
        line = [record["id"], record["title"]]
        for field in export_fields:
            api = field["api_name"]
            value = record["values"].get(api)
            if field["type"] in meta.LOOKUP_TYPES:
                value = record.get("display", {}).get(api) or value
            line.append(_csv_safe(value))
        line += [record["owner"]["name"], record["created_at"], record["updated_at"]]
        writer.writerow(line)
    return {"ok": True, "format": "csv", "object_api": obj["api_name"], "count": len(records),
            "filename": f"{obj['api_name']}.csv", "csv": out.getvalue()}


# ---------------------------------------------------------- metadata packages

def _object_definition(obj):
    return {
        "api_name": obj["api_name"], "label": obj["label"], "plural_label": obj["plural_label"],
        "kind": obj["kind"], "description": obj["description"], "owd": obj["owd"],
        "grant_hierarchy": bool(obj["grant_hierarchy"]),
        "name_field_type": (obj["name_field_type"] if "name_field_type" in obj.keys() else None) or "text",
        "auto_number_format": (obj["auto_number_format"] if "auto_number_format" in obj.keys() else None) or "",
    }


def _field_definition(field):
    return {
        "api_name": field["api_name"], "label": field["label"], "type": field["type"],
        "required": bool(field["required"]), "unique": bool(field["unique_flag"]),
        "reference_to": field["reference_to"], "picklist_values": meta.parse_picklist(field["picklist_values"]),
        "default_value": field["default_value"], "precision": field["precision"], "scale": field["scale"],
        "formula": field["formula"], "auto_format": field["auto_format"],
        "controlling_field": field["controlling_field"], "delete_rule": field["delete_rule"],
        "reference_cardinality": field["reference_cardinality"], "description": field["description"] or "",
        "readonly": bool(field["readonly"]), "is_system": bool(field["is_system"]),
    }


def export_metadata(conn, user, body):
    body = body or {}
    if not meta.is_admin_context(user):
        raise ApiError(403, "Administrator access is required to export metadata packages.")
    org_id = user["org_id"]
    name = str(body.get("name") or "Gemnava Package").strip()[:80] or "Gemnava Package"
    version = str(body.get("version") or "1.0").strip()[:20] or "1.0"
    all_objects = conn.execute("SELECT * FROM objects WHERE org_id = ? AND archived_at IS NULL ORDER BY sort_order", (org_id,)).fetchall()
    wanted = body.get("objects")
    if wanted is not None:
        if not isinstance(wanted, list):
            raise ApiError(400, "objects must be a list of object API names.")
        all_objects = [obj for obj in all_objects if obj["api_name"] in wanted]
    object_ids = {obj["id"] for obj in all_objects}
    objects_pkg, fields_pkg, layouts_pkg, assignments_pkg, record_types_pkg = [], [], [], [], []
    validation_pkg, automation_pkg, sharing_pkg = [], [], []
    profiles_by_id = {p["id"]: p["name"] for p in conn.execute("SELECT id, name FROM profiles WHERE org_id = ?", (org_id,)).fetchall()}
    roles_by_id = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM roles WHERE org_id = ?", (org_id,)).fetchall()}
    users_by_id = {u["id"]: u["email"] for u in conn.execute(
        "SELECT u.id, u.email FROM users u JOIN tenant_memberships m ON m.user_id = u.id WHERE m.org_id = ?", (org_id,)
    ).fetchall()}
    layout_names = {}
    for obj in all_objects:
        objects_pkg.append(_object_definition(obj))
        fields_pkg.append({"object": obj["api_name"], "fields": [_field_definition(f) for f in meta.get_fields(conn, obj["id"])]})
        for rt in platform.list_record_types(conn, obj, include_inactive=True):
            record_types_pkg.append({"object": obj["api_name"], "api_name": rt["api_name"], "label": rt["label"],
                                     "description": rt["description"], "active": rt["active"], "is_default": rt["is_default"],
                                     "picklist_values": rt["picklist_values"], "business_process": rt["business_process"]})
        for layout in platform.list_layouts(conn, obj):
            sections = _loads(layout["sections"], [])
            actions = _loads(layout["actions"], [])
            layout_names[layout["id"]] = layout["name"]
            layouts_pkg.append({"object": obj["api_name"], "name": layout["name"], "description": layout["description"],
                                "is_default": bool(layout["is_default"]), "sections": sections, "actions": actions})
        for assignment in platform.list_layout_assignments(conn, obj):
            assignments_pkg.append({"object": obj["api_name"], "layout": assignment["layout_name"],
                                    "profile": assignment["profile_name"], "record_type": assignment["record_type_label"]})
        for rule in platform.list_validation_rules(conn, obj):
            validation_pkg.append({"object": obj["api_name"], "name": rule["name"], "formula": rule["formula"],
                                   "error_message": rule["error_message"], "active": rule["active"]})
        for rule in platform.list_automations(conn, obj):
            automation_pkg.append({"object": obj["api_name"], "name": rule["name"], "trigger": rule["trigger"],
                                   "condition": rule["condition"], "actions": rule["actions"], "status": rule["status"]})
        for row in conn.execute("SELECT * FROM sharing_rules WHERE object_id = ?", (obj["id"],)).fetchall():
            sharing_pkg.append({"object": obj["api_name"], "name": row["name"], "rule_type": row["rule_type"],
                                "criteria": row["criteria"], "access": row["access"], "active": bool(row["active"]),
                                "shared_to_role": roles_by_id.get(row["shared_to_role_id"]),
                                "shared_to_user": users_by_id.get(row["shared_to_user_id"])})
        for view in conn.execute("SELECT * FROM list_views WHERE object_id = ? AND shared = 1", (obj["id"],)).fetchall():
            sharing_pkg.append({"type": "list_view", "object": obj["api_name"], "name": view["name"],
                                "columns": _loads(view["columns"], []), "filters": _loads(view["filters"], []),
                                "sort_by": view["sort_by"], "sort_dir": view["sort_dir"]})
    apps_pkg = []
    app_rows = conn.execute("SELECT * FROM apps WHERE org_id = ? AND status != 'archived' ORDER BY sort_order", (org_id,)).fetchall()
    wanted_apps = body.get("apps")
    if wanted_apps is not None:
        if not isinstance(wanted_apps, list):
            raise ApiError(400, "apps must be a list of app API names.")
        app_rows = [a for a in app_rows if a["api_name"] in wanted_apps]
    for app_row in app_rows:
        app = platform.serialize_app(conn, app_row, include_config=True)
        app_perms = []
        for perm in app["permissions"]:
            if perm["subject_type"] == "profile" and perm["subject_id"] in profiles_by_id:
                app_perms.append({"subject_type": "profile", "subject_name": profiles_by_id[perm["subject_id"]]})
            elif perm["subject_type"] == "permission_set":
                ps = conn.execute("SELECT name FROM permission_sets WHERE id = ?", (perm["subject_id"],)).fetchone()
                if ps:
                    app_perms.append({"subject_type": "permission_set", "subject_name": ps["name"]})
        apps_pkg.append({"api_name": app["api_name"], "label": app["label"], "description": app["description"],
                         "icon": app["icon"], "color": app["color"], "landing": app["landing"],
                         "status": app["status"], "tabs": [t["object_api"] for t in app["tabs"]], "permissions": app_perms})
    package = {
        "format": PACKAGE_FORMAT, "name": name, "version": version, "exported_at": now_iso(),
        "objects": objects_pkg, "fields": fields_pkg, "record_types": record_types_pkg, "layouts": layouts_pkg,
        "layout_assignments": assignments_pkg, "validation_rules": validation_pkg, "automation_rules": automation_pkg,
        "apps": apps_pkg, "sharing": sharing_pkg,
    }
    package_id = meta.new_id("pkg")
    conn.execute(
        "INSERT INTO metadata_packages (id, org_id, name, version, action, summary, created_at, created_by) VALUES (?, ?, ?, ?, 'export', ?, ?, ?)",
        (package_id, org_id, name, version, f"{len(objects_pkg)} objects, {len(apps_pkg)} apps", now_iso(), user["id"]),
    )
    audit.log_event(conn, org_id, user["id"], "metadata.export", "package", package_id, f"Exported package {name} v{version}")
    return {"ok": True, "package_id": package_id, "package": package}


def _existing_field_matches(existing, wanted):
    for key in ("type", "reference_to", "required", "unique", "picklist_values", "formula", "delete_rule"):
        if key == "unique":
            if bool(existing["unique_flag"]) != bool(wanted.get("unique")):
                return False
        elif key == "required":
            if bool(existing["required"]) != bool(wanted.get("required")):
                return False
        elif key == "picklist_values":
            if sorted(meta.parse_picklist(existing["picklist_values"])) != sorted(wanted.get("picklist_values") or []):
                return False
        else:
            if (existing[key] or None) != (wanted.get(key) or None):
                return False
    return True


def apply_metadata(conn, user, body):
    """Dry run or apply a metadata package to the current tenant."""
    body = body or {}
    if not meta.is_admin_context(user):
        raise ApiError(403, "Administrator access is required to apply metadata packages.")
    package = body.get("package")
    if not isinstance(package, dict) or package.get("format") != PACKAGE_FORMAT:
        raise ApiError(400, f"Package format must be {PACKAGE_FORMAT}.")
    dry_run = bool(body.get("dry_run", True))
    org_id = user["org_id"]
    conflicts, dependencies = [], []
    pkg_objects = package.get("objects") or []
    pkg_fields = {item["object"]: item.get("fields") or [] for item in (package.get("fields") or []) if isinstance(item, dict)}
    pkg_object_names = [obj["api_name"] for obj in pkg_objects if isinstance(obj, dict) and obj.get("api_name")]
    for obj in pkg_objects:
        existing = meta.get_object_by_api(conn, obj["api_name"], org_id)
        if existing:
            for key in ("label", "plural_label", "owd", "name_field_type"):
                if str(existing[key] if key in existing.keys() else "") != str(obj.get(key) or ""):
                    conflicts.append({"type": "object", "name": obj["api_name"], "detail": f"{key} differs from the existing definition; existing value is kept."})
        for field in pkg_fields.get(obj["api_name"], []):
            ref = field.get("reference_to")
            if field.get("type") in meta.LOOKUP_TYPES and ref and ref != "User":
                if ref not in pkg_object_names and not meta.get_object_by_api(conn, ref, org_id):
                    dependencies.append({"object": obj["api_name"], "field": field["api_name"], "requires": ref, "status": "missing"})

    existing_fields_by_object = {}
    for api, fields in pkg_fields.items():
        obj = meta.get_object_by_api(conn, api, org_id)
        existing_fields_by_object[api] = {f["api_name"]: f for f in meta.get_fields(conn, obj["id"])} if obj else {}
        for field in fields:
            if field["api_name"] in existing_fields_by_object[api]:
                if not _existing_field_matches(existing_fields_by_object[api][field["api_name"]], field):
                    conflicts.append({"type": "field", "name": f"{api}.{field['api_name']}", "detail": "Existing field has a different type or behavior; existing definition is kept."})

    missing_dependencies = [d for d in dependencies if d["status"] == "missing"]
    if missing_dependencies and not dry_run:
        raise ApiError(400, "Package has missing lookup targets: " + ", ".join(sorted({d["requires"] for d in missing_dependencies})))

    summary = {"objects_created": 0, "objects_existing": 0, "fields_created": 0, "fields_existing": 0,
               "layouts": 0, "record_types": 0, "rules": 0, "apps": 0, "skipped_conflicts": len(conflicts)}
    savepoint = "pkg_apply"
    conn.execute(f"SAVEPOINT {savepoint}")
    try:
        created_object_names = set()
        for obj_def in pkg_objects:
            api = obj_def["api_name"]
            obj = meta.get_object_by_api(conn, api, org_id)
            if obj:
                summary["objects_existing"] += 1
            else:
                obj = meta.create_object_definition(
                    conn, org_id, label=obj_def["label"], plural_label=obj_def.get("plural_label") or obj_def["label"] + "s",
                    api_name=api, kind=obj_def.get("kind") or "custom", description=obj_def.get("description") or "",
                    owd=obj_def.get("owd") or "private", grant_hierarchy=bool(obj_def.get("grant_hierarchy", True)),
                    is_system=False, name_field_type=obj_def.get("name_field_type") or "text",
                    auto_number_format=obj_def.get("auto_number_format") or "",
                )
                summary["objects_created"] += 1
                created_object_names.add(api)
        for api, fields in pkg_fields.items():
            obj = meta.get_object_by_api(conn, api, org_id)
            if not obj:
                continue
            existing = {f["api_name"]: f for f in meta.get_fields(conn, obj["id"])}
            for field in fields:
                if field["api_name"] in existing:
                    summary["fields_existing"] += 1
                    continue
                meta.create_field_definition(
                    conn, obj["id"], label=field["label"], api_name=field["api_name"], ftype=field["type"],
                    required=bool(field.get("required")), unique_flag=bool(field.get("unique")),
                    reference_to=field.get("reference_to"), picklist_values=field.get("picklist_values"),
                    default_value=field.get("default_value"), precision=field.get("precision"), scale=field.get("scale"),
                    formula=field.get("formula"), auto_format=field.get("auto_format"),
                    controlling_field=field.get("controlling_field"), delete_rule=field.get("delete_rule") or "restrict",
                    reference_cardinality=field.get("reference_cardinality") or "many_to_one",
                    description=field.get("description") or "", readonly=bool(field.get("readonly")),
                    is_system=bool(field.get("is_system")), layout_object=obj,
                )
                summary["fields_created"] += 1
        for rt_def in package.get("record_types") or []:
            obj = meta.get_object_by_api(conn, rt_def["object"], org_id)
            if not obj:
                continue
            if conn.execute("SELECT 1 FROM record_types WHERE object_id = ? AND api_name = ?", (obj["id"], rt_def["api_name"])).fetchone():
                continue
            try:
                platform.create_record_type(conn, obj, rt_def)
                summary["record_types"] += 1
            except ApiError as exc:
                conflicts.append({"type": "record_type", "name": rt_def.get("name", rt_def.get("api_name")), "detail": exc.message})
        for layout_def in package.get("layouts") or []:
            obj = meta.get_object_by_api(conn, layout_def["object"], org_id)
            if not obj:
                continue
            existing = conn.execute("SELECT * FROM layouts WHERE object_id = ? AND lower(name) = lower(?)", (obj["id"], layout_def["name"])).fetchone()
            fields_by_api = {f["api_name"] for f in meta.get_fields(conn, obj["id"])}
            sections = []
            for section in layout_def.get("sections") or []:
                names = [name for name in section.get("fields", []) if name in fields_by_api]
                sections.append({"label": section.get("label", "Information"), "columns": section.get("columns", 2), "fields": names})
            source_default = conn.execute("SELECT * FROM layouts WHERE object_id = ? AND is_default = 1 ORDER BY created_at LIMIT 1", (obj["id"],)).fetchone()
            if not existing:
                conn.execute("UPDATE layouts SET is_default = 0 WHERE object_id = ?", (obj["id"],)) if layout_def.get("is_default") else None
                platform._insert_layout(conn, org_id, obj["id"], layout_def["name"], sections, platform._related_lists(conn, obj),
                                        layout_def.get("actions") or platform.OBJECT_ACTIONS, layout_def.get("description") or "", bool(layout_def.get("is_default")))
                summary["layouts"] += 1
            else:
                # Existing layouts keep admin edits. Only the generated default layout is refreshed for new fields.
                if existing["is_default"] or (layout_def.get("is_default") and created_object_names):
                    current = _loads(existing["sections"], [])
                    existing_names = {name for section in current for name in section.get("fields", [])}
                    added = False
                    for section in sections:
                        for name in section.get("fields", []):
                            if name not in existing_names:
                                if not current:
                                    current = [{"label": "Information", "columns": 2, "fields": []}]
                                current[-1]["fields"].append(name)
                                existing_names.add(name)
                                added = True
                    if added:
                        conn.execute("UPDATE layouts SET sections = ?, updated_at = ? WHERE id = ?",
                                     (json.dumps(current, ensure_ascii=False), now_iso(), existing["id"]))
            if layout_def.get("is_default"):
                platform.ensure_default_layout(conn, org_id, obj)
        role_by_name = {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM roles WHERE org_id = ?", (org_id,)).fetchall()}
        profile_by_name = {p["name"]: p["id"] for p in conn.execute("SELECT id, name FROM profiles WHERE org_id = ?", (org_id,)).fetchall()}
        rt_by_label = {}
        for api in pkg_object_names:
            obj = meta.get_object_by_api(conn, api, org_id)
            if obj:
                for rt in platform.list_record_types(conn, obj, include_inactive=True):
                    rt_by_label[(api, rt["label"])] = rt["id"]
        for assignment in package.get("layout_assignments") or []:
            obj = meta.get_object_by_api(conn, assignment["object"], org_id)
            layout = conn.execute("SELECT * FROM layouts WHERE object_id = ? AND lower(name) = lower(?)", (obj["id"], assignment["layout"])) if obj else None
            layout = layout.fetchone() if layout else None
            if not layout:
                continue
            profile_id = profile_by_name.get(assignment.get("profile")) if assignment.get("profile") else None
            if assignment.get("profile") and not profile_id:
                conflicts.append({"type": "layout_assignment", "name": layout["name"], "detail": f"Profile {assignment['profile']} does not exist in this tenant; assignment skipped."})
                continue
            rt_id = rt_by_label.get((assignment["object"], assignment.get("record_type"))) if assignment.get("record_type") else None
            platform.assign_layout(conn, obj, {"layout_id": layout["id"], "profile_id": profile_id, "record_type_id": rt_id})
        for rule_def in package.get("validation_rules") or []:
            obj = meta.get_object_by_api(conn, rule_def["object"], org_id)
            if not obj:
                continue
            if conn.execute("SELECT 1 FROM validation_rules WHERE object_id = ? AND lower(name) = lower(?)", (obj["id"], rule_def["name"])).fetchone():
                continue
            try:
                platform.save_validation_rule(conn, obj, rule_def)
                summary["rules"] += 1
            except ApiError as exc:
                conflicts.append({"type": "validation_rule", "name": rule_def["name"], "detail": exc.message})
        for rule_def in package.get("automation_rules") or []:
            obj = meta.get_object_by_api(conn, rule_def["object"], org_id)
            if not obj:
                continue
            if conn.execute("SELECT 1 FROM automation_rules WHERE object_id = ? AND lower(name) = lower(?)", (obj["id"], rule_def["name"])).fetchone():
                continue
            try:
                payload = dict(rule_def)
                payload.setdefault("status", "draft")
                platform.save_automation(conn, obj, payload)
                summary["rules"] += 1
            except ApiError as exc:
                conflicts.append({"type": "automation_rule", "name": rule_def["name"], "detail": exc.message})
        for sharing_def in package.get("sharing") or []:
            if sharing_def.get("type") == "list_view":
                obj = meta.get_object_by_api(conn, sharing_def["object"], org_id)
                if not obj:
                    continue
                existing = conn.execute("SELECT 1 FROM list_views WHERE object_id = ? AND shared = 1 AND lower(name) = lower(?)", (obj["id"], sharing_def["name"])).fetchone()
                if existing:
                    continue
                view_id = meta.new_id("lv")
                now = now_iso()
                conn.execute(
                    """INSERT INTO list_views (id, org_id, object_id, name, columns, filters, sort_by, sort_dir, shared, owner_id, created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)""",
                    (view_id, org_id, obj["id"], sharing_def["name"], json.dumps(sharing_def.get("columns") or []),
                     json.dumps(sharing_def.get("filters") or []), sharing_def.get("sort_by") or "", sharing_def.get("sort_dir") or "asc", user["id"], now, now),
                )
                summary["rules"] += 1
                continue
            obj = meta.get_object_by_api(conn, sharing_def["object"], org_id)
            if not obj:
                continue
            if conn.execute("SELECT 1 FROM sharing_rules WHERE object_id = ? AND lower(name) = lower(?)", (obj["id"], sharing_def["name"])).fetchone():
                continue
            role_id = role_by_name.get(sharing_def.get("shared_to_role"))
            user_row = None
            if sharing_def.get("shared_to_user"):
                user_row = conn.execute("SELECT id FROM users WHERE lower(email) = lower(?)", (sharing_def["shared_to_user"],)).fetchone()
            if sharing_def.get("rule_type") == "owner" and not role_id:
                conflicts.append({"type": "sharing_rule", "name": sharing_def["name"], "detail": "Owner-based rule role is missing."})
                continue
            conn.execute(
                """INSERT INTO sharing_rules (id, org_id, object_id, name, rule_type, criteria, shared_to_role_id, shared_to_user_id, access, active, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (meta.new_id("sr"), org_id, obj["id"], sharing_def["name"], sharing_def.get("rule_type") or "criteria",
                 sharing_def.get("criteria") or "", role_id, user_row["id"] if user_row else None,
                 sharing_def.get("access") or "read", 1 if sharing_def.get("active", True) else 0, now_iso()),
            )
            summary["rules"] += 1
        for app_def in package.get("apps") or []:
            if not app_def.get("api_name"):
                continue
            existing = conn.execute("SELECT * FROM apps WHERE org_id = ? AND api_name = ?", (org_id, app_def["api_name"])).fetchone()
            tabs = [api for api in (app_def.get("tabs") or []) if meta.get_object_by_api(conn, api, org_id)]
            if existing:
                if [t["object_api"] for t in platform.serialize_app(conn, existing)["tabs"]] != tabs:
                    conflicts.append({"type": "app", "name": app_def["api_name"], "detail": "Existing app tabs differ; existing app is kept."})
                continue
            permissions = []
            ps_by_name = {p["name"]: p["id"] for p in conn.execute("SELECT id, name FROM permission_sets WHERE org_id = ?", (org_id,)).fetchall()}
            for perm in app_def.get("permissions") or []:
                subject_type = perm.get("subject_type")
                subject_id = profile_by_name.get(perm.get("subject_name")) if subject_type == "profile" else ps_by_name.get(perm.get("subject_name"))
                if subject_id:
                    permissions.append({"subject_type": subject_type, "subject_id": subject_id})
            platform.create_app(conn, user, {
                "label": app_def["label"], "api_name": app_def["api_name"], "description": app_def.get("description") or "",
                "icon": app_def.get("icon") or "cube", "color": app_def.get("color") or "#2563eb",
                "landing": app_def.get("landing") if meta.get_object_by_api(conn, app_def.get("landing") or "", org_id) else "",
                "tabs": tabs, "permissions": permissions, "status": "published",
            })
            summary["apps"] += 1
        if dry_run:
            conn.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
            conn.execute(f"RELEASE SAVEPOINT {savepoint}")
        else:
            conn.execute(f"RELEASE SAVEPOINT {savepoint}")
            package_id = meta.new_id("pkg")
            conn.execute(
                "INSERT INTO metadata_packages (id, org_id, name, version, action, summary, created_at, created_by) VALUES (?, ?, ?, ?, 'apply', ?, ?, ?)",
                (package_id, org_id, package.get("name") or "Package", package.get("version") or "1.0",
                 json.dumps(summary), now_iso(), user["id"]),
            )
            audit.log_event(conn, org_id, user["id"], "metadata.apply", "package", package_id,
                            f"Applied package {package.get('name')} v{package.get('version')}: {json.dumps(summary)}")
        return {"ok": True, "dry_run": dry_run, "summary": summary, "conflicts": conflicts,
                "dependencies": dependencies, "ready": not missing_dependencies}
    except ApiError:
        conn.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
        conn.execute(f"RELEASE SAVEPOINT {savepoint}")
        raise
    except Exception:
        conn.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
        conn.execute(f"RELEASE SAVEPOINT {savepoint}")
        raise


def metadata_history(conn, org_id, limit=25):
    rows = conn.execute(
        """SELECT p.*, u.name AS created_by_name FROM metadata_packages p LEFT JOIN users u ON u.id = p.created_by
           WHERE p.org_id = ? ORDER BY p.created_at DESC LIMIT ?""",
        (org_id, int(limit)),
    ).fetchall()
    return [{"id": r["id"], "name": r["name"], "version": r["version"], "action": r["action"],
             "summary": r["summary"], "created_at": r["created_at"], "created_by_name": r["created_by_name"] or "System"}
            for r in rows]
