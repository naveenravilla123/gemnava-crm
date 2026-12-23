"""JSON API for Gemnava CRM.

Every handler returns (http_status, payload_dict, set_cookie_or_None).
Auth uses an HttpOnly session cookie. Setup endpoints require the System
Administrator profile.
"""

import json
import re
import secrets
from urllib.parse import unquote

from . import metadata as meta
from . import security
from .auth import hash_password, verify_password
from .database import db_connect, iso_from_now, now_iso
from .errors import ApiError

COOKIE_NAME = "gemnava_session"
SESSION_DAYS = 7
EMAIL_RE = meta.EMAIL_RE


def _parse_json_object(raw):
    try:
        parsed = json.loads(raw or "{}")
    except ValueError:
        parsed = {}
    return parsed if isinstance(parsed, dict) else {}


class CrmApi:
    def __init__(self, db_path):
        self.db_path = db_path

    # ------------------------------------------------------------------ entry
    def handle(self, method, path, query, body, session_token):
        conn = db_connect(self.db_path)
        try:
            if len(path) > 1 and path.endswith("/"):
                path = path[:-1]

            if method == "POST" and path == "/api/login":
                return self._login(conn, body)
            if method == "POST" and path == "/api/logout":
                return self._logout(conn, session_token)

            user = self._authenticate(conn, session_token)

            if method == "GET" and path == "/api/me":
                return 200, {"user": self._serialize_user(conn, user), "org": self._org(conn, user["org_id"])}, None

            if method == "GET" and path == "/api/home":
                return 200, self._home(conn, user), None

            if method == "GET" and path == "/api/objects":
                return 200, self._list_objects(conn, user), None

            match = re.fullmatch(r"/api/objects/([^/]+)/records", path)
            if match and method == "POST":
                api_name = unquote(match.group(1))
                return 201, self._create_record(conn, user, api_name, body), None

            match = re.fullmatch(r"/api/objects/([^/]+)", path)
            if match and method == "GET":
                api_name = unquote(match.group(1))
                return 200, self._list_records(conn, user, api_name), None

            match = re.fullmatch(r"/api/records/([^/]+)/share/([^/]+)", path)
            if match and method == "DELETE":
                record_id = unquote(match.group(1))
                target_id = unquote(match.group(2))
                return 200, self._remove_share(conn, user, record_id, target_id), None

            match = re.fullmatch(r"/api/records/([^/]+)/share", path)
            if match and method == "POST":
                record_id = unquote(match.group(1))
                return 200, self._add_share(conn, user, record_id, body), None

            match = re.fullmatch(r"/api/records/([^/]+)", path)
            if match:
                record_id = unquote(match.group(1))
                if method == "GET":
                    return 200, self._record_detail(conn, user, record_id), None
                if method == "PATCH":
                    return 200, self._update_record(conn, user, record_id, body), None
                if method == "DELETE":
                    return 200, self._delete_record(conn, user, record_id), None

            if path.startswith("/api/setup/"):
                self._require_admin(user)
                if method == "GET" and path == "/api/setup/overview":
                    return 200, self._setup_overview(conn, user), None
                if path == "/api/setup/objects":
                    if method == "GET":
                        return 200, self._setup_objects(conn, user), None
                    if method == "POST":
                        return 201, self._setup_create_object(conn, user, body), None
                match = re.fullmatch(r"/api/setup/objects/([^/]+)/fields", path)
                if match and method == "POST":
                    api_name = unquote(match.group(1))
                    return 201, self._setup_create_field(conn, user, api_name, body), None
                if method == "GET" and path == "/api/setup/meta":
                    return 200, self._setup_meta(conn, user), None
                if path == "/api/setup/users":
                    if method == "GET":
                        return 200, self._setup_users(conn, user), None
                    if method == "POST":
                        return 201, self._setup_create_user(conn, user, body), None
                match = re.fullmatch(r"/api/setup/users/([^/]+)/permission-sets", path)
                if match and method == "PUT":
                    target_id = unquote(match.group(1))
                    return 200, self._setup_update_user_permission_sets(conn, user, target_id, body), None
                if method == "GET" and path == "/api/setup/security":
                    return 200, self._setup_security(conn, user), None
                match = re.fullmatch(r"/api/setup/security/([^/]+)/([^/]+)/objects", path)
                if match and method == "PUT":
                    return 200, self._setup_save_object_permissions(
                        conn, match.group(1), match.group(2), body
                    ), None
                match = re.fullmatch(r"/api/setup/security/([^/]+)/([^/]+)/fields", path)
                if match and method == "PUT":
                    return 200, self._setup_save_field_permissions(
                        conn, match.group(1), match.group(2), body
                    ), None
                match = re.fullmatch(r"/api/setup/security/([^/]+)/([^/]+)", path)
                if match and method == "GET":
                    return 200, self._setup_security_detail(conn, match.group(1), match.group(2)), None

            raise ApiError(404, "Endpoint not found.")
        finally:
            conn.close()

    # ------------------------------------------------------------- auth helpers
    def _login(self, conn, body):
        body = self._require_dict(body)
        email = str(body.get("email") or "").strip().lower()
        password = str(body.get("password") or "")
        row = conn.execute(
            """
            SELECT u.*, p.name AS profile_name, p.is_admin AS profile_is_admin, r.name AS role_name
            FROM users u
            JOIN profiles p ON p.id = u.profile_id
            LEFT JOIN roles r ON r.id = u.role_id
            WHERE lower(u.email) = ? AND u.active = 1
            """,
            (email,),
        ).fetchone()
        if not row or not verify_password(password, row["password_hash"]):
            raise ApiError(401, "Incorrect email or password.")

        token = secrets.token_urlsafe(32)
        conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (now_iso(),))
        conn.execute(
            "INSERT INTO sessions (token, user_id, expires_at, created_at) VALUES (?, ?, ?, ?)",
            (token, row["id"], iso_from_now(days=SESSION_DAYS), now_iso()),
        )
        conn.commit()
        cookie = f"{COOKIE_NAME}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={SESSION_DAYS * 86400}"
        return 200, {"user": self._serialize_user(conn, row), "org": self._org(conn, row["org_id"])}, cookie

    def _logout(self, conn, session_token):
        if session_token:
            conn.execute("DELETE FROM sessions WHERE token = ?", (session_token,))
            conn.commit()
        clear_cookie = f"{COOKIE_NAME}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"
        return 200, {"ok": True}, clear_cookie

    def _authenticate(self, conn, session_token):
        if not session_token:
            raise ApiError(401, "Sign in to continue.")
        row = conn.execute(
            "SELECT user_id FROM sessions WHERE token = ? AND expires_at > ?",
            (session_token, now_iso()),
        ).fetchone()
        if not row:
            raise ApiError(401, "Your session has expired. Sign in again.")
        user = security.load_user(conn, row["user_id"])
        if not user or not user["active"]:
            raise ApiError(401, "This user is inactive.")
        return user

    def _require_admin(self, user):
        if not security.is_admin(user):
            raise ApiError(403, "System Administrator access is required.")

    @staticmethod
    def _require_dict(body):
        if not isinstance(body, dict):
            raise ApiError(400, "Request body must be a JSON object.")
        return body

    def _org(self, conn, org_id):
        row = conn.execute("SELECT id, name FROM orgs WHERE id = ?", (org_id,)).fetchone()
        return {"id": row["id"], "name": row["name"]} if row else {"id": org_id, "name": "Organization"}

    def _serialize_user(self, conn, user):
        permission_sets = conn.execute(
            """
            SELECT ps.id, ps.name
            FROM permission_sets ps
            JOIN permission_set_assignments a ON a.permission_set_id = ps.id
            WHERE a.user_id = ?
            ORDER BY ps.name
            """,
            (user["id"],),
        ).fetchall()
        return {
            "id": user["id"],
            "name": user["name"],
            "email": user["email"],
            "active": bool(user["active"]),
            "role": {"id": user["role_id"], "name": user["role_name"] or ""},
            "profile": {
                "id": user["profile_id"],
                "name": user["profile_name"],
                "is_admin": bool(user["profile_is_admin"]),
            },
            "role_id": user["role_id"],
            "profile_id": user["profile_id"],
            "permission_sets": [{"id": row["id"], "name": row["name"]} for row in permission_sets],
        }

    # ------------------------------------------------------------- object access
    def _object_for_user(self, conn, user, api_name):
        obj = meta.get_object_by_api(conn, api_name)
        if not obj or obj["org_id"] != user["org_id"]:
            raise ApiError(404, f"Object not found: {api_name}")
        return obj

    def _record_for_user(self, conn, user, record_id):
        record = conn.execute("SELECT * FROM records WHERE id = ?", (record_id,)).fetchone()
        if not record:
            raise ApiError(404, "Record not found.")
        obj = meta.get_object_by_id(conn, record["object_id"])
        if not obj or obj["org_id"] != user["org_id"]:
            raise ApiError(404, "Record not found.")
        return record, obj

    # -------------------------------------------------------------- read routes
    def _home(self, conn, user):
        objects_rows = conn.execute(
            "SELECT * FROM objects WHERE org_id = ? ORDER BY sort_order, label", (user["org_id"],)
        ).fetchall()
        cards, objects, recent = [], [], []
        for obj in objects_rows:
            obj_perm, all_fields, visible_fields, field_perms = meta.context_for_object(conn, user, obj)
            if not obj_perm["can_read"]:
                continue
            rows = conn.execute(
                "SELECT * FROM records WHERE object_id = ? ORDER BY updated_at DESC", (obj["id"],)
            ).fetchall()
            accessible = []
            for row in rows:
                access = security.record_access(conn, user, obj, row, obj_perm)
                if not access["can_read"]:
                    continue
                accessible.append(row)
                data = _parse_json_object(row["data"])
                visible_values = {f["api_name"]: data.get(f["api_name"]) for f in visible_fields}
                recent.append({
                    "id": row["id"],
                    "object_api": obj["api_name"],
                    "object_label": obj["label"],
                    "title": meta.record_title(obj["api_name"], visible_values) or "Untitled",
                    "updated_at": row["updated_at"],
                    "owner_id": row["owner_id"],
                })

            count = len(accessible)
            objects.append({
                "api_name": obj["api_name"],
                "label": obj["label"],
                "plural_label": obj["plural_label"],
                "kind": obj["kind"],
                "count": count,
            })
            api_name = obj["api_name"]
            if api_name == "Account":
                cards.append({"key": "accounts", "label": "Accounts", "value": count,
                              "format": "number", "hint": "Records you can access", "icon": "account"})
            elif api_name == "Contact":
                cards.append({"key": "contacts", "label": "Contacts", "value": count,
                              "format": "number", "hint": "Records you can access", "icon": "contact"})
            elif api_name == "Opportunity":
                visible_apis = {f["api_name"] for f in visible_fields}
                open_data = []
                for row in accessible:
                    data = _parse_json_object(row["data"])
                    if data.get("StageName") not in ("Closed Won", "Closed Lost"):
                        open_data.append(data)
                if "Amount" in visible_apis:
                    total = round(sum(
                        d.get("Amount") for d in open_data
                        if isinstance(d.get("Amount"), (int, float)) and not isinstance(d.get("Amount"), bool)
                    ), 2)
                    cards.append({"key": "pipeline", "label": "Open pipeline", "value": total,
                                  "format": "currency", "hint": f"{len(open_data)} open opportunities",
                                  "icon": "trend"})
                else:
                    cards.append({"key": "open_opportunities", "label": "Open opportunities",
                                  "value": len(open_data), "format": "number",
                                  "hint": "Deals still in progress", "icon": "trend"})
            elif api_name == "Case":
                open_cases = 0
                for row in accessible:
                    data = _parse_json_object(row["data"])
                    if data.get("Status") != "Closed":
                        open_cases += 1
                cards.append({"key": "open_cases", "label": "Open cases", "value": open_cases,
                              "format": "number", "hint": f"{count} total cases", "icon": "case"})
            else:
                cards.append({"key": api_name, "label": obj["plural_label"], "value": count,
                              "format": "number",
                              "hint": "Custom object" if obj["kind"] == "custom" else "Records you can access",
                              "icon": "cube"})

        if recent:
            names = {row["id"]: row["name"] for row in conn.execute("SELECT id, name FROM users WHERE org_id = ?", (user["org_id"],)).fetchall()}
            recent.sort(key=lambda item: item["updated_at"], reverse=True)
            recent = recent[:6]
            for item in recent:
                item["owner"] = names.get(item.pop("owner_id"), "Unknown")
        return {"cards": cards, "objects": objects, "recent": recent}

    def _list_objects(self, conn, user):
        rows = conn.execute(
            "SELECT * FROM objects WHERE org_id = ? ORDER BY sort_order, label", (user["org_id"],)
        ).fetchall()
        objects = []
        for obj in rows:
            obj_perm, all_fields, visible_fields, field_perms = meta.context_for_object(conn, user, obj)
            if not obj_perm["can_read"]:
                continue
            records = conn.execute("SELECT * FROM records WHERE object_id = ?", (obj["id"],)).fetchall()
            count = sum(
                1 for record in records
                if security.record_access(conn, user, obj, record, obj_perm)["can_read"]
            )
            fields_payload = meta.serialize_visible_fields(visible_fields, field_perms)
            objects.append(meta.serialize_object(obj, fields_payload, obj_perm, count))
        return {"objects": objects}

    def _list_records(self, conn, user, api_name):
        obj = self._object_for_user(conn, user, api_name)
        obj_perm, all_fields, visible_fields, field_perms = meta.context_for_object(conn, user, obj)
        if not obj_perm["can_read"]:
            raise ApiError(403, f"You do not have access to {obj['plural_label']}.")
        rows = conn.execute(
            "SELECT * FROM records WHERE object_id = ? ORDER BY updated_at DESC, created_at DESC", (obj["id"],)
        ).fetchall()
        lookup_cache = {}
        records = []
        for row in rows:
            payload = meta.record_payload(
                conn, user, obj, visible_fields, row, obj_perm, lookup_cache=lookup_cache
            )
            if payload is not None:
                records.append(payload)
        fields_payload = meta.serialize_visible_fields(visible_fields, field_perms)
        return {
            "object": meta.serialize_object(obj, fields_payload, obj_perm),
            "records": records,
            "lookup_options": meta.lookup_options(conn, user, all_fields, field_perms),
        }

    def _record_detail(self, conn, user, record_id):
        record, obj = self._record_for_user(conn, user, record_id)
        obj_perm, all_fields, visible_fields, field_perms = meta.context_for_object(conn, user, obj)
        access = security.record_access(conn, user, obj, record, obj_perm)
        if not access["can_read"]:
            raise ApiError(403, "You do not have access to this record.")
        payload = meta.record_payload(
            conn, user, obj, visible_fields, record, obj_perm, access=access
        )
        fields_payload = meta.serialize_visible_fields(visible_fields, field_perms)
        shares, candidates = [], []
        if access["can_share"]:
            shares = [
                {"user_id": row["user_id"], "name": row["name"], "email": row["email"], "access": row["access"]}
                for row in conn.execute(
                    """
                    SELECT rs.user_id, rs.access, u.name, u.email
                    FROM record_shares rs JOIN users u ON u.id = rs.user_id
                    WHERE rs.record_id = ? ORDER BY u.name
                    """,
                    (record["id"],),
                ).fetchall()
            ]
            candidates = [
                {"id": row["id"], "name": row["name"], "email": row["email"], "profile_name": row["profile_name"]}
                for row in conn.execute(
                    """
                    SELECT u.id, u.name, u.email, p.name AS profile_name
                    FROM users u JOIN profiles p ON p.id = u.profile_id
                    WHERE u.org_id = ? AND u.active = 1 AND u.id != ? AND u.id != ?
                    ORDER BY u.name
                    """,
                    (user["org_id"], record["owner_id"], user["id"]),
                ).fetchall()
            ]
        return {
            "object": meta.serialize_object(obj, fields_payload, obj_perm),
            "record": payload,
            "shares": shares,
            "share_candidates": candidates,
            "lookup_options": meta.lookup_options(conn, user, all_fields, field_perms),
        }

    # ------------------------------------------------------------- write routes
    def _create_record(self, conn, user, api_name, body):
        obj = self._object_for_user(conn, user, api_name)
        body = self._require_dict(body)
        obj_perm, all_fields, visible_fields, field_perms = meta.context_for_object(conn, user, obj)
        if not obj_perm["can_create"]:
            raise ApiError(403, f"You do not have permission to create {obj['plural_label']}.")
        data = meta.clean_record_data(conn, user, obj, all_fields, field_perms, body)
        record_id = meta.new_id("rec")
        now = now_iso()
        conn.execute(
            """
            INSERT INTO records
                (id, object_id, owner_id, data, created_by_id, updated_by_id, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (record_id, obj["id"], user["id"], json.dumps(data, ensure_ascii=False), user["id"], user["id"], now, now),
        )
        conn.commit()
        return {"id": record_id, "object_api": obj["api_name"]}

    def _update_record(self, conn, user, record_id, body):
        record, obj = self._record_for_user(conn, user, record_id)
        body = self._require_dict(body)
        obj_perm, all_fields, visible_fields, field_perms = meta.context_for_object(conn, user, obj)
        access = security.record_access(conn, user, obj, record, obj_perm)
        if not access["can_edit"]:
            raise ApiError(403, "You do not have edit access to this record.")
        existing = _parse_json_object(record["data"])
        data = meta.clean_record_data(
            conn, user, obj, all_fields, field_perms, body, existing=existing, existing_id=record["id"]
        )
        conn.execute(
            "UPDATE records SET data = ?, updated_by_id = ?, updated_at = ? WHERE id = ?",
            (json.dumps(data, ensure_ascii=False), user["id"], now_iso(), record["id"]),
        )
        conn.commit()
        return {"ok": True, "id": record["id"]}

    def _delete_record(self, conn, user, record_id):
        record, obj = self._record_for_user(conn, user, record_id)
        obj_perm = security.effective_object_permission(conn, user, obj)
        access = security.record_access(conn, user, obj, record, obj_perm)
        if not access["can_delete"]:
            raise ApiError(403, "You do not have permission to delete this record.")
        conn.execute("DELETE FROM records WHERE id = ?", (record["id"],))
        conn.commit()
        return {"ok": True}

    def _add_share(self, conn, user, record_id, body):
        record, obj = self._record_for_user(conn, user, record_id)
        body = self._require_dict(body)
        obj_perm = security.effective_object_permission(conn, user, obj)
        access = security.record_access(conn, user, obj, record, obj_perm)
        if not access["can_share"]:
            raise ApiError(403, "Only the record owner or a user with Modify All Records can share this record.")
        target_id = str(body.get("user_id") or "")
        access_level = str(body.get("access") or "")
        if access_level not in ("read", "edit"):
            raise ApiError(400, "Access level must be read or edit.")
        target = security.load_user(conn, target_id)
        if not target or target["org_id"] != user["org_id"] or not target["active"]:
            raise ApiError(400, "Choose an active user in this organization.")
        if target["id"] == record["owner_id"]:
            raise ApiError(400, "This user already owns the record.")
        target_perm = security.effective_object_permission(conn, target, obj)
        if not target_perm["can_read"]:
            raise ApiError(400, f"{target['name']} does not have Read access to {obj['label']}. Grant object access first.")
        conn.execute(
            """
            INSERT INTO record_shares (record_id, user_id, access, created_at) VALUES (?, ?, ?, ?)
            ON CONFLICT(record_id, user_id) DO UPDATE SET access = excluded.access
            """,
            (record["id"], target["id"], access_level, now_iso()),
        )
        conn.commit()
        return {"ok": True}

    def _remove_share(self, conn, user, record_id, target_id):
        record, obj = self._record_for_user(conn, user, record_id)
        obj_perm = security.effective_object_permission(conn, user, obj)
        access = security.record_access(conn, user, obj, record, obj_perm)
        if not access["can_share"]:
            raise ApiError(403, "Only the record owner or a user with Modify All Records can change sharing.")
        conn.execute("DELETE FROM record_shares WHERE record_id = ? AND user_id = ?", (record["id"], target_id))
        conn.commit()
        return {"ok": True}

    # ------------------------------------------------------------------- setup
    def _setup_overview(self, conn, user):
        counts = {
            "objects": conn.execute("SELECT COUNT(*) AS n FROM objects WHERE org_id = ?", (user["org_id"],)).fetchone()["n"],
            "custom_objects": conn.execute("SELECT COUNT(*) AS n FROM objects WHERE org_id = ? AND kind = 'custom'", (user["org_id"],)).fetchone()["n"],
            "fields": conn.execute(
                "SELECT COUNT(*) AS n FROM fields f JOIN objects o ON o.id = f.object_id WHERE o.org_id = ?",
                (user["org_id"],),
            ).fetchone()["n"],
            "records": conn.execute(
                "SELECT COUNT(*) AS n FROM records r JOIN objects o ON o.id = r.object_id WHERE o.org_id = ?",
                (user["org_id"],),
            ).fetchone()["n"],
            "users": conn.execute("SELECT COUNT(*) AS n FROM users WHERE org_id = ?", (user["org_id"],)).fetchone()["n"],
            "profiles": conn.execute("SELECT COUNT(*) AS n FROM profiles WHERE org_id = ?", (user["org_id"],)).fetchone()["n"],
            "permission_sets": conn.execute("SELECT COUNT(*) AS n FROM permission_sets WHERE org_id = ?", (user["org_id"],)).fetchone()["n"],
        }
        return {"counts": counts, "org": self._org(conn, user["org_id"])}

    def _setup_objects(self, conn, user):
        rows = conn.execute(
            "SELECT * FROM objects WHERE org_id = ? ORDER BY sort_order, label", (user["org_id"],)
        ).fetchall()
        objects = []
        for obj in rows:
            fields = meta.get_fields(conn, obj["id"])
            record_count = conn.execute(
                "SELECT COUNT(*) AS n FROM records WHERE object_id = ?", (obj["id"],)
            ).fetchone()["n"]
            objects.append(meta.serialize_object(
                obj, [meta.serialize_field(field) for field in fields], None, record_count
            ))
        targets = [{"api_name": obj["api_name"], "label": obj["label"], "kind": obj["kind"]} for obj in rows]
        return {"objects": objects, "lookup_targets": targets}

    @staticmethod
    def _clean_text(body, key, label, max_len=80, required=True):
        value = body.get(key)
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

    @staticmethod
    def _derive_api_name(label):
        slug = re.sub(r"[^A-Za-z0-9]+", "_", label).strip("_")
        if not slug:
            slug = "Custom"
        if slug[0].isdigit():
            slug = "X" + slug
        return slug

    def _setup_create_object(self, conn, user, body):
        body = self._require_dict(body)
        label = self._clean_text(body, "label", "Label", 80)
        plural = self._clean_text(body, "plural_label", "Plural label", 80, required=False) or f"{label}s"
        raw_api = str(body.get("api_name") or "").strip() or self._derive_api_name(label)
        api_name = meta.normalize_custom_api_name(raw_api, "Object API name")
        if meta.get_object_by_api(conn, api_name):
            raise ApiError(400, f"An object with API name {api_name} already exists.")
        description = self._clean_text(body, "description", "Description", 1000, required=False)
        owd = str(body.get("owd") or "private")
        if owd not in meta.OWD_VALUES:
            raise ApiError(400, "Record access must be private, read, or edit.")
        hierarchy = body.get("grant_hierarchy", True)
        if not isinstance(hierarchy, bool):
            raise ApiError(400, "Grant access using hierarchies must be true or false.")
        obj = meta.create_object_definition(
            conn, user["org_id"], label=label, plural_label=plural, api_name=api_name,
            kind="custom", description=description, owd=owd, grant_hierarchy=hierarchy,
            is_system=False,
        )
        conn.commit()
        fields = [meta.serialize_field(field) for field in meta.get_fields(conn, obj["id"])]
        return {
            "ok": True,
            "object": meta.serialize_object(obj, fields, security.full_object_grant(), 0),
        }

    def _setup_create_field(self, conn, user, object_api, body):
        obj = self._object_for_user(conn, user, object_api)
        body = self._require_dict(body)
        label = self._clean_text(body, "label", "Label", 80)
        ftype = str(body.get("type") or "").strip()
        if ftype not in meta.FIELD_TYPES:
            raise ApiError(400, "Choose a supported field type.")
        raw_api = str(body.get("api_name") or "").strip() or self._derive_api_name(label)
        api_name = meta.normalize_custom_api_name(raw_api, "Field API name")
        exists = conn.execute(
            "SELECT 1 FROM fields WHERE object_id = ? AND api_name = ?", (obj["id"], api_name)
        ).fetchone()
        if exists:
            raise ApiError(400, f"A field with API name {api_name} already exists on {obj['label']}.")
        required = body.get("required", False)
        unique_flag = body.get("unique", False)
        if not isinstance(required, bool) or not isinstance(unique_flag, bool):
            raise ApiError(400, "Required and unique must be true or false.")
        if unique_flag and ftype in meta.UNIQUE_BLOCKED_TYPES:
            raise ApiError(400, f"{meta.FIELD_TYPES[ftype]} fields cannot be marked unique.")

        picklist_values = None
        reference_to = None
        if ftype == "picklist":
            raw_values = body.get("picklist_values")
            if isinstance(raw_values, str):
                raw_values = raw_values.split(",")
            if not isinstance(raw_values, list):
                raise ApiError(400, "Add at least one picklist value.")
            clean_values, seen = [], set()
            for value in raw_values:
                if not isinstance(value, str):
                    raise ApiError(400, "Picklist values must be text.")
                cleaned = value.strip()
                if not cleaned or cleaned.casefold() in seen:
                    continue
                if len(cleaned) > 80:
                    raise ApiError(400, "Picklist values must be 80 characters or fewer.")
                seen.add(cleaned.casefold())
                clean_values.append(cleaned)
            if not clean_values:
                raise ApiError(400, "Add at least one picklist value.")
            if len(clean_values) > 100:
                raise ApiError(400, "A picklist can have at most 100 values.")
            picklist_values = clean_values
        elif ftype == "lookup":
            reference_to = str(body.get("reference_to") or "").strip()
            target = meta.get_object_by_api(conn, reference_to)
            if not target or target["org_id"] != user["org_id"]:
                raise ApiError(400, "Choose a valid lookup target object.")
            if target["id"] == obj["id"]:
                raise ApiError(400, "A lookup cannot reference its own object in this starter.")

        field = meta.create_field_definition(
            conn, obj["id"], label=label, api_name=api_name, ftype=ftype,
            required=required, unique_flag=unique_flag, reference_to=reference_to,
            picklist_values=picklist_values,
        )
        conn.commit()
        return {"ok": True, "field": meta.serialize_field(field)}

    def _setup_meta(self, conn, user):
        roles = [
            {"id": row["id"], "name": row["name"], "parent_id": row["parent_id"]}
            for row in conn.execute("SELECT id, name, parent_id FROM roles WHERE org_id = ? ORDER BY rowid", (user["org_id"],)).fetchall()
        ]
        profiles = [
            {"id": row["id"], "name": row["name"], "description": row["description"], "is_admin": bool(row["is_admin"])}
            for row in conn.execute("SELECT * FROM profiles WHERE org_id = ? ORDER BY is_admin, name", (user["org_id"],)).fetchall()
        ]
        permission_sets = [
            {"id": row["id"], "name": row["name"], "description": row["description"]}
            for row in conn.execute("SELECT * FROM permission_sets WHERE org_id = ? ORDER BY name", (user["org_id"],)).fetchall()
        ]
        return {"roles": roles, "profiles": profiles, "permission_sets": permission_sets}

    def _setup_users(self, conn, user):
        rows = conn.execute(
            """
            SELECT u.id, u.org_id, u.name, u.email, u.password_hash, u.role_id, u.profile_id,
                   u.active, u.created_at, p.name AS profile_name, p.is_admin AS profile_is_admin,
                   r.name AS role_name
            FROM users u
            JOIN profiles p ON p.id = u.profile_id
            LEFT JOIN roles r ON r.id = u.role_id
            WHERE u.org_id = ? ORDER BY u.created_at, u.name
            """,
            (user["org_id"],),
        ).fetchall()
        return {"users": [self._serialize_user(conn, row) for row in rows]}

    def _setup_create_user(self, conn, user, body):
        body = self._require_dict(body)
        name = self._clean_text(body, "name", "Name", 100)
        email = str(body.get("email") or "").strip().lower()
        if not EMAIL_RE.match(email):
            raise ApiError(400, "Enter a valid email address.")
        if conn.execute("SELECT 1 FROM users WHERE lower(email) = ?", (email,)).fetchone():
            raise ApiError(400, "A user with this email already exists.")
        password = str(body.get("password") or "")
        if len(password) < 6:
            raise ApiError(400, "Password must be at least 6 characters.")
        role = conn.execute("SELECT 1 FROM roles WHERE id = ? AND org_id = ?", (str(body.get("role_id") or ""), user["org_id"])).fetchone()
        if not role:
            raise ApiError(400, "Choose a valid role.")
        profile = conn.execute("SELECT 1 FROM profiles WHERE id = ? AND org_id = ?", (str(body.get("profile_id") or ""), user["org_id"])).fetchone()
        if not profile:
            raise ApiError(400, "Choose a valid profile.")
        ps_ids = body.get("permission_set_ids") or []
        if not isinstance(ps_ids, list):
            raise ApiError(400, "permission_set_ids must be a list.")
        ps_ids = [str(item) for item in ps_ids]
        for ps_id in ps_ids:
            if not conn.execute("SELECT 1 FROM permission_sets WHERE id = ? AND org_id = ?", (ps_id, user["org_id"])).fetchone():
                raise ApiError(400, "One of the selected permission sets does not exist.")

        user_id = meta.new_id("usr")
        conn.execute(
            """
            INSERT INTO users (id, org_id, name, email, password_hash, role_id, profile_id, active, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (user_id, user["org_id"], name, email, hash_password(password),
             str(body.get("role_id")), str(body.get("profile_id")), now_iso()),
        )
        for ps_id in sorted(set(ps_ids)):
            conn.execute(
                "INSERT INTO permission_set_assignments (user_id, permission_set_id) VALUES (?, ?)",
                (user_id, ps_id),
            )
        conn.commit()
        return {"ok": True, "user": self._serialize_user(conn, security.load_user(conn, user_id))}

    def _setup_update_user_permission_sets(self, conn, user, target_id, body):
        body = self._require_dict(body)
        target = security.load_user(conn, target_id)
        if not target or target["org_id"] != user["org_id"]:
            raise ApiError(404, "User not found.")
        ps_ids = body.get("permission_set_ids") or []
        if not isinstance(ps_ids, list):
            raise ApiError(400, "permission_set_ids must be a list.")
        ps_ids = sorted({str(item) for item in ps_ids})
        for ps_id in ps_ids:
            if not conn.execute("SELECT 1 FROM permission_sets WHERE id = ? AND org_id = ?", (ps_id, user["org_id"])).fetchone():
                raise ApiError(400, "One of the selected permission sets does not exist.")
        conn.execute("DELETE FROM permission_set_assignments WHERE user_id = ?", (target["id"],))
        for ps_id in ps_ids:
            conn.execute(
                "INSERT INTO permission_set_assignments (user_id, permission_set_id) VALUES (?, ?)",
                (target["id"], ps_id),
            )
        conn.commit()
        return {"ok": True, "user": self._serialize_user(conn, security.load_user(conn, target["id"]))}

    # ---------------------------------------------------------------- security setup
    def _subject_or_404(self, conn, subject_type, subject_id):
        if subject_type not in security.SUBJECT_TYPES:
            raise ApiError(404, "Permission subject not found.")
        if subject_type == security.SUBJECT_PROFILE:
            row = conn.execute(
                "SELECT id, name, description, is_admin FROM profiles WHERE id = ?", (subject_id,)
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT id, name, description, 0 AS is_admin FROM permission_sets WHERE id = ?", (subject_id,)
            ).fetchone()
        if not row:
            raise ApiError(404, "Permission subject not found.")
        is_admin = bool(row["is_admin"])
        return {
            "id": row["id"],
            "name": row["name"],
            "description": row["description"],
            "kind": subject_type,
            "is_admin": is_admin,
            "read_only": is_admin,
        }

    def _setup_security(self, conn, user):
        subjects = self._setup_meta(conn, user)
        objects = [
            {
                "id": row["id"], "api_name": row["api_name"], "label": row["label"],
                "kind": row["kind"], "sort_order": row["sort_order"],
                "field_count": conn.execute(
                    "SELECT COUNT(*) AS n FROM fields WHERE object_id = ?", (row["id"],)
                ).fetchone()["n"],
            }
            for row in conn.execute(
                "SELECT * FROM objects WHERE org_id = ? ORDER BY sort_order, label", (user["org_id"],)
            ).fetchall()
        ]
        return {
            "profiles": subjects["profiles"],
            "permission_sets": subjects["permission_sets"],
            "objects": objects,
        }

    def _security_detail_for(self, conn, subject_type, subject_id, user_org_id):
        subject = self._subject_or_404(conn, subject_type, subject_id)
        read_only = subject["read_only"]
        objects_rows = conn.execute(
            "SELECT * FROM objects WHERE org_id = ? ORDER BY sort_order, label", (user_org_id,)
        ).fetchall()

        saved_objects = {}
        if not read_only:
            for row in conn.execute(
                "SELECT * FROM object_permissions WHERE subject_type = ? AND subject_id = ?",
                (subject_type, subject_id),
            ).fetchall():
                saved_objects[row["object_id"]] = row

        objects = []
        for obj in objects_rows:
            if read_only:
                grant = security.full_object_grant()
            else:
                row = saved_objects.get(obj["id"])
                grant = security.normalize_object_grant(dict(row) if row else {})
            objects.append({
                "id": obj["id"], "api_name": obj["api_name"], "label": obj["label"], "kind": obj["kind"],
                **grant,
            })

        field_rows = conn.execute(
            """
            SELECT f.*, o.api_name AS object_api, o.label AS object_label
            FROM fields f JOIN objects o ON o.id = f.object_id
            WHERE o.org_id = ? ORDER BY o.sort_order, f.sort_order, f.label
            """,
            (user_org_id,),
        ).fetchall()
        saved_fields = {}
        if not read_only:
            for row in conn.execute(
                """
                SELECT fp.field_id, fp.can_read, fp.can_edit
                FROM field_permissions fp JOIN fields f ON f.id = fp.field_id
                JOIN objects o ON o.id = f.object_id
                WHERE fp.subject_type = ? AND fp.subject_id = ? AND o.org_id = ?
                """,
                (subject_type, subject_id, user_org_id),
            ).fetchall():
                saved_fields[row["field_id"]] = row

        fields = []
        for field in field_rows:
            if read_only:
                can_read, can_edit = True, True
            else:
                row = saved_fields.get(field["id"])
                raw_edit = bool(row["can_edit"]) if row else False
                can_edit = raw_edit
                can_read = bool(row["can_read"]) if row else False
                can_read = can_read or can_edit
            fields.append({
                "id": field["id"],
                "object_id": field["object_id"],
                "object_api": field["object_api"],
                "object_label": field["object_label"],
                "api_name": field["api_name"],
                "label": field["label"],
                "type": field["type"],
                "can_read": can_read,
                "can_edit": can_edit,
            })
        return {"subject": subject, "objects": objects, "fields": fields}

    def _setup_security_detail(self, conn, subject_type, subject_id):
        # user_org_id is not needed beyond a single-org install; derive from the subject.
        row = conn.execute("SELECT org_id FROM profiles WHERE id = ?", (subject_id,)).fetchone() if subject_type == security.SUBJECT_PROFILE else None
        if not row and subject_type == security.SUBJECT_PERMISSION_SET:
            row = conn.execute("SELECT org_id FROM permission_sets WHERE id = ?", (subject_id,)).fetchone()
        if not row:
            raise ApiError(404, "Permission subject not found.")
        return self._security_detail_for(conn, subject_type, subject_id, row["org_id"])

    def _setup_save_object_permissions(self, conn, subject_type, subject_id, body):
        body = self._require_dict(body)
        row = conn.execute("SELECT org_id FROM profiles WHERE id = ?", (subject_id,)).fetchone() if subject_type == security.SUBJECT_PROFILE else None
        if not row and subject_type == security.SUBJECT_PERMISSION_SET:
            row = conn.execute("SELECT org_id FROM permission_sets WHERE id = ?", (subject_id,)).fetchone()
        if not row:
            raise ApiError(404, "Permission subject not found.")
        subject = self._subject_or_404(conn, subject_type, subject_id)
        if subject["read_only"]:
            raise ApiError(400, "The System Administrator profile always has full access and cannot be changed.")
        grants = body.get("grants")
        if not isinstance(grants, list):
            raise ApiError(400, "grants must be a list.")
        seen = {}
        for item in grants:
            if not isinstance(item, dict):
                raise ApiError(400, "Each grant must be an object.")
            object_id = str(item.get("object_id") or "")
            obj = meta.get_object_by_id(conn, object_id)
            if not obj or obj["org_id"] != row["org_id"]:
                raise ApiError(400, "One of the selected objects does not exist.")
            seen[object_id] = security.normalize_object_grant(item)
        conn.execute(
            "DELETE FROM object_permissions WHERE subject_type = ? AND subject_id = ?",
            (subject_type, subject_id),
        )
        for object_id, grant in seen.items():
            if any(grant.values()):
                conn.execute(
                    """
                    INSERT INTO object_permissions
                        (subject_type, subject_id, object_id, can_create, can_read, can_edit,
                         can_delete, view_all, modify_all)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        subject_type, subject_id, object_id,
                        int(grant["can_create"]), int(grant["can_read"]), int(grant["can_edit"]),
                        int(grant["can_delete"]), int(grant["view_all"]), int(grant["modify_all"]),
                    ),
                )
        conn.commit()
        return {"ok": True}

    def _setup_save_field_permissions(self, conn, subject_type, subject_id, body):
        body = self._require_dict(body)
        row = conn.execute("SELECT org_id FROM profiles WHERE id = ?", (subject_id,)).fetchone() if subject_type == security.SUBJECT_PROFILE else None
        if not row and subject_type == security.SUBJECT_PERMISSION_SET:
            row = conn.execute("SELECT org_id FROM permission_sets WHERE id = ?", (subject_id,)).fetchone()
        if not row:
            raise ApiError(404, "Permission subject not found.")
        subject = self._subject_or_404(conn, subject_type, subject_id)
        if subject["read_only"]:
            raise ApiError(400, "The System Administrator profile always has full access and cannot be changed.")
        grants = body.get("grants")
        if not isinstance(grants, list):
            raise ApiError(400, "grants must be a list.")
        seen = {}
        for item in grants:
            if not isinstance(item, dict):
                raise ApiError(400, "Each grant must be an object.")
            field_id = str(item.get("field_id") or "")
            field = conn.execute(
                "SELECT f.id FROM fields f JOIN objects o ON o.id = f.object_id WHERE f.id = ? AND o.org_id = ?",
                (field_id, row["org_id"]),
            ).fetchone()
            if not field:
                raise ApiError(400, "One of the selected fields does not exist.")
            can_edit = bool(item.get("can_edit"))
            can_read = bool(item.get("can_read")) or can_edit
            seen[field_id] = {"can_read": can_read, "can_edit": can_edit}
        for field_id, grant in seen.items():
            if grant["can_read"]:
                conn.execute(
                    """
                    INSERT INTO field_permissions (subject_type, subject_id, field_id, can_read, can_edit)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(subject_type, subject_id, field_id)
                    DO UPDATE SET can_read = excluded.can_read, can_edit = excluded.can_edit
                    """,
                    (subject_type, subject_id, field_id, int(grant["can_read"]), int(grant["can_edit"])),
                )
            else:
                conn.execute(
                    "DELETE FROM field_permissions WHERE subject_type = ? AND subject_id = ? AND field_id = ?",
                    (subject_type, subject_id, field_id),
                )
        conn.commit()
        return {"ok": True}
