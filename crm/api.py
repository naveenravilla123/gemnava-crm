"""JSON API for GemNava CRM.

Every handler returns (http_status, payload_dict, set_cookie_or_None).
Auth uses an HttpOnly session cookie bound to one active tenant membership.
Setup endpoints require the tenant System Administrator profile.
"""

import json
import re
import secrets
from datetime import datetime
from urllib.parse import unquote

from . import admin
from . import audit
from . import business
from . import exchange
from . import formulas
from . import metadata as meta
from . import platform
from . import records as record_service
from . import security
from . import tenants
from .auth import hash_password, verify_password
from .database import iso_from_now, now_iso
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


def _int(value, default, minimum=1, maximum=500):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, number))


class CrmApi:
    def __init__(self, db_path):
        self.db_path = db_path

    # ------------------------------------------------------------------ entry
    def handle(self, method, path, query, body, session_token, raw_body=None, headers=None, remote_addr=None):
        conn = _connect(self.db_path)
        try:
            if len(path) > 1 and path.endswith("/"):
                path = path[:-1]
            query = query or {}
            headers = headers or {}

            if method == "POST" and path == "/api/login":
                return self._login(conn, body, headers, remote_addr)
            if method == "POST" and path == "/api/logout":
                return self._logout(conn, session_token)

            match = re.fullmatch(r"/api/webhooks/email/([^/]+)", path)
            if match and method == "POST":
                org_id = unquote(match.group(1))
                signature = headers.get("x-gemnava-signature") or headers.get("X-Gemnava-Signature")
                result = business.handle_email_webhook(conn, org_id, raw_body, signature, body)
                conn.commit()
                return 200, result, None

            if method == "GET" and path == "/api/public/health":
                return 200, {"ok": True, "service": "Gemnava CRM"}, None

            user = self._authenticate(conn, session_token)

            # ---------------------------------------------------------- session
            if method == "GET" and path == "/api/me":
                return 200, self._me_payload(conn, user), None
            if method == "POST" and path == "/api/session/tenant":
                return 200, self._switch_tenant(conn, user, body, session_token), None
            if method == "GET" and path == "/api/tenants":
                return 200, {"tenants": tenants.tenants_for_user(conn, user)}, None
            if method == "POST" and path == "/api/tenants":
                body = self._require_dict(body)
                result = tenants.provision_tenant(conn, user, body)
                if not result.get("idempotent"):
                    self._switch_session_tenant(conn, session_token, result["tenant"]["id"])
                    conn.commit()
                    user = security.load_user(conn, user["id"], result["tenant"]["id"]) or user
                    result["user"] = self._serialize_user(conn, user)
                    result["active"] = True
                return 201, result, None

            if method == "GET" and path == "/api/dashboard":
                return 200, business.dashboard(conn, user), None

            match = re.fullmatch(r"/api/customer-360/([^/]+)", path)
            if match and method == "GET":
                return 200, business.customer_360(conn, user, unquote(match.group(1))), None

            if method == "GET" and path == "/api/search":
                return 200, self._search(conn, user, (query.get("q") or [""])[0]), None

            if method == "GET" and path == "/api/home":
                return 200, self._home(conn, user), None

            if method == "GET" and path == "/api/objects":
                return 200, self._list_objects(conn, user), None

            # ------------------------------------------------------------- apps
            if method == "GET" and path == "/api/apps":
                return 200, {"apps": platform.apps_for_user(conn, user)}, None
            match = re.fullmatch(r"/api/apps/([^/]+)", path)
            if match and method == "GET":
                return 200, self._app_detail(conn, user, unquote(match.group(1))), None

            # ---------------------------------------------------------- records
            match = re.fullmatch(r"/api/objects/([^/]+)/records", path)
            if match and method == "POST":
                return 201, self._create_record(conn, user, unquote(match.group(1)), body), None
            match = re.fullmatch(r"/api/objects/([^/]+)", path)
            if match and method == "GET":
                return 200, self._list_records(conn, user, unquote(match.group(1)), query), None

            # ------------------------------------------------------ list views
            match = re.fullmatch(r"/api/objects/([^/]+)/views", path)
            if match:
                api_name = unquote(match.group(1))
                if method == "GET":
                    return 200, self._list_views(conn, user, api_name), None
                if method == "POST":
                    return 201, self._create_view(conn, user, api_name, body), None
            match = re.fullmatch(r"/api/objects/([^/]+)/views/([^/]+)", path)
            if match:
                api_name, view_id = unquote(match.group(1)), unquote(match.group(2))
                if method == "PUT":
                    return 200, self._update_view(conn, user, api_name, view_id, body), None
                if method == "DELETE":
                    return 200, self._delete_view(conn, user, api_name, view_id), None

            # ------------------------------------------------- import / export
            match = re.fullmatch(r"/api/objects/([^/]+)/import", path)
            if match and method == "POST":
                api_name = unquote(match.group(1))
                result = exchange.import_records(conn, user, api_name, body)
                conn.commit()
                return 200, result, None
            match = re.fullmatch(r"/api/objects/([^/]+)/export", path)
            if match and method == "GET":
                return 200, exchange.export_records(conn, user, unquote(match.group(1)), {}, query), None
            match = re.fullmatch(r"/api/objects/([^/]+)/export", path)
            if match and method == "POST":
                return 200, exchange.export_records(conn, user, unquote(match.group(1)), body), None

            # ----------------------------------------------------- record ops
            match = re.fullmatch(r"/api/records/([^/]+)/share/([^/]+)", path)
            if match and method == "DELETE":
                return 200, self._remove_share(conn, user, unquote(match.group(1)), unquote(match.group(2))), None
            match = re.fullmatch(r"/api/records/([^/]+)/share", path)
            if match and method == "POST":
                return 200, self._add_share(conn, user, unquote(match.group(1)), body), None
            match = re.fullmatch(r"/api/records/([^/]+)/transfer-owner", path)
            if match and method == "POST":
                return 200, self._transfer_owner(conn, user, unquote(match.group(1)), body), None
            match = re.fullmatch(r"/api/records/([^/]+)/history", path)
            if match and method == "GET":
                return 200, self._record_history(conn, user, unquote(match.group(1))), None
            match = re.fullmatch(r"/api/records/([^/]+)/related", path)
            if match and method == "GET":
                return 200, self._record_related(conn, user, unquote(match.group(1))), None
            match = re.fullmatch(r"/api/records/([^/]+)", path)
            if match:
                record_id = unquote(match.group(1))
                if method == "GET":
                    return 200, self._record_detail(conn, user, record_id), None
                if method == "PATCH":
                    return 200, self._update_record(conn, user, record_id, body), None
                if method == "DELETE":
                    return 200, self._delete_record(conn, user, record_id), None

            # ------------------------------------------------- business actions
            match = re.fullmatch(r"/api/leads/([^/]+)/convert", path)
            if match and method == "POST":
                result = business.convert_lead(conn, user, unquote(match.group(1)), body)
                conn.commit()
                return 200, result, None
            match = re.fullmatch(r"/api/quotes/([^/]+)/(submit|approve|accept|order)", path)
            if match and method == "POST":
                quote_id, action = unquote(match.group(1)), match.group(2)
                handlers = {
                    "submit": lambda: business.submit_quote(conn, user, quote_id),
                    "approve": lambda: business.approve_quote(conn, user, quote_id, body),
                    "accept": lambda: business.accept_quote(conn, user, quote_id, body),
                    "order": lambda: business.create_order_from_quote(conn, user, quote_id, body),
                }
                result = handlers[action]()
                conn.commit()
                return 200, result, None
            match = re.fullmatch(r"/api/order-items/([^/]+)/ship", path)
            if match and method == "POST":
                result = business.ship_order_item(conn, user, unquote(match.group(1)), body)
                conn.commit()
                return 200, result, None
            match = re.fullmatch(r"/api/cases/([^/]+)/(comments|assign|resolve|reopen)", path)
            if match and method == "POST":
                case_id, action = unquote(match.group(1)), match.group(2)
                handlers = {
                    "comments": lambda: business.case_comment(conn, user, case_id, body),
                    "assign": lambda: business.assign_case(conn, user, case_id, body),
                    "resolve": lambda: business.resolve_case(conn, user, case_id, body),
                    "reopen": lambda: business.reopen_case(conn, user, case_id),
                }
                result = handlers[action]()
                conn.commit()
                return 200, result, None
            match = re.fullmatch(r"/api/marketing/segments/([^/]+)/preview", path)
            if match and method == "POST":
                return 200, business.preview_segment(conn, user, unquote(match.group(1))), None
            if method == "POST" and path == "/api/marketing/send-jobs":
                result = business.create_send_job(conn, user, body)
                conn.commit()
                return 201, result, None
            match = re.fullmatch(r"/api/marketing/send-jobs/([^/]+)/run", path)
            if match and method == "POST":
                user["_force_send"] = True
                result = business.process_send_job(conn, user, unquote(match.group(1)))
                conn.commit()
                return 200, result, None
            match = re.fullmatch(r"/api/marketing/campaigns/([^/]+)/report", path)
            if match and method == "GET":
                return 200, business.campaign_report(conn, user, unquote(match.group(1))), None
            if method == "POST" and path == "/api/marketing/consent":
                result = self._marketing_consent(conn, user, body)
                conn.commit()
                return 200, result, None

            # -------------------------------------------------------- setup
            if path.startswith("/api/setup/"):
                self._require_admin(user)
                result = self._handle_setup(conn, user, method, path, query, body)
                if result is not None:
                    return result

            raise ApiError(404, "Endpoint not found.")
        finally:
            conn.close()

    # ------------------------------------------------------------- auth helpers
    def _login(self, conn, body, headers=None, remote_addr=None):
        body = self._require_dict(body)
        headers = headers or {}
        email = str(body.get("email") or "").strip().lower()
        password = str(body.get("password") or "")
        user_agent = headers.get("user-agent") or headers.get("User-Agent") or ""
        forwarded = headers.get("x-forwarded-for") or headers.get("X-Forwarded-For") or ""
        ip_address = str(forwarded).split(",")[0].strip() or str(remote_addr or "")

        def fail(reason, user_id=None, org_id=None):
            admin.record_login(conn, org_id, user_id, email, False, reason, ip_address, user_agent)
            conn.commit()
            raise ApiError(401, reason)

        row = conn.execute("SELECT * FROM users WHERE lower(email) = ?", (email,)).fetchone()
        if not row or not verify_password(password, row["password_hash"]):
            fail("Incorrect email or password.")
        if not bool(row["active"]):
            fail("This user is inactive.", row["id"], row["org_id"])
        memberships = conn.execute(
            """SELECT m.*, p.allow_login FROM tenant_memberships m JOIN profiles p ON p.id = m.profile_id
               WHERE m.user_id = ? AND m.active = 1 ORDER BY m.created_at, m.id""",
            (row["id"],),
        ).fetchall()
        if not memberships:
            fail("This user has no active tenant membership.", row["id"], row["org_id"])
        chosen = next((m for m in memberships if m["org_id"] == row["org_id"]), memberships[0])
        user = security.load_user(conn, row["id"], chosen["org_id"])
        if not user:
            fail("This user has no active tenant membership.", row["id"], row["org_id"])
        if "allow_login" in chosen.keys() and not bool(chosen["allow_login"]):
            fail("This profile does not allow sign-in.", row["id"], chosen["org_id"])
        token = secrets.token_urlsafe(32)
        conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (now_iso(),))
        conn.execute(
            "INSERT INTO sessions (token, user_id, expires_at, created_at, active_org_id) VALUES (?, ?, ?, ?, ?)",
            (token, row["id"], iso_from_now(days=SESSION_DAYS), now_iso(), user["org_id"]),
        )
        admin.record_login(conn, user["org_id"], user["id"], email, True, "", ip_address, user_agent)
        audit.log_event(conn, user["org_id"], user["id"], "auth.login", "User", user["id"], f"{user['name']} signed in")
        conn.commit()
        cookie = f"{COOKIE_NAME}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={SESSION_DAYS * 86400}"
        return 200, self._me_payload(conn, user), cookie

    def _logout(self, conn, session_token):
        if session_token:
            row = conn.execute("SELECT user_id, active_org_id FROM sessions WHERE token = ?", (session_token,)).fetchone()
            if row and row["active_org_id"]:
                audit.log_event(conn, row["active_org_id"], row["user_id"], "auth.logout", "User", row["user_id"], "Signed out")
            conn.execute("DELETE FROM sessions WHERE token = ?", (session_token,))
            conn.commit()
        clear_cookie = f"{COOKIE_NAME}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"
        return 200, {"ok": True}, clear_cookie

    def _authenticate(self, conn, session_token):
        if not session_token:
            raise ApiError(401, "Sign in to continue.")
        row = conn.execute(
            "SELECT user_id, active_org_id FROM sessions WHERE token = ? AND expires_at > ?",
            (session_token, now_iso()),
        ).fetchone()
        if not row:
            raise ApiError(401, "Your session has expired. Sign in again.")
        base = conn.execute("SELECT active FROM users WHERE id = ?", (row["user_id"],)).fetchone()
        if not base or not base["active"]:
            raise ApiError(401, "This user is inactive.")
        user = security.load_user(conn, row["user_id"], row["active_org_id"]) if row["active_org_id"] else security.load_user(conn, row["user_id"])
        if not user:
            raise ApiError(401, "Your tenant membership is not active.")
        if not user.get("profile_allow_login", True):
            raise ApiError(401, "This profile does not allow sign-in.")
        return user

    def _switch_session_tenant(self, conn, session_token, tenant_id):
        if session_token:
            conn.execute("UPDATE sessions SET active_org_id = ? WHERE token = ?", (tenant_id, session_token))

    def _switch_tenant(self, conn, user, body, session_token):
        body = self._require_dict(body)
        tenant_id = str(body.get("tenant_id") or body.get("org_id") or "").strip()
        if not tenant_id:
            raise ApiError(400, "tenant_id is required.")
        membership = conn.execute(
            "SELECT * FROM tenant_memberships WHERE user_id = ? AND org_id = ? AND active = 1",
            (user["id"], tenant_id),
        ).fetchone()
        if not membership:
            raise ApiError(403, "You are not an active member of this tenant.")
        self._switch_session_tenant(conn, session_token, tenant_id)
        new_user = security.load_user(conn, user["id"], tenant_id)
        audit.log_event(conn, tenant_id, user["id"], "tenant.switch", "Tenant", tenant_id, f"Switched to {tenant_id}")
        conn.commit()
        return self._me_payload(conn, new_user)

    def _require_admin(self, user):
        if not security.is_admin(user):
            raise ApiError(403, "System Administrator access is required.")

    @staticmethod
    def _require_dict(body):
        if not isinstance(body, dict):
            raise ApiError(400, "Request body must be a JSON object.")
        return body

    def _me_payload(self, conn, user):
        org = tenants.get_tenant(conn, user["org_id"])
        return {
            "user": self._serialize_user(conn, user),
            "org": tenants.serialize_tenant(org) if org else {"id": user["org_id"], "name": "Tenant"},
            "tenants": tenants.tenants_for_user(conn, user),
            "apps": platform.apps_for_user(conn, user),
        }

    def _org(self, conn, org_id):
        row = tenants.get_tenant(conn, org_id)
        return tenants.serialize_tenant(row) if row else {"id": org_id, "name": "Tenant"}

    def _serialize_user(self, conn, user):
        permission_sets = conn.execute(
            """
            SELECT ps.id, ps.name
            FROM permission_sets ps
            JOIN membership_permission_sets mps ON mps.permission_set_id = ps.id
            WHERE mps.membership_id = ?
            ORDER BY ps.name
            """,
            (user["membership_id"],),
        ).fetchall()
        return {
            "id": user["id"],
            "name": user["name"],
            "email": user["email"],
            "title": user.get("title") or "",
            "active": bool(user["active"]),
            "org_id": user["org_id"],
            "membership_id": user["membership_id"],
            "is_platform_admin": bool(user.get("is_platform_admin")),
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
    def _object_for_user(self, conn, user, api_name, allow_archived=False):
        obj = meta.get_object_by_api(conn, api_name, user["org_id"])
        if not obj or (obj["archived_at"] and not allow_archived):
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
            "SELECT * FROM objects WHERE org_id = ? AND archived_at IS NULL ORDER BY sort_order, label", (user["org_id"],)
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
                values_with_formulas = {**visible_values, **meta.compute_formula_fields(conn, obj, data)}
                recent.append({
                    "id": row["id"],
                    "object_api": obj["api_name"],
                    "object_label": obj["label"],
                    "title": meta.record_title(obj["api_name"], values_with_formulas) or "Untitled",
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
                open_cases = sum(1 for row in accessible if _parse_json_object(row["data"]).get("Status") != "Closed")
                cards.append({"key": "open_cases", "label": "Open cases", "value": open_cases,
                              "format": "number", "hint": f"{count} total cases", "icon": "case"})
            elif api_name in ("Lead", "Quote", "Order", "Campaign"):
                key = api_name.lower() + "s"
                cards.append({"key": key, "label": obj["plural_label"], "value": count, "format": "number",
                              "hint": "Records you can access", "icon": "cube"})
            elif obj["kind"] == "custom" and api_name != "Project__c":
                cards.append({"key": api_name, "label": obj["plural_label"], "value": count,
                              "format": "number", "hint": "Custom object", "icon": "cube"})

        if recent:
            names = {row["id"]: row["name"] for row in conn.execute("SELECT id, name FROM users").fetchall()}
            recent.sort(key=lambda item: item["updated_at"], reverse=True)
            recent = recent[:6]
            for item in recent:
                item["owner"] = names.get(item.pop("owner_id"), "Unknown")
        return {
            "cards": cards, "objects": objects, "recent": recent,
            "apps": platform.apps_for_user(conn, user), "dashboard": business.dashboard(conn, user),
        }

    def _list_objects(self, conn, user):
        rows = conn.execute(
            "SELECT * FROM objects WHERE org_id = ? AND archived_at IS NULL ORDER BY sort_order, label", (user["org_id"],)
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

    def _app_detail(self, conn, user, api_name):
        row = conn.execute(
            "SELECT * FROM apps WHERE org_id = ? AND api_name = ?", (user["org_id"], api_name)
        ).fetchone()
        if not row or row["status"] == "archived" or not platform.app_visible_to(conn, row, user):
            raise ApiError(404, "App not found.")
        item = platform.serialize_app(conn, row)
        item["tabs"] = platform.app_tabs_for_user(conn, row, user)
        item["landing"] = item["landing"] if any(t["object_api"] == item["landing"] for t in item["tabs"]) else (
            item["tabs"][0]["object_api"] if item["tabs"] else ""
        )
        return {"app": item, "objects": self._list_objects(conn, user)["objects"]}

    def _list_records(self, conn, user, api_name, query=None):
        query = query or {}
        obj = self._object_for_user(conn, user, api_name)
        obj_perm, all_fields, visible_fields, field_perms = meta.context_for_object(conn, user, obj)
        if not obj_perm["can_read"]:
            raise ApiError(403, f"You do not have access to {obj['plural_label']}.")
        record_types = platform.list_record_types(conn, obj)
        requested_rt = (query.get("record_type") or [None])[0]
        view_id = (query.get("view_id") or [None])[0]
        view = None
        if view_id:
            view = platform.get_list_view(conn, obj, view_id, user)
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
        filters = None
        if view is not None:
            filters = _parse_json_object(view["filters"]) if isinstance(view["filters"], str) else view["filters"]
            try:
                filters = json.loads(view["filters"] or "[]")
            except ValueError:
                filters = []
        elif query.get("filters"):
            try:
                filters = json.loads(query["filters"][0])
            except ValueError:
                raise ApiError(400, "filters must be valid JSON.")
        if isinstance(filters, list) and filters:
            records = platform.apply_filters(records, filters)
        q = str((query.get("q") or [""])[0] or "").strip().casefold()
        if q:
            def matches(record):
                parts = [record.get("title"), record.get("owner", {}).get("name")]
                parts += [str(v) for v in record.get("values", {}).values() if v not in (None, "")]
                parts += [str(v) for v in record.get("display", {}).values() if v]
                return q in " ".join(parts).casefold()
            records = [r for r in records if matches(r)]
        sort_by = str((query.get("sort_by") or [""])[0] or (view["sort_by"] if view else "") or "").strip()
        sort_dir = str((query.get("sort_dir") or [""])[0] or (view["sort_dir"] if view else "asc") or "asc").lower()
        visible_apis = {f["api_name"] for f in visible_fields}
        if sort_by and sort_by in visible_apis:
            def sort_key(record):
                value = record.get("values", {}).get(sort_by)
                if value is None or value == "":
                    return (1, "")
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    return (0, value)
                return (0, str(value).casefold())
            records.sort(key=sort_key, reverse=(sort_dir == "desc"))
        total = len(records)
        limit = _int((query.get("limit") or [None])[0], 0, 1, 1000) if query.get("limit") else None
        offset = _int((query.get("offset") or [0])[0], 0, 0, 100000)
        if limit:
            records = records[offset:offset + limit]
        elif offset:
            records = records[offset:]
        fields_payload = meta.serialize_visible_fields(visible_fields, field_perms)
        layout = platform.effective_layout(conn, obj, visible_apis, user["profile_id"],
                                           requested_rt if requested_rt else (record_types[0]["id"] if len(record_types) == 1 else None))
        return {
            "object": meta.serialize_object(obj, fields_payload, obj_perm, total),
            "records": records,
            "total": total,
            "lookup_options": meta.lookup_options(conn, user, all_fields, field_perms, obj),
            "views": platform.list_views_for(conn, obj, user),
            "layout": layout,
            "record_types": record_types,
        }

    def _record_detail(self, conn, user, record_id, record_type_id=None):
        record, obj = self._record_for_user(conn, user, record_id)
        if obj["archived_at"]:
            raise ApiError(404, "Record not found.")
        obj_perm, all_fields, visible_fields, field_perms = meta.context_for_object(conn, user, obj)
        access = security.record_access(conn, user, obj, record, obj_perm)
        if not access["can_read"]:
            raise ApiError(403, "You do not have access to this record.")
        rt_id = record_type_id or (record["record_type_id"] if "record_type_id" in record.keys() else None)
        payload = meta.record_payload(
            conn, user, obj, visible_fields, record, obj_perm, access=access
        )
        visible_fields_payload = meta.serialize_visible_fields(visible_fields, field_perms)
        layout = platform.effective_layout(conn, obj, {f["api_name"] for f in visible_fields}, user["profile_id"], rt_id)
        shares, candidates = [], []
        if access["can_share"]:
            shares = [
                {"user_id": row["user_id"], "name": row["name"], "email": row["email"], "access": row["access"]}
                for row in conn.execute(
                    """SELECT rs.user_id, rs.access, u.name, u.email FROM record_shares rs
                       JOIN users u ON u.id = rs.user_id JOIN tenant_memberships m ON m.user_id = u.id AND m.org_id = ?
                       WHERE rs.record_id = ? ORDER BY u.name""",
                    (user["org_id"], record["id"]),
                ).fetchall()
            ]
            candidates = [
                {"id": row["id"], "name": row["name"], "email": row["email"], "profile_name": row["profile_name"]}
                for row in conn.execute(
                    """SELECT u.id, u.name, u.email, p.name AS profile_name
                       FROM tenant_memberships m JOIN users u ON u.id = m.user_id JOIN profiles p ON p.id = m.profile_id
                       WHERE m.org_id = ? AND m.active = 1 AND u.active = 1 AND u.id != ? AND u.id != ?
                       ORDER BY u.name""",
                    (user["org_id"], record["owner_id"], user["id"]),
                ).fetchall()
            ]
        history = audit.list_field_history(conn, user["org_id"], record["id"], {f["api_name"]: f["label"] for f in all_fields})
        actions = self._record_actions(obj, payload, access)
        return {
            "object": meta.serialize_object(obj, visible_fields_payload, obj_perm),
            "record": payload,
            "layout": layout,
            "record_types": platform.list_record_types(conn, obj),
            "shares": shares,
            "share_candidates": candidates,
            "lookup_options": meta.lookup_options(conn, user, all_fields, field_perms, obj),
            "history": history[:100],
            "actions": actions,
        }

    @staticmethod
    def _record_actions(obj, payload, access):
        api = obj["api_name"]
        data = payload.get("values", {}) if payload else {}
        actions = []
        if not access.get("can_edit"):
            return actions
        if api == "Lead" and data.get("Status") != "Converted" and data.get("Status") != "Unqualified":
            actions.append({"key": "convert-lead", "label": "Convert lead"})
        if api == "Quote":
            status = data.get("Status")
            if status in ("Draft", "In Review"):
                actions.append({"key": "quote-submit", "label": "Submit for review"})
            if status in ("Draft", "In Review"):
                actions.append({"key": "quote-approve", "label": "Approve quote"})
            if status == "Approved":
                actions.append({"key": "quote-accept", "label": "Mark accepted"})
            if status == "Accepted":
                actions.append({"key": "quote-order", "label": "Create order"})
        if api == "OrderItem":
            try:
                remaining = float(data.get("Quantity") or 0) - float(data.get("ShippedQuantity") or 0)
            except (TypeError, ValueError):
                remaining = 0
            if remaining > 0:
                actions.append({"key": "ship-item", "label": "Ship quantity"})
        if api == "Case":
            actions.append({"key": "case-comment", "label": "Add comment"})
            actions.append({"key": "case-assign", "label": "Route / assign"})
            if data.get("Status") != "Closed":
                actions.append({"key": "case-resolve", "label": "Close case"})
            else:
                actions.append({"key": "case-reopen", "label": "Reopen case"})
        if api == "Account":
            actions.append({"key": "customer-360", "label": "Customer 360"})
        if api == "Segment":
            actions.append({"key": "segment-preview", "label": "Preview audience"})
        if api == "SendJob" and data.get("Status") in ("Scheduled", "Failed"):
            actions.append({"key": "send-run", "label": "Run send now"})
        if api == "Campaign":
            actions.append({"key": "campaign-report", "label": "Campaign report"})
        return actions

    def _record_history(self, conn, user, record_id):
        record, obj = self._record_for_user(conn, user, record_id)
        obj_perm = security.effective_object_permission(conn, user, obj)
        if not security.record_access(conn, user, obj, record, obj_perm)["can_read"]:
            raise ApiError(403, "You do not have access to this record.")
        labels = {f["api_name"]: f["label"] for f in meta.get_fields(conn, obj["id"])}
        return {"record_id": record_id, "history": audit.list_field_history(conn, user["org_id"], record_id, labels)}

    def _related_lists(self, conn, user, obj, record):
        children = conn.execute(
            """SELECT f.api_name AS field_api, f.label AS field_label, o.*
               FROM fields f JOIN objects o ON o.id = f.object_id
               WHERE f.reference_to = ? AND o.org_id = ? AND o.archived_at IS NULL
               ORDER BY o.sort_order, o.label""",
            (obj["api_name"], user["org_id"]),
        ).fetchall()
        result = []
        for child in children:
            if child["org_id"] != user["org_id"]:
                continue
            child_obj = meta.get_object_by_id(conn, child["id"])
            c_perm, c_all, c_visible, _ = meta.context_for_object(conn, user, child_obj)
            if not c_perm["can_read"]:
                continue
            items = []
            for row in conn.execute("SELECT * FROM records WHERE object_id = ? ORDER BY updated_at DESC", (child_obj["id"],)).fetchall():
                data = _parse_json_object(row["data"])
                if data.get(child["field_api"]) != record["id"]:
                    continue
                payload = meta.record_payload(conn, user, child_obj, c_visible, row, c_perm)
                if payload is not None:
                    items.append(payload)
                    if len(items) >= 25:
                        break
            result.append({"object_api": child_obj["api_name"], "label": child_obj["plural_label"],
                           "field_api": child["field_api"], "records": items, "count": len(items)})
        return result

    def _record_related(self, conn, user, record_id):
        record, obj = self._record_for_user(conn, user, record_id)
        obj_perm = security.effective_object_permission(conn, user, obj)
        if not security.record_access(conn, user, obj, record, obj_perm)["can_read"]:
            raise ApiError(403, "You do not have access to this record.")
        return {"record_id": record_id, "related_lists": self._related_lists(conn, user, obj, record)}

    def _search(self, conn, user, q):
        term = str(q or "").strip().casefold()
        if len(term) < 2:
            return {"query": q or "", "results": []}
        results = []
        objects = conn.execute("SELECT * FROM objects WHERE org_id = ? AND archived_at IS NULL ORDER BY sort_order", (user["org_id"],)).fetchall()
        for obj in objects:
            obj_perm, all_fields, visible, _ = meta.context_for_object(conn, user, obj)
            if not obj_perm["can_read"]:
                continue
            visible_apis = {f["api_name"] for f in visible}
            for row in conn.execute("SELECT * FROM records WHERE object_id = ?", (obj["id"],)).fetchall():
                if not security.record_access(conn, user, obj, row, obj_perm)["can_read"]:
                    continue
                data = _parse_json_object(row["data"])
                data.update(meta.compute_formula_fields(conn, obj, data))
                haystack = " ".join(str(data.get(api) or "") for api in visible_apis).casefold()
                if term in haystack:
                    results.append({
                        "id": row["id"], "object_api": obj["api_name"], "object_label": obj["label"],
                        "title": meta.record_title(obj["api_name"], data) or "Untitled",
                        "updated_at": row["updated_at"],
                    })
                    if len(results) >= 50:
                        return {"query": q, "results": results}
        results.sort(key=lambda item: item["updated_at"], reverse=True)
        return {"query": q, "results": results[:25]}

    # ------------------------------------------------------------- write routes
    def _create_record(self, conn, user, api_name, body):
        obj = self._object_for_user(conn, user, api_name)
        body = self._require_dict(body)
        body = dict(body)
        record_type_id = body.pop("_record_type_id", None)
        rec = record_service.create_with_business(conn, user, obj, body, record_type_id=record_type_id)
        conn.commit()
        return {"id": rec["id"], "object_api": obj["api_name"]}

    def _update_record(self, conn, user, record_id, body):
        record, obj = self._record_for_user(conn, user, record_id)
        if obj["archived_at"]:
            raise ApiError(404, "Record not found.")
        body = self._require_dict(body)
        record_service.update_with_business(conn, user, obj, record, body)
        conn.commit()
        return {"ok": True, "id": record["id"]}

    def _delete_record(self, conn, user, record_id):
        record, obj = self._record_for_user(conn, user, record_id)
        if obj["archived_at"]:
            raise ApiError(404, "Record not found.")
        record_service.delete_with_business(conn, user, obj, record)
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
        target = security.load_user(conn, target_id, user["org_id"])
        if not target or not target["active"]:
            raise ApiError(400, "Choose an active user in this tenant.")
        if target["id"] == record["owner_id"]:
            raise ApiError(400, "This user already owns the record.")
        target_perm = security.effective_object_permission(conn, target, obj)
        if not target_perm["can_read"]:
            raise ApiError(400, f"{target['name']} does not have Read access to {obj['label']}. Grant object access first.")
        conn.execute(
            """INSERT INTO record_shares (record_id, user_id, access, created_at) VALUES (?, ?, ?, ?)
               ON CONFLICT(record_id, user_id) DO UPDATE SET access = excluded.access""",
            (record["id"], target["id"], access_level, now_iso()),
        )
        audit.log_event(conn, user["org_id"], user["id"], "share.add", "Record", record["id"],
                        f"Shared {obj['label']} with {target['name']} ({access_level})")
        conn.commit()
        return {"ok": True}

    def _remove_share(self, conn, user, record_id, target_id):
        record, obj = self._record_for_user(conn, user, record_id)
        obj_perm = security.effective_object_permission(conn, user, obj)
        access = security.record_access(conn, user, obj, record, obj_perm)
        if not access["can_share"]:
            raise ApiError(403, "Only the record owner or a user with Modify All Records can change sharing.")
        conn.execute("DELETE FROM record_shares WHERE record_id = ? AND user_id = ?", (record["id"], target_id))
        audit.log_event(conn, user["org_id"], user["id"], "share.remove", "Record", record["id"], "Removed a manual share")
        conn.commit()
        return {"ok": True}

    def _transfer_owner(self, conn, user, record_id, body):
        record, obj = self._record_for_user(conn, user, record_id)
        body = self._require_dict(body)
        obj_perm = security.effective_object_permission(conn, user, obj)
        access = security.record_access(conn, user, obj, record, obj_perm)
        if not (obj_perm["modify_all"] or (access["can_edit"] and record["owner_id"] == user["id"])):
            raise ApiError(403, "Only the record owner or a user with Modify All Records can transfer ownership.")
        target_id = str(body.get("user_id") or "")
        target = security.load_user(conn, target_id, user["org_id"])
        if not target or not target["active"]:
            raise ApiError(400, "Choose an active member of this tenant.")
        if target_id == record["owner_id"]:
            return {"ok": True, "owner_id": target_id, "unchanged": True}
        target_obj = obj
        if not security.effective_object_permission(conn, target, target_obj)["can_read"]:
            raise ApiError(400, f"{target['name']} cannot read {obj['label']} records. Grant object access first.")
        conn.execute("UPDATE records SET owner_id = ?, updated_at = ?, version = version + 1 WHERE id = ?",
                     (target_id, now_iso(), record["id"]))
        audit.log_event(conn, user["org_id"], user["id"], "record.transfer", obj["api_name"], record["id"],
                        f"Transferred ownership to {target['name']}")
        conn.commit()
        return {"ok": True, "owner_id": target_id, "owner_name": target["name"]}

    # --------------------------------------------------------------- list views
    def _list_views(self, conn, user, api_name):
        obj = self._object_for_user(conn, user, api_name)
        return {"views": platform.list_views_for(conn, obj, user)}

    def _create_view(self, conn, user, api_name, body):
        obj = self._object_for_user(conn, user, api_name)
        if not security.effective_object_permission(conn, user, obj)["can_read"]:
            raise ApiError(403, "You do not have access to this object.")
        view = platform.create_list_view(conn, obj, user, self._require_dict(body))
        conn.commit()
        return {"ok": True, "view": view}

    def _update_view(self, conn, user, api_name, view_id, body):
        obj = self._object_for_user(conn, user, api_name)
        view = platform.update_list_view(conn, obj, user, view_id, self._require_dict(body))
        conn.commit()
        return {"ok": True, "view": view}

    def _delete_view(self, conn, user, api_name, view_id):
        obj = self._object_for_user(conn, user, api_name)
        platform.delete_list_view(conn, obj, user, view_id)
        conn.commit()
        return {"ok": True}

    def _marketing_consent(self, conn, user, body):
        body = self._require_dict(body)
        email = str(body.get("email") or "").strip().lower()
        channel = str(body.get("channel") or "Email").strip()
        status = str(body.get("status") or "").strip()
        if not EMAIL_RE.match(email):
            raise ApiError(400, "Enter a valid email address.")
        if channel not in ("Email", "SMS", "WhatsApp"):
            raise ApiError(400, "Channel must be Email, SMS, or WhatsApp.")
        if status not in ("Subscribed", "Unsubscribed", "Suppressed"):
            raise ApiError(400, "Status must be Subscribed, Unsubscribed, or Suppressed.")
        if not meta.get_object_by_api(conn, "Consent", user["org_id"]):
            raise ApiError(400, "Marketing is not installed for this tenant.")
        perm = security.effective_object_permission(conn, user, meta.get_object_by_api(conn, "Consent", user["org_id"]))
        if not (perm["can_create"] or perm["can_edit"]):
            raise ApiError(403, "You do not have permission to change consent.")
        rec = business.ensure_consent(conn, user, email, channel, status, str(body.get("source") or "Workspace"))
        audit.log_event(conn, user["org_id"], user["id"], "marketing.consent", "Consent", rec["id"] if rec else "", f"{email} -> {status} ({channel})")
        return {"ok": True, "consent_id": rec["id"] if rec else None, "email": email, "channel": channel, "status": status}

    # ------------------------------------------------------------------- setup
    def _handle_setup(self, conn, user, method, path, query, body):
        if method == "GET" and path == "/api/setup/overview":
            return 200, self._setup_overview(conn, user), None
        if path == "/api/setup/objects":
            if method == "GET":
                return 200, self._setup_objects(conn, user, query), None
            if method == "POST":
                return 201, self._setup_create_object(conn, user, body), None
        match = re.fullmatch(r"/api/setup/objects/([^/]+)/fields", path)
        if match and method == "POST":
            return 201, self._setup_create_field(conn, user, unquote(match.group(1)), body), None
        match = re.fullmatch(r"/api/setup/objects/([^/]+)/fields/([^/]+)", path)
        if match and method == "PATCH":
            return 200, self._setup_update_field(conn, user, unquote(match.group(1)), unquote(match.group(2)), body), None
        if match and method == "DELETE":
            return 200, self._setup_delete_field(conn, user, unquote(match.group(1)), unquote(match.group(2))), None
        match = re.fullmatch(r"/api/setup/objects/([^/]+)/archive", path)
        if match and method == "POST":
            return 200, self._setup_archive_object(conn, user, unquote(match.group(1)), True), None
        match = re.fullmatch(r"/api/setup/objects/([^/]+)/restore", path)
        if match and method == "POST":
            return 200, self._setup_archive_object(conn, user, unquote(match.group(1)), False), None
        match = re.fullmatch(r"/api/setup/objects/([^/]+)", path)
        if match and method == "PATCH":
            return 200, self._setup_update_object(conn, user, unquote(match.group(1)), body), None
        if match and method == "DELETE":
            return 200, self._setup_delete_object(conn, user, unquote(match.group(1))), None
        match = re.fullmatch(r"/api/setup/objects/([^/]+)/layouts", path)
        if match:
            api_name = unquote(match.group(1))
            if method == "GET":
                return 200, self._setup_layouts(conn, user, api_name), None
            if method == "POST":
                return 201, self._setup_create_layout(conn, user, api_name, body), None
        match = re.fullmatch(r"/api/setup/objects/([^/]+)/layouts/([^/]+)", path)
        if match and method == "PUT":
            return 200, self._setup_update_layout(conn, user, unquote(match.group(1)), unquote(match.group(2)), body), None
        if match and method == "DELETE":
            return 200, self._setup_delete_layout(conn, user, unquote(match.group(1)), unquote(match.group(2))), None
        match = re.fullmatch(r"/api/setup/objects/([^/]+)/layouts/([^/]+)/assign", path)
        if match and method == "POST":
            return 200, self._setup_assign_layout(conn, user, unquote(match.group(1)), unquote(match.group(2)), body), None
        match = re.fullmatch(r"/api/setup/objects/([^/]+)/record-types", path)
        if match:
            api_name = unquote(match.group(1))
            if method == "GET":
                obj = self._object_for_user(conn, user, api_name, allow_archived=True)
                return 200, {"record_types": platform.list_record_types(conn, obj, include_inactive=True)}, None
            if method == "POST":
                result = self._setup_create_record_type(conn, user, api_name, body)
                return 201, result, None
        match = re.fullmatch(r"/api/setup/objects/([^/]+)/record-types/([^/]+)", path)
        if match and method == "PUT":
            return 200, self._setup_update_record_type(conn, user, unquote(match.group(1)), unquote(match.group(2)), body), None
        match = re.fullmatch(r"/api/setup/objects/([^/]+)/validation-rules", path)
        if match:
            api_name = unquote(match.group(1))
            if method == "GET":
                obj = self._object_for_user(conn, user, api_name, allow_archived=True)
                return 200, {"rules": platform.list_validation_rules(conn, obj)}, None
            if method == "POST":
                obj = self._object_for_user(conn, user, api_name)
                rule = platform.save_validation_rule(conn, obj, self._require_dict(body))
                audit.log_event(conn, user["org_id"], user["id"], "rule.create", obj["api_name"], rule["id"], f"Validation rule {rule['name']}")
                conn.commit()
                return 201, {"ok": True, "rule": rule}, None
        match = re.fullmatch(r"/api/setup/objects/([^/]+)/validation-rules/([^/]+)", path)
        if match:
            api_name, rule_id = unquote(match.group(1)), unquote(match.group(2))
            obj = self._object_for_user(conn, user, api_name)
            if method == "PUT":
                rule = platform.save_validation_rule(conn, obj, self._require_dict(body), rule_id=rule_id)
                audit.log_event(conn, user["org_id"], user["id"], "rule.update", obj["api_name"], rule_id, f"Validation rule {rule['name']}")
                conn.commit()
                return 200, {"ok": True, "rule": rule}, None
            if method == "DELETE":
                conn.execute("DELETE FROM validation_rules WHERE id = ? AND object_id = ?", (rule_id, obj["id"]))
                conn.commit()
                return 200, {"ok": True}, None
        match = re.fullmatch(r"/api/setup/objects/([^/]+)/automations", path)
        if match:
            api_name = unquote(match.group(1))
            if method == "GET":
                obj = self._object_for_user(conn, user, api_name, allow_archived=True)
                return 200, {"automations": platform.list_automations(conn, obj)}, None
            if method == "POST":
                obj = self._object_for_user(conn, user, api_name)
                rule = platform.save_automation(conn, obj, self._require_dict(body))
                audit.log_event(conn, user["org_id"], user["id"], "automation.save", obj["api_name"], rule["id"], f"Automation {rule['name']} ({rule['status']})")
                conn.commit()
                return 201, {"ok": True, "automation": rule}, None
        match = re.fullmatch(r"/api/setup/objects/([^/]+)/automations/([^/]+)", path)
        if match:
            api_name, rule_id = unquote(match.group(1)), unquote(match.group(2))
            obj = self._object_for_user(conn, user, api_name)
            if method == "PUT":
                rule = platform.save_automation(conn, obj, self._require_dict(body), rule_id=rule_id)
                audit.log_event(conn, user["org_id"], user["id"], "automation.save", obj["api_name"], rule_id, f"Automation {rule['name']} ({rule['status']})")
                conn.commit()
                return 200, {"ok": True, "automation": rule}, None
            if method == "DELETE":
                platform.delete_automation(conn, obj, rule_id)
                conn.commit()
                return 200, {"ok": True}, None
        match = re.fullmatch(r"/api/setup/objects/([^/]+)/sharing-rules", path)
        if match:
            api_name = unquote(match.group(1))
            if method == "GET":
                return 200, self._setup_sharing_rules(conn, user, api_name), None
            if method == "POST":
                return 201, self._setup_create_sharing_rule(conn, user, api_name, body), None
        match = re.fullmatch(r"/api/setup/objects/([^/]+)/sharing-rules/([^/]+)", path)
        if match and method == "DELETE":
            obj = self._object_for_user(conn, user, unquote(match.group(1)), allow_archived=True)
            conn.execute("DELETE FROM sharing_rules WHERE id = ? AND object_id = ?", (unquote(match.group(2)), obj["id"]))
            conn.commit()
            return 200, {"ok": True}, None
        match = re.fullmatch(r"/api/setup/objects/([^/]+)/history", path)
        if match and method == "GET":
            return 200, self._setup_object_history(conn, user, unquote(match.group(1))), None
        if method == "GET" and path == "/api/setup/meta":
            return 200, self._setup_meta(conn, user), None

        # Users and members
        if path == "/api/setup/users":
            if method == "GET":
                return 200, self._setup_users(conn, user), None
            if method == "POST":
                return 201, self._setup_create_user(conn, user, body), None
        match = re.fullmatch(r"/api/setup/users/([^/]+)/permission-sets", path)
        if match and method == "PUT":
            return 200, self._setup_update_user_permission_sets(conn, user, unquote(match.group(1)), body), None
        match = re.fullmatch(r"/api/setup/users/([^/]+)/reset-password", path)
        if match and method == "POST":
            return 200, self._setup_reset_user_password(conn, user, unquote(match.group(1)), body), None
        match = re.fullmatch(r"/api/setup/users/([^/]+)", path)
        if match and method == "PATCH":
            return 200, self._setup_update_user(conn, user, unquote(match.group(1)), body), None
        if path == "/api/setup/tenant/members" and method == "POST":
            member = tenants.add_member(conn, user, user["org_id"], body)
            return 201, {"ok": True, "member": member}, None
        match = re.fullmatch(r"/api/setup/tenant/members/([^/]+)", path)
        if match and method == "PUT":
            member = tenants.update_member(conn, user, user["org_id"], unquote(match.group(1)), body)
            return 200, {"ok": True, "member": member}, None

        # Security subjects
        if method == "GET" and path == "/api/setup/security":
            return 200, self._setup_security(conn, user), None
        if path == "/api/setup/profiles":
            if method == "GET":
                return 200, admin.profiles_payload(conn, user), None
            if method == "POST":
                subject = admin.create_subject(conn, user, security.SUBJECT_PROFILE, body)
                conn.commit()
                return 201, {"ok": True, "subject": subject}, None
        if path == "/api/setup/permission-sets":
            if method == "GET":
                return 200, admin.permission_sets_payload(conn, user), None
            if method == "POST":
                subject = admin.create_subject(conn, user, security.SUBJECT_PERMISSION_SET, body)
                conn.commit()
                return 201, {"ok": True, "subject": subject}, None
        match = re.fullmatch(r"/api/setup/(profiles|permission-sets)/([^/]+)/clone", path)
        if match and method == "POST":
            subject_type = security.SUBJECT_PROFILE if match.group(1) == "profiles" else security.SUBJECT_PERMISSION_SET
            subject = admin.create_subject(conn, user, subject_type, body, clone_from=unquote(match.group(2)))
            conn.commit()
            return 201, {"ok": True, "subject": subject}, None
        match = re.fullmatch(r"/api/setup/(profiles|permission-sets)/([^/]+)", path)
        if match and method == "PUT":
            subject_type = security.SUBJECT_PROFILE if match.group(1) == "profiles" else security.SUBJECT_PERMISSION_SET
            subject = admin.update_subject(conn, user, subject_type, unquote(match.group(2)), body)
            conn.commit()
            return 200, {"ok": True, "subject": subject}, None
        if match and method == "DELETE":
            subject_type = security.SUBJECT_PROFILE if match.group(1) == "profiles" else security.SUBJECT_PERMISSION_SET
            result = admin.delete_subject(conn, user, subject_type, unquote(match.group(2)))
            conn.commit()
            return 200, result, None
        if method == "GET" and path == "/api/setup/effective-permissions":
            return 200, self._effective_permissions(conn, user, query), None
        if method == "GET" and path == "/api/setup/login-history":
            limit = _int((query.get("limit") or [100])[0], 100, 1, 500)
            return 200, admin.login_history_payload(conn, user, limit), None
        if method == "GET" and path == "/api/setup/security-settings":
            return 200, admin.security_settings_payload(), None
        if method == "POST" and path == "/api/setup/security/test-email":
            result = admin.send_test_email(conn, user)
            conn.commit()
            return 200, result, None

        # Roles, relationships, and sharing
        if path == "/api/setup/roles":
            if method == "GET":
                return 200, admin.roles_payload(conn, user), None
            if method == "POST":
                role = admin.create_role(conn, user, body)
                conn.commit()
                return 201, {"ok": True, "role": role}, None
        match = re.fullmatch(r"/api/setup/roles/([^/]+)", path)
        if match:
            role_id = unquote(match.group(1))
            if method == "PUT":
                role = admin.update_role(conn, user, role_id, body)
                conn.commit()
                return 200, {"ok": True, "role": role}, None
            if method == "DELETE":
                result = admin.delete_role(conn, user, role_id)
                conn.commit()
                return 200, result, None
        if path == "/api/setup/relationships":
            if method == "GET":
                return 200, admin.list_relationships(conn, user), None
            if method == "POST":
                result = admin.create_relationship(conn, user, body)
                conn.commit()
                return 201, result, None
        match = re.fullmatch(r"/api/setup/security/([^/]+)/([^/]+)/objects", path)
        if match and method == "PUT":
            return 200, self._setup_save_object_permissions(conn, user, match.group(1), unquote(match.group(2)), body), None
        match = re.fullmatch(r"/api/setup/security/([^/]+)/([^/]+)/fields", path)
        if match and method == "PUT":
            return 200, self._setup_save_field_permissions(conn, user, match.group(1), unquote(match.group(2)), body), None
        match = re.fullmatch(r"/api/setup/security/([^/]+)/([^/]+)", path)
        if match and method == "GET":
            return 200, self._setup_security_detail(conn, user, match.group(1), unquote(match.group(2))), None

        # Apps
        if path == "/api/setup/apps":
            if method == "GET":
                rows = conn.execute("SELECT * FROM apps WHERE org_id = ? ORDER BY sort_order, label", (user["org_id"],)).fetchall()
                return 200, {"apps": [platform.serialize_app(conn, row, include_config=True) for row in rows]}, None
            if method == "POST":
                app = platform.create_app(conn, user, self._require_dict(body))
                conn.commit()
                return 201, {"ok": True, "app": app}, None
        match = re.fullmatch(r"/api/setup/apps/([^/]+)/(publish|archive|clone|activate)", path)
        if match and method == "POST":
            app_id, action = unquote(match.group(1)), match.group(2)
            if action == "clone":
                app = platform.clone_app(conn, user, app_id, body)
                conn.commit()
                return 201, {"ok": True, "app": app}, None
            app = platform.app_action(conn, user, app_id, action)
            conn.commit()
            return 200, {"ok": True, "app": app}, None
        match = re.fullmatch(r"/api/setup/apps/([^/]+)", path)
        if match and method == "PUT":
            app = platform.update_app(conn, user, unquote(match.group(1)), self._require_dict(body))
            conn.commit()
            return 200, {"ok": True, "app": app}, None

        # Data exchange
        if method == "GET" and path == "/api/setup/data/capabilities":
            api_name = (query.get("object") or [""])[0]
            return 200, {"capabilities": exchange.object_capabilities(conn, user, api_name)}, None
        if method == "GET" and path == "/api/setup/import-jobs":
            return 200, {"jobs": exchange.import_jobs_for(conn, user["org_id"])}, None
        if method == "GET" and path == "/api/setup/packages":
            return 200, {"packages": exchange.metadata_history(conn, user["org_id"])}, None
        if method == "POST" and path == "/api/setup/packages/export":
            result = exchange.export_metadata(conn, user, body)
            conn.commit()
            return 200, result, None
        if method in ("POST",) and path in ("/api/setup/packages/apply", "/api/setup/packages/validate"):
            payload = self._require_dict(body)
            if path.endswith("/validate"):
                payload = {**payload, "dry_run": True}
            result = exchange.apply_metadata(conn, user, payload)
            conn.commit()
            return 200, result, None
        if method == "GET" and path == "/api/setup/audit":
            return 200, {"events": audit.list_audit(conn, user["org_id"], _int((query.get("limit") or [100])[0], 100))}, None
        if method == "GET" and path == "/api/setup/automation-runs":
            return 200, {"runs": platform.automation_runs(conn, user["org_id"])}, None
        if method == "GET" and path == "/api/setup/jobs":
            return 200, {"jobs": business.list_jobs(conn, user["org_id"])}, None
        if method == "POST" and path == "/api/setup/jobs/run":
            results = business.process_jobs(conn, _int((body or {}).get("limit") if isinstance(body, dict) else 20, 20))
            conn.commit()
            return 200, {"ok": True, "results": results, "jobs": business.list_jobs(conn, user["org_id"])}, None
        if method == "GET" and path == "/api/setup/marketing-config":
            cfg = business.marketing_config(conn, user)
            conn.commit()
            return 200, cfg, None
        if method == "GET" and path == "/api/setup/apps-meta":
            return 200, self._setup_meta(conn, user), None
        return None

    def _setup_overview(self, conn, user):
        org_id = user["org_id"]
        def count(sql, params=(org_id,)):
            return conn.execute(sql, params).fetchone()["n"]
        counts = {
            "objects": count("SELECT COUNT(*) AS n FROM objects WHERE org_id = ? AND archived_at IS NULL"),
            "custom_objects": count("SELECT COUNT(*) AS n FROM objects WHERE org_id = ? AND kind = 'custom' AND archived_at IS NULL"),
            "fields": count("SELECT COUNT(*) AS n FROM fields f JOIN objects o ON o.id = f.object_id WHERE o.org_id = ?"),
            "records": count("SELECT COUNT(*) AS n FROM records r JOIN objects o ON o.id = r.object_id WHERE o.org_id = ?"),
            "users": count("SELECT COUNT(*) AS n FROM tenant_memberships WHERE org_id = ? AND active = 1"),
            "profiles": count("SELECT COUNT(*) AS n FROM profiles WHERE org_id = ?"),
            "permission_sets": count("SELECT COUNT(*) AS n FROM permission_sets WHERE org_id = ?"),
            "apps": count("SELECT COUNT(*) AS n FROM apps WHERE org_id = ? AND status != 'archived'"),
            "layouts": count("SELECT COUNT(*) AS n FROM layouts WHERE org_id = ?"),
            "validation_rules": count("SELECT COUNT(*) AS n FROM validation_rules WHERE org_id = ?"),
            "automations": count("SELECT COUNT(*) AS n FROM automation_rules WHERE org_id = ?"),
            "jobs_queued": count("SELECT COUNT(*) AS n FROM jobs WHERE org_id = ? AND status = 'queued'"),
        }
        org = tenants.get_tenant(conn, org_id)
        return {"counts": counts, "org": tenants.serialize_tenant(org) if org else {"id": org_id, "name": "Tenant"}}

    def _setup_objects(self, conn, user, query=None):
        include_archived = bool((query or {}).get("include_archived"))
        sql = "SELECT * FROM objects WHERE org_id = ?"
        if not include_archived:
            sql += " AND archived_at IS NULL"
        sql += " ORDER BY sort_order, label"
        rows = conn.execute(sql, (user["org_id"],)).fetchall()
        objects = []
        for obj in rows:
            fields = meta.get_fields(conn, obj["id"])
            record_count = conn.execute("SELECT COUNT(*) AS n FROM records WHERE object_id = ?", (obj["id"],)).fetchone()["n"]
            item = meta.serialize_object(obj, [meta.serialize_field(field) for field in fields], None, record_count)
            item["layout_count"] = conn.execute("SELECT COUNT(*) AS n FROM layouts WHERE object_id = ?", (obj["id"],)).fetchone()["n"]
            item["record_type_count"] = conn.execute("SELECT COUNT(*) AS n FROM record_types WHERE object_id = ?", (obj["id"],)).fetchone()["n"]
            objects.append(item)
        targets = [{"api_name": obj["api_name"], "label": obj["label"], "kind": obj["kind"],
                    "archived": bool(obj["archived_at"])} for obj in rows]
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
        if meta.get_object_by_api(conn, api_name, user["org_id"]):
            raise ApiError(400, f"An object with API name {api_name} already exists.")
        description = self._clean_text(body, "description", "Description", 1000, required=False)
        owd = str(body.get("owd") or "private")
        if owd not in meta.OWD_VALUES:
            raise ApiError(400, "Record access must be private, read, or edit.")
        hierarchy = body.get("grant_hierarchy", True)
        if not isinstance(hierarchy, bool):
            raise ApiError(400, "Grant access using hierarchies must be true or false.")
        name_type = str(body.get("name_field_type") or "text")
        if name_type not in ("text", "autonumber"):
            raise ApiError(400, "Name field must be text or autonumber.")
        auto_format = str(body.get("auto_number_format") or "").strip()
        if name_type == "autonumber":
            auto_format = auto_format or "REC-{0000}"
            if not re.search(r"\{0+\}", auto_format) or len(auto_format) > 40:
                raise ApiError(400, "Auto-number format needs a {0000} counter, for example AMC-{0000}.")
        obj = meta.create_object_definition(
            conn, user["org_id"], label=label, plural_label=plural, api_name=api_name,
            kind="custom", description=description, owd=owd, grant_hierarchy=hierarchy,
            is_system=False, name_field_type=name_type, auto_number_format=auto_format,
        )
        audit.log_event(conn, user["org_id"], user["id"], "object.create", api_name, obj["id"], f"Created object {label}")
        conn.commit()
        fields = [meta.serialize_field(field) for field in meta.get_fields(conn, obj["id"])]
        return {
            "ok": True,
            "object": meta.serialize_object(obj, fields, security.full_object_grant(), 0),
            "layout": platform.effective_layout(conn, obj),
        }

    def _setup_update_object(self, conn, user, api_name, body):
        obj = self._object_for_user(conn, user, api_name, allow_archived=True)
        body = self._require_dict(body)
        label = self._clean_text(body, "label", "Label", 80, required=False) or obj["label"]
        plural = self._clean_text(body, "plural_label", "Plural label", 80, required=False) or obj["plural_label"]
        description = self._clean_text(body, "description", "Description", 1000, required=False) if "description" in body else obj["description"]
        owd = str(body.get("owd") or obj["owd"])
        if owd not in meta.OWD_VALUES:
            raise ApiError(400, "Record access must be private, read, or edit.")
        hierarchy = body.get("grant_hierarchy", bool(obj["grant_hierarchy"]))
        if not isinstance(hierarchy, bool):
            raise ApiError(400, "Grant access using hierarchies must be true or false.")
        conn.execute(
            "UPDATE objects SET label = ?, plural_label = ?, description = ?, owd = ?, grant_hierarchy = ? WHERE id = ?",
            (label, plural, description, owd, 1 if hierarchy else 0, obj["id"]),
        )
        conn.execute("UPDATE app_tabs SET label = ? WHERE object_id = ?", (plural, obj["id"]))
        audit.log_event(conn, user["org_id"], user["id"], "object.update", obj["api_name"], obj["id"], f"Updated object {label}")
        conn.commit()
        return {"ok": True, "object": meta.serialize_object(meta.get_object_by_id(conn, obj["id"]), [meta.serialize_field(f) for f in meta.get_fields(conn, obj["id"])])}

    def _setup_archive_object(self, conn, user, api_name, archive):
        obj = self._object_for_user(conn, user, api_name, allow_archived=True)
        if archive:
            if obj["kind"] == "standard" or obj["is_system"]:
                raise ApiError(400, "Standard objects are protected system definitions and cannot be archived.")
            if obj["archived_at"]:
                return 200, {"ok": True, "archived": True, "dependencies": []}, None
            deps = []
            for field in conn.execute(
                """SELECT f.api_name AS field_api, o.api_name AS object_api, o.label AS object_label
                   FROM fields f JOIN objects o ON o.id = f.object_id
                   WHERE f.reference_to = ? AND o.org_id = ? AND o.id != ? AND o.archived_at IS NULL""",
                (obj["api_name"], user["org_id"], obj["id"]),
            ).fetchall():
                deps.append(f"{deps and '' or ''}{field['object_api']}.{field['field_api']}")
            if deps:
                raise ApiError(400, f"Cannot archive {obj['label']} while these fields reference it: {', '.join(deps)}.")
            conn.execute("UPDATE objects SET archived_at = ? WHERE id = ?", (now_iso(), obj["id"]))
            action = "object.archive"
        else:
            conn.execute("UPDATE objects SET archived_at = NULL WHERE id = ?", (obj["id"],))
            action = "object.restore"
        tabs = [row["app_id"] for row in conn.execute("SELECT app_id FROM app_tabs WHERE object_id = ?", (obj["id"],)).fetchall()]
        audit.log_event(conn, user["org_id"], user["id"], action, obj["api_name"], obj["id"],
                        ("Archived " if archive else "Restored ") + obj["label"])
        conn.commit()
        return 200, {"ok": True, "archived": bool(archive), "dependencies": [], "affected_apps": tabs}, None

    def _setup_object_history(self, conn, user, api_name):
        obj = self._object_for_user(conn, user, api_name, allow_archived=True)
        events = [event for event in audit.list_audit(conn, user["org_id"], 500)
                  if event["entity_type"] == api_name or event["entity_id"] in (obj["id"],) or event["entity_id"].startswith(obj["id"])]
        runs = [run for run in platform.automation_runs(conn, user["org_id"], 200) if run["object_api"] == api_name]
        history = conn.execute(
            """SELECT h.*, u.name AS actor_name FROM field_history h LEFT JOIN users u ON u.id = h.actor_id
               WHERE h.org_id = ? AND h.object_id = ? ORDER BY h.created_at DESC, h.rowid DESC LIMIT 100""",
            (user["org_id"], obj["id"]),
        ).fetchall()
        return {
            "object_api": api_name,
            "audit": events[:100],
            "automation_runs": runs[:100],
            "field_history": [{"id": h["id"], "record_id": h["record_id"], "field_api": h["field_api"],
                               "old_value": _parse_json_value(h["old_value"]), "new_value": _parse_json_value(h["new_value"]),
                               "actor_name": h["actor_name"] or "Unknown", "created_at": h["created_at"]} for h in history],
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
        if conn.execute("SELECT 1 FROM fields WHERE object_id = ? AND api_name = ?", (obj["id"], api_name)).fetchone():
            raise ApiError(400, f"A field with API name {api_name} already exists on {obj['label']}.")
        required = body.get("required", False)
        unique_flag = body.get("unique", False)
        if not isinstance(required, bool) or not isinstance(unique_flag, bool):
            raise ApiError(400, "Required and unique must be true or false.")
        if unique_flag and ftype in meta.UNIQUE_BLOCKED_TYPES:
            raise ApiError(400, f"{meta.FIELD_TYPES[ftype]} fields cannot be marked unique.")
        if ftype in meta.READONLY_TYPES:
            required = False
            unique_flag = False

        picklist_values = None
        reference_to = None
        formula = None
        precision = None
        scale = None
        auto_format = None
        controlling_field = None
        delete_rule = "restrict"
        reference_cardinality = "many_to_one"
        readonly = bool(body.get("readonly", False))

        if ftype in ("picklist", "multipicklist"):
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
            if body.get("controlling_field"):
                controlling_field = str(body.get("controlling_field")).strip()
                parent = meta.get_object_field(conn, obj["id"], controlling_field)
                if not parent or parent["type"] not in ("picklist", "checkbox"):
                    raise ApiError(400, "A dependent picklist needs a picklist or checkbox controlling field on the same object.")
        elif ftype in meta.LOOKUP_TYPES:
            reference_to = str(body.get("reference_to") or "").strip()
            if reference_to == meta.USER_TARGET:
                pass
            else:
                target = meta.get_object_by_api(conn, reference_to, user["org_id"])
                if not target:
                    raise ApiError(400, "Choose a valid lookup target object in this tenant.")
                if target["id"] == obj["id"]:
                    raise ApiError(400, "A relationship cannot reference its own object in this version.")
            if ftype in ("master_detail", "one_to_one"):
                delete_rule = str(body.get("delete_rule") or ("cascade" if ftype == "master_detail" else "restrict"))
                if delete_rule not in ("restrict", "cascade", "set_null"):
                    raise ApiError(400, "Delete rule must be restrict, cascade, or set_null.")
                if ftype == "master_detail" and delete_rule == "set_null":
                    raise ApiError(400, "Master-detail relationships cannot use set_null; the child would have no parent.")
                required = True
            reference_cardinality = "one_to_one" if ftype == "one_to_one" else "many_to_one"
        elif ftype == "formula":
            formula = str(body.get("formula") or "").strip()
            existing_apis = {f["api_name"] for f in meta.get_fields(conn, obj["id"])}
            try:
                formulas.validate_formula(formula, existing_apis)
            except formulas.FormulaError as exc:
                raise ApiError(400, str(exc) if str(exc).endswith(".") else str(exc) + ".")
        elif ftype == "autonumber":
            auto_format = str(body.get("auto_format") or "REC-{0000}").strip()
            if not re.search(r"\{0+\}", auto_format):
                raise ApiError(400, "Auto-number format needs a counter like {0000}.")
        elif ftype in ("decimal", "currency", "percent", "number", "integer"):
            precision = body.get("precision")
            scale = body.get("scale")
            if ftype in ("decimal", "currency", "percent"):
                try:
                    scale = int(scale) if scale is not None else (2 if ftype in ("decimal", "currency") else 2)
                    precision = int(precision) if precision is not None else 18
                except (TypeError, ValueError):
                    raise ApiError(400, "Precision and scale must be whole numbers.")
                if not (0 <= scale <= 10) or not (1 <= precision <= 38) or scale > precision:
                    raise ApiError(400, "Precision must be 1-38 and scale 0-10 with scale no larger than precision.")
        elif ftype in ("text", "textarea", "email", "phone", "url", "checkbox", "date", "datetime"):
            pass

        default_value = body.get("default_value")
        if default_value is not None and not isinstance(default_value, (str, int, float, bool)):
            raise ApiError(400, "Default value must be a simple value.")
        if default_value is not None:
            default_value = str(default_value)

        field = meta.create_field_definition(
            conn, obj["id"], label=label, api_name=api_name, ftype=ftype,
            required=required, unique_flag=unique_flag, reference_to=reference_to,
            picklist_values=picklist_values, default_value=default_value, precision=precision, scale=scale,
            formula=formula, auto_format=auto_format, controlling_field=controlling_field,
            delete_rule=delete_rule, reference_cardinality=reference_cardinality,
            description=self._clean_text(body, "description", "Description", 500, required=False),
            readonly=readonly, layout_object=obj,
        )
        audit.log_event(conn, user["org_id"], user["id"], "field.create", obj["api_name"], field["id"],
                        f"Added field {api_name} ({ftype}) to {obj['label']}")
        conn.commit()
        return {"ok": True, "field": meta.serialize_field(field)}

    def _setup_update_field(self, conn, user, object_api, field_id, body):
        obj = self._object_for_user(conn, user, object_api, allow_archived=True)
        field = conn.execute("SELECT * FROM fields WHERE id = ? AND object_id = ?", (field_id, obj["id"])).fetchone()
        if not field:
            raise ApiError(404, "Field not found.")
        if field["is_system"]:
            raise ApiError(400, "System fields cannot be changed.")
        body = self._require_dict(body)
        ftype = field["type"]

        def flag(key, current):
            if key not in body:
                return bool(current)
            value = body.get(key)
            if not isinstance(value, bool):
                raise ApiError(400, f"{key} must be true or false.")
            return value

        label = self._clean_text(body, "label", "Label", 80) if "label" in body else field["label"]
        required = flag("required", field["required"])
        unique_flag = flag("unique", field["unique_flag"])
        readonly = flag("readonly", field["readonly"])
        if unique_flag and ftype in meta.UNIQUE_BLOCKED_TYPES:
            raise ApiError(400, f"{meta.FIELD_TYPES[ftype]} fields cannot be marked unique.")
        if ftype in meta.READONLY_TYPES:
            required = False
            unique_flag = False

        picklist_json = field["picklist_values"]
        if ftype in ("picklist", "multipicklist") and "picklist_values" in body:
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
            picklist_json = json.dumps(clean_values, ensure_ascii=False)

        formula = field["formula"]
        if ftype == "formula" and "formula" in body:
            formula = str(body.get("formula") or "").strip()
            try:
                formulas.validate_formula(formula, {f["api_name"] for f in meta.get_fields(conn, obj["id"])})
            except formulas.FormulaError as exc:
                raise ApiError(400, str(exc) if str(exc).endswith(".") else str(exc) + ".")
        auto_format = field["auto_format"]
        if ftype == "autonumber" and "auto_format" in body:
            auto_format = str(body.get("auto_format") or "REC-{0000}").strip()
            if not re.search(r"\{0+\}", auto_format):
                raise ApiError(400, "Auto-number format needs a counter like {0000}.")

        delete_rule = field["delete_rule"]
        if ftype in meta.LOOKUP_TYPES and "delete_rule" in body:
            delete_rule = str(body.get("delete_rule") or "restrict")
            if delete_rule not in ("restrict", "cascade", "set_null"):
                raise ApiError(400, "Delete rule must be restrict, cascade, or set_null.")
            if ftype == "master_detail" and delete_rule == "set_null":
                raise ApiError(400, "Master-detail relationships cannot use set_null; the child would have no parent.")

        default_value = field["default_value"]
        if "default_value" in body:
            supplied = body.get("default_value")
            if supplied is None or supplied == "":
                default_value = None
            elif isinstance(supplied, (str, int, float, bool)):
                default_value = str(supplied)
            else:
                raise ApiError(400, "Default value must be a simple value.")
        description = self._clean_text(body, "description", "Description", 500, required=False) if "description" in body else field["description"]
        conn.execute(
            """UPDATE fields SET label = ?, required = ?, unique_flag = ?, readonly = ?, default_value = ?,
                                  picklist_values = ?, formula = ?, auto_format = ?, delete_rule = ?, description = ?
               WHERE id = ?""",
            (label, 1 if required else 0, 1 if unique_flag else 0, 1 if readonly else 0, default_value,
             picklist_json, formula, auto_format, delete_rule, description, field_id),
        )
        audit.log_event(conn, user["org_id"], user["id"], "field.update", obj["api_name"], field_id,
                        f"Updated field {field['api_name']} on {obj['label']}")
        conn.commit()
        updated = conn.execute("SELECT * FROM fields WHERE id = ?", (field_id,)).fetchone()
        return {"ok": True, "field": meta.serialize_field(updated)}

    def _setup_delete_field(self, conn, user, object_api, field_id):
        obj = self._object_for_user(conn, user, object_api, allow_archived=True)
        field = conn.execute("SELECT * FROM fields WHERE id = ? AND object_id = ?", (field_id, obj["id"])).fetchone()
        if not field:
            raise ApiError(404, "Field not found.")
        if field["is_system"]:
            raise ApiError(400, "System fields cannot be deleted.")
        conn.execute("DELETE FROM fields WHERE id = ?", (field_id,))
        platform.remove_field_from_layouts(conn, obj["id"], field["api_name"])
        audit.log_event(conn, user["org_id"], user["id"], "field.delete", obj["api_name"], field_id,
                        f"Deleted field {field['api_name']} from {obj['label']}")
        conn.commit()
        return {"ok": True, "deleted": field_id}

    def _setup_delete_object(self, conn, user, api_name):
        obj = self._object_for_user(conn, user, api_name, allow_archived=True)
        if obj["kind"] != "custom" or obj["is_system"]:
            raise ApiError(400, "Standard objects are protected system definitions and cannot be deleted.")
        record_count = conn.execute("SELECT COUNT(*) AS n FROM records WHERE object_id = ?", (obj["id"],)).fetchone()["n"]
        if record_count:
            raise ApiError(400, f"Delete all {record_count} records before deleting this object.")
        deps = conn.execute(
            """SELECT f.api_name AS field_api, o.api_name AS object_api FROM fields f JOIN objects o ON o.id = f.object_id
               WHERE f.reference_to = ? AND o.org_id = ? AND o.id != ?""",
            (obj["api_name"], user["org_id"], obj["id"]),
        ).fetchall()
        if deps:
            raise ApiError(400, "Remove these relationships before deleting this object: "
                            + ", ".join(f"{d['object_api']}.{d['field_api']}" for d in deps) + ".")
        label = obj["label"]
        conn.execute("DELETE FROM objects WHERE id = ?", (obj["id"],))
        audit.log_event(conn, user["org_id"], user["id"], "object.delete", obj["api_name"], obj["id"],
                        f"Deleted object {label}")
        conn.commit()
        return {"ok": True, "deleted": obj["api_name"]}

    # ------------------------------------------------------------- layout setup
    def _setup_layouts(self, conn, user, api_name):
        obj = self._object_for_user(conn, user, api_name, allow_archived=True)
        return {
            "object": {"id": obj["id"], "api_name": obj["api_name"], "label": obj["label"]},
            "layouts": [platform.serialize_layout(conn, row, obj) for row in platform.list_layouts(conn, obj)],
            "assignments": platform.list_layout_assignments(conn, obj),
            "record_types": platform.list_record_types(conn, obj, include_inactive=True),
            "profiles": [{"id": p["id"], "name": p["name"]} for p in conn.execute(
                "SELECT id, name FROM profiles WHERE org_id = ? ORDER BY is_admin, name", (user["org_id"],)).fetchall()],
            "fields": [meta.serialize_field(f) for f in meta.get_fields(conn, obj["id"])],
        }

    def _setup_create_layout(self, conn, user, api_name, body):
        obj = self._object_for_user(conn, user, api_name)
        body = self._require_dict(body)
        layout = platform.create_layout(conn, obj, body, clone_from=body.get("clone_from"))
        audit.log_event(conn, user["org_id"], user["id"], "layout.create", obj["api_name"], layout["id"], f"Created layout {layout['name']}")
        conn.commit()
        return {"ok": True, "layout": layout}

    def _setup_update_layout(self, conn, user, api_name, layout_id, body):
        obj = self._object_for_user(conn, user, api_name)
        layout = platform.update_layout(conn, obj, layout_id, self._require_dict(body))
        audit.log_event(conn, user["org_id"], user["id"], "layout.update", obj["api_name"], layout_id, f"Updated layout {layout['name']}")
        conn.commit()
        return {"ok": True, "layout": layout}

    def _setup_assign_layout(self, conn, user, api_name, layout_id, body):
        obj = self._object_for_user(conn, user, api_name)
        body = dict(self._require_dict(body))
        body["layout_id"] = layout_id
        platform.assign_layout(conn, obj, body)
        audit.log_event(conn, user["org_id"], user["id"], "layout.assign", obj["api_name"], layout_id,
                        f"Assigned layout {layout_id} to profile {body.get('profile_id') or 'any'} / record type {body.get('record_type_id') or 'any'}")
        conn.commit()
        return {"ok": True, "assignments": platform.list_layout_assignments(conn, obj)}

    def _setup_delete_layout(self, conn, user, api_name, layout_id):
        obj = self._object_for_user(conn, user, api_name, allow_archived=True)
        layout = conn.execute("SELECT * FROM layouts WHERE id = ? AND object_id = ?", (layout_id, obj["id"])).fetchone()
        if not layout:
            raise ApiError(404, "Layout not found.")
        result = platform.delete_layout(conn, obj, layout_id)
        audit.log_event(conn, user["org_id"], user["id"], "layout.delete", obj["api_name"], layout_id,
                        f"Deleted layout {layout['name']}")
        conn.commit()
        return result

    def _setup_create_record_type(self, conn, user, api_name, body):
        obj = self._object_for_user(conn, user, api_name)
        rt = platform.create_record_type(conn, obj, self._require_dict(body))
        audit.log_event(conn, user["org_id"], user["id"], "record_type.create", obj["api_name"], rt["id"], f"Created record type {rt['label']}")
        conn.commit()
        return {"ok": True, "record_type": rt}

    def _setup_update_record_type(self, conn, user, api_name, rt_id, body):
        obj = self._object_for_user(conn, user, api_name)
        rt = platform.update_record_type(conn, obj, rt_id, self._require_dict(body))
        audit.log_event(conn, user["org_id"], user["id"], "record_type.update", obj["api_name"], rt_id, f"Updated record type {rt['label']}")
        conn.commit()
        return {"ok": True, "record_type": rt}

    # ------------------------------------------------------------ sharing rules
    def _setup_sharing_rules(self, conn, user, api_name):
        obj = self._object_for_user(conn, user, api_name, allow_archived=True)
        rows = conn.execute(
            """SELECT sr.*, r.name AS role_name, u.name AS user_name FROM sharing_rules sr
               LEFT JOIN roles r ON r.id = sr.shared_to_role_id LEFT JOIN users u ON u.id = sr.shared_to_user_id
               WHERE sr.object_id = ? ORDER BY sr.name""",
            (obj["id"],),
        ).fetchall()
        return {"object_api": api_name, "rules": [{
            "id": row["id"], "name": row["name"], "rule_type": row["rule_type"], "criteria": row["criteria"],
            "shared_to_role_id": row["shared_to_role_id"], "shared_to_role_name": row["role_name"],
            "shared_to_user_id": row["shared_to_user_id"], "shared_to_user_name": row["user_name"],
            "include_subordinates": bool(row["include_subordinates"]) if "include_subordinates" in row.keys() else True,
            "access": row["access"], "active": bool(row["active"]), "created_at": row["created_at"],
        } for row in rows]}

    def _setup_create_sharing_rule(self, conn, user, api_name, body):
        obj = self._object_for_user(conn, user, api_name)
        body = self._require_dict(body)
        name = self._clean_text(body, "name", "Rule name", 80)
        rule_type = str(body.get("rule_type") or "").strip()
        if rule_type not in ("owner", "criteria"):
            raise ApiError(400, "Rule type must be owner or criteria.")
        access = str(body.get("access") or "read")
        if access not in ("read", "edit"):
            raise ApiError(400, "Access must be read or edit.")
        criteria = str(body.get("criteria") or "").strip()
        role_id = body.get("shared_to_role_id") or None
        user_id = body.get("shared_to_user_id") or None
        if role_id and not conn.execute("SELECT 1 FROM roles WHERE id = ? AND org_id = ?", (role_id, user["org_id"])).fetchone():
            raise ApiError(400, "Choose a role in this tenant.")
        if user_id and not conn.execute(
            "SELECT 1 FROM tenant_memberships WHERE user_id = ? AND org_id = ? AND active = 1", (user_id, user["org_id"])
        ).fetchone():
            raise ApiError(400, "Choose an active member of this tenant.")
        if not role_id and not user_id:
            raise ApiError(400, "Choose a role or a user to share with.")
        if rule_type == "owner":
            if not criteria or not conn.execute("SELECT 1 FROM roles WHERE id = ? AND org_id = ?", (criteria, user["org_id"])).fetchone():
                raise ApiError(400, "Owner-based rules need a source role in criteria.")
        else:
            fields_by_api = {f["api_name"] for f in meta.get_fields(conn, obj["id"])}
            try:
                formulas.validate_formula(criteria, fields_by_api)
            except formulas.FormulaError as exc:
                raise ApiError(400, str(exc) if str(exc).endswith(".") else str(exc) + ".")
        if conn.execute("SELECT 1 FROM sharing_rules WHERE object_id = ? AND lower(name) = lower(?)", (obj["id"], name)).fetchone():
            raise ApiError(400, f"A sharing rule named {name} already exists on {obj['label']}.")
        include_subordinates = body.get("include_subordinates", True)
        if not isinstance(include_subordinates, bool):
            raise ApiError(400, "include_subordinates must be true or false.")
        rule_id = meta.new_id("sr")
        conn.execute(
            """INSERT INTO sharing_rules (id, org_id, object_id, name, rule_type, criteria, shared_to_role_id,
                                          shared_to_user_id, access, active, include_subordinates, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (rule_id, user["org_id"], obj["id"], name, rule_type, criteria, role_id, user_id, access, 1,
             1 if include_subordinates else 0, now_iso()),
        )
        audit.log_event(conn, user["org_id"], user["id"], "sharing_rule.create", obj["api_name"], rule_id, f"Created sharing rule {name}")
        conn.commit()
        return {"ok": True, "rule": next(r for r in self._setup_sharing_rules(conn, user, api_name)["rules"] if r["id"] == rule_id)}

    # ----------------------------------------------------------- meta and users
    def _setup_meta(self, conn, user):
        org_id = user["org_id"]
        roles = [{"id": row["id"], "name": row["name"], "parent_id": row["parent_id"]}
                 for row in conn.execute("SELECT id, name, parent_id FROM roles WHERE org_id = ? ORDER BY rowid", (org_id,)).fetchall()]
        profiles = [{"id": row["id"], "name": row["name"], "description": row["description"], "is_admin": bool(row["is_admin"])}
                    for row in conn.execute("SELECT * FROM profiles WHERE org_id = ? ORDER BY is_admin, name", (org_id,)).fetchall()]
        permission_sets = [{"id": row["id"], "name": row["name"], "description": row["description"]}
                           for row in conn.execute("SELECT * FROM permission_sets WHERE org_id = ? ORDER BY name", (org_id,)).fetchall()]
        return {"roles": roles, "profiles": profiles, "permission_sets": permission_sets,
                "tenant": self._org(conn, org_id)}

    def _setup_users(self, conn, user):
        members = tenants.list_members(conn, user["org_id"])
        last_rows = conn.execute(
            """SELECT user_id, MAX(created_at) AS last_login_at FROM login_history
               WHERE org_id = ? AND success = 1 GROUP BY user_id""",
            (user["org_id"],),
        ).fetchall()
        last_logins = {r["user_id"]: r["last_login_at"] for r in last_rows}
        login_allowed = {
            r["id"]: bool(r["allow_login"]) if "allow_login" in r.keys() else True
            for r in conn.execute("SELECT id, allow_login FROM profiles WHERE org_id = ?", (user["org_id"],)).fetchall()
        }
        users = [{
            "id": m["user_id"], "membership_id": m["membership_id"], "name": m["name"], "email": m["email"],
            "title": m["title"], "active": m["active"], "role": {"id": m["role_id"], "name": m["role_name"]},
            "role_id": m["role_id"], "profile": {"id": m["profile_id"], "name": m["profile_name"], "is_admin": m["is_admin"]},
            "profile_id": m["profile_id"], "permission_sets": m["permission_sets"], "created_at": m["created_at"],
            "last_login_at": last_logins.get(m["user_id"]),
            "allow_login": login_allowed.get(m["profile_id"], True),
        } for m in members]
        return {"users": users}

    def _setup_create_user(self, conn, user, body):
        body = self._require_dict(body)
        name = self._clean_text(body, "name", "Name", 100)
        email = str(body.get("email") or "").strip().lower()
        if not EMAIL_RE.match(email):
            raise ApiError(400, "Enter a valid email address.")
        existing = conn.execute("SELECT id FROM users WHERE lower(email) = ?", (email,)).fetchone()
        if existing:
            if conn.execute("SELECT 1 FROM tenant_memberships WHERE user_id = ? AND org_id = ?", (existing["id"], user["org_id"])).fetchone():
                raise ApiError(400, "A user with this email already exists.")
        password = str(body.get("password") or "")
        if len(password) < 6:
            raise ApiError(400, "Password must be at least 6 characters.")
        role_id = str(body.get("role_id") or "")
        if not conn.execute("SELECT 1 FROM roles WHERE id = ? AND org_id = ?", (role_id, user["org_id"])).fetchone():
            raise ApiError(400, "Choose a valid role.")
        profile_id = str(body.get("profile_id") or "")
        profile_row = conn.execute(
            "SELECT allow_login FROM profiles WHERE id = ? AND org_id = ?", (profile_id, user["org_id"])
        ).fetchone()
        if not profile_row:
            raise ApiError(400, "Choose a valid profile.")
        if "allow_login" in profile_row.keys() and not bool(profile_row["allow_login"]):
            raise ApiError(400, "This profile does not allow sign-in. Choose a profile with login allowed.")
        ps_ids = body.get("permission_set_ids") or []
        if not isinstance(ps_ids, list):
            raise ApiError(400, "permission_set_ids must be a list.")
        ps_ids = sorted({str(item) for item in ps_ids})
        for ps_id in ps_ids:
            if not conn.execute("SELECT 1 FROM permission_sets WHERE id = ? AND org_id = ?", (ps_id, user["org_id"])).fetchone():
                raise ApiError(400, "One of the selected permission sets does not exist.")
        if existing:
            user_id = existing["id"]
            conn.execute("UPDATE users SET name = ?, password_hash = ?, active = 1 WHERE id = ?",
                         (name, hash_password(password), user_id))
            membership_id = meta.new_id("mem")
            conn.execute(
                """INSERT INTO tenant_memberships (id, user_id, org_id, profile_id, role_id, active, created_at)
                   VALUES (?, ?, ?, ?, ?, 1, ?)""",
                (membership_id, user_id, user["org_id"], profile_id, role_id, now_iso()),
            )
        else:
            user_id = meta.new_id("usr")
            conn.execute(
                """INSERT INTO users (id, org_id, name, email, password_hash, role_id, profile_id, active, created_at, title)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)""",
                (user_id, user["org_id"], name, email, hash_password(password), role_id, profile_id, now_iso(),
                 str(body.get("title") or "")),
            )
            membership_id = meta.new_id("mem")
            conn.execute(
                """INSERT INTO tenant_memberships (id, user_id, org_id, profile_id, role_id, active, created_at)
                   VALUES (?, ?, ?, ?, ?, 1, ?)""",
                (membership_id, user_id, user["org_id"], profile_id, role_id, now_iso()),
            )
        for ps_id in ps_ids:
            conn.execute(
                "INSERT OR IGNORE INTO membership_permission_sets (membership_id, permission_set_id) VALUES (?, ?)",
                (membership_id, ps_id),
            )
        audit.log_event(conn, user["org_id"], user["id"], "user.create", "User", user_id, f"Added user {name} ({email})")
        conn.commit()
        return {"ok": True, "user": self._serialize_user(conn, security.load_user(conn, user_id, user["org_id"]))}

    def _membership_for_user(self, conn, org_id, target_user_id):
        return conn.execute(
            "SELECT * FROM tenant_memberships WHERE user_id = ? AND org_id = ?", (target_user_id, org_id)
        ).fetchone()

    def _setup_update_user_permission_sets(self, conn, user, target_id, body):
        body = self._require_dict(body)
        membership = self._membership_for_user(conn, user["org_id"], target_id)
        if not membership:
            raise ApiError(404, "User not found.")
        return self._setup_update_user(conn, user, target_id, {"permission_set_ids": body.get("permission_set_ids") or []})

    def _setup_update_user(self, conn, user, target_id, body):
        body = self._require_dict(body)
        membership = self._membership_for_user(conn, user["org_id"], target_id)
        if not membership:
            raise ApiError(404, "User not found.")
        payload = {}
        for key in ("profile_id", "role_id", "active", "permission_set_ids"):
            if key in body:
                payload[key] = body[key]
        if "name" in body or "title" in body:
            name = str(body.get("name") or "").strip()
            title = str(body.get("title") or "").strip()
            if name:
                if len(name) > 100:
                    raise ApiError(400, "Name must be 100 characters or fewer.")
                conn.execute("UPDATE users SET name = ? WHERE id = ?", (name, target_id))
            if "title" in body:
                conn.execute("UPDATE users SET title = ? WHERE id = ?", (title[:100], target_id))
        if payload:
            tenants.update_member(conn, user, user["org_id"], membership["id"], payload)
        audit.log_event(conn, user["org_id"], user["id"], "user.update", "User", target_id, "Updated user membership or access")
        conn.commit()
        target = security.load_user(conn, target_id, user["org_id"])
        return {"ok": True, "user": self._serialize_user(conn, target)}

    def _setup_reset_user_password(self, conn, user, target_id, body):
        membership = self._membership_for_user(conn, user["org_id"], target_id)
        if not membership:
            raise ApiError(404, "User not found.")
        body = body if isinstance(body, dict) else {}
        supplied = body.get("password")
        generated = not bool(supplied)
        password = str(supplied) if supplied else "gm-" + secrets.token_urlsafe(6)
        if len(password) < 6:
            raise ApiError(400, "Password must be at least 6 characters.")
        target = conn.execute("SELECT name FROM users WHERE id = ?", (target_id,)).fetchone()
        conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(password), target_id))
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (target_id,))
        audit.log_event(conn, user["org_id"], user["id"], "user.reset_password", "User", target_id,
                        f"Reset password for {target['name'] if target else target_id}")
        conn.commit()
        return {"ok": True, "temporary_password": password, "generated": generated}

    # ------------------------------------------------------- security subjects
    def _subject_or_404(self, conn, subject_type, subject_id, org_id=None):
        if subject_type not in security.SUBJECT_TYPES:
            raise ApiError(404, "Permission subject not found.")
        if subject_type == security.SUBJECT_PROFILE:
            row = conn.execute("SELECT id, org_id, name, description, is_admin FROM profiles WHERE id = ?", (subject_id,)).fetchone()
        else:
            row = conn.execute("SELECT id, org_id, name, description, 0 AS is_admin FROM permission_sets WHERE id = ?", (subject_id,)).fetchone()
        if not row or (org_id and row["org_id"] != org_id):
            raise ApiError(404, "Permission subject not found.")
        is_admin = bool(row["is_admin"])
        return {
            "id": row["id"], "org_id": row["org_id"], "name": row["name"], "description": row["description"],
            "kind": subject_type, "is_admin": is_admin, "read_only": is_admin,
        }

    def _setup_security(self, conn, user):
        subjects = self._setup_meta(conn, user)
        objects = [
            {
                "id": row["id"], "api_name": row["api_name"], "label": row["label"], "kind": row["kind"],
                "sort_order": row["sort_order"],
                "field_count": conn.execute("SELECT COUNT(*) AS n FROM fields WHERE object_id = ?", (row["id"],)).fetchone()["n"],
            }
            for row in conn.execute("SELECT * FROM objects WHERE org_id = ? AND archived_at IS NULL ORDER BY sort_order, label", (user["org_id"],)).fetchall()
        ]
        return {"profiles": subjects["profiles"], "permission_sets": subjects["permission_sets"], "objects": objects}

    def _setup_security_detail_for(self, conn, subject_type, subject_id, user_org_id):
        subject = self._subject_or_404(conn, subject_type, subject_id, user_org_id)
        read_only = subject["read_only"]
        objects_rows = conn.execute(
            "SELECT * FROM objects WHERE org_id = ? AND archived_at IS NULL ORDER BY sort_order, label", (user_org_id,)
        ).fetchall()
        saved_objects = {}
        if not read_only:
            for row in conn.execute(
                "SELECT * FROM object_permissions WHERE subject_type = ? AND subject_id = ?", (subject_type, subject_id)
            ).fetchall():
                saved_objects[row["object_id"]] = row
        objects = []
        for obj in objects_rows:
            if read_only:
                grant = security.full_object_grant()
            else:
                row = saved_objects.get(obj["id"])
                grant = security.normalize_object_grant(dict(row) if row else {})
            objects.append({"id": obj["id"], "api_name": obj["api_name"], "label": obj["label"], "kind": obj["kind"], **grant})
        field_rows = conn.execute(
            """SELECT f.*, o.api_name AS object_api, o.label AS object_label FROM fields f JOIN objects o ON o.id = f.object_id
               WHERE o.org_id = ? AND o.archived_at IS NULL ORDER BY o.sort_order, f.sort_order, f.label""",
            (user_org_id,),
        ).fetchall()
        saved_fields = {}
        if not read_only:
            for row in conn.execute(
                """SELECT fp.field_id, fp.can_read, fp.can_edit FROM field_permissions fp
                   JOIN fields f ON f.id = fp.field_id JOIN objects o ON o.id = f.object_id
                   WHERE fp.subject_type = ? AND fp.subject_id = ? AND o.org_id = ?""",
                (subject_type, subject_id, user_org_id),
            ).fetchall():
                saved_fields[row["field_id"]] = row
        fields = []
        for field in field_rows:
            if read_only:
                can_read, can_edit = True, True
            else:
                row = saved_fields.get(field["id"])
                can_edit = bool(row["can_edit"]) if row else False
                can_read = bool(row["can_read"]) if row else False
                can_read = can_read or can_edit
                if meta.field_readonly(field) or field["type"] in meta.READONLY_TYPES:
                    can_edit = False
            fields.append({
                "id": field["id"], "object_id": field["object_id"], "object_api": field["object_api"],
                "object_label": field["object_label"], "api_name": field["api_name"], "label": field["label"],
                "type": field["type"], "readonly": bool(meta.field_readonly(field) or field["type"] in meta.READONLY_TYPES),
                "can_read": can_read, "can_edit": can_edit,
            })
        return {"subject": subject, "objects": objects, "fields": fields}

    def _setup_security_detail(self, conn, user, subject_type, subject_id):
        return self._setup_security_detail_for(conn, subject_type, subject_id, user["org_id"])

    def _setup_create_subject(self, conn, user, subject_type, body, clone_from=None):
        body = self._require_dict(body)
        table = "profiles" if subject_type == security.SUBJECT_PROFILE else "permission_sets"
        name = self._clean_text(body, "name", "Name", 80)
        description = self._clean_text(body, "description", "Description", 500, required=False)
        if conn.execute(f"SELECT 1 FROM {table} WHERE org_id = ? AND lower(name) = lower(?)", (user["org_id"], name)).fetchone():
            raise ApiError(400, f"A {subject_type.replace('_', ' ')} named {name} already exists.")
        source = self._subject_or_404(conn, subject_type, clone_from, user["org_id"]) if clone_from else None
        new_id = meta.new_id("profile" if subject_type == security.SUBJECT_PROFILE else "ps")
        if subject_type == security.SUBJECT_PROFILE:
            conn.execute("INSERT INTO profiles (id, org_id, name, description, is_admin) VALUES (?, ?, ?, ?, 0)",
                         (new_id, user["org_id"], name, description or (f"Cloned from {source['name']}" if source else "")))
        else:
            conn.execute("INSERT INTO permission_sets (id, org_id, name, description) VALUES (?, ?, ?, ?)",
                         (new_id, user["org_id"], name, description or (f"Cloned from {source['name']}" if source else "")))
        if source:
            for row in conn.execute("SELECT * FROM object_permissions WHERE subject_type = ? AND subject_id = ?", (subject_type, clone_from)).fetchall():
                conn.execute(
                    """INSERT INTO object_permissions (subject_type, subject_id, object_id, can_create, can_read, can_edit, can_delete, view_all, modify_all)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (subject_type, new_id, row["object_id"], row["can_create"], row["can_read"], row["can_edit"],
                     row["can_delete"], row["view_all"], row["modify_all"]),
                )
            for row in conn.execute("SELECT * FROM field_permissions WHERE subject_type = ? AND subject_id = ?", (subject_type, clone_from)).fetchall():
                conn.execute(
                    "INSERT INTO field_permissions (subject_type, subject_id, field_id, can_read, can_edit) VALUES (?, ?, ?, ?, ?)",
                    (subject_type, new_id, row["field_id"], row["can_read"], row["can_edit"]),
                )
        audit.log_event(conn, user["org_id"], user["id"], f"{subject_type}.create", subject_type, new_id,
                        f"Created {subject_type.replace('_', ' ')} {name}" + (f" from {source['name']}" if source else ""))
        conn.commit()
        subject = self._subject_or_404(conn, subject_type, new_id, user["org_id"])
        subject.pop("org_id", None)
        return {"ok": True, "subject": subject}

    def _setup_update_subject(self, conn, user, subject_type, subject_id, body):
        body = self._require_dict(body)
        subject = self._subject_or_404(conn, subject_type, subject_id, user["org_id"])
        if subject["read_only"]:
            raise ApiError(400, "The System Administrator profile is locked and cannot be changed.")
        table = "profiles" if subject_type == security.SUBJECT_PROFILE else "permission_sets"
        name = self._clean_text(body, "name", "Name", 80, required=False) or subject["name"]
        description = self._clean_text(body, "description", "Description", 500, required=False) if "description" in body else subject["description"]
        clash = conn.execute(
            f"SELECT 1 FROM {table} WHERE org_id = ? AND lower(name) = lower(?) AND id != ?", (user["org_id"], name, subject_id)
        ).fetchone()
        if clash:
            raise ApiError(400, f"A {subject_type.replace('_', ' ')} named {name} already exists.")
        conn.execute(f"UPDATE {table} SET name = ?, description = ? WHERE id = ?", (name, description, subject_id))
        audit.log_event(conn, user["org_id"], user["id"], f"{subject_type}.update", subject_type, subject_id, f"Updated {name}")
        conn.commit()
        subject = self._subject_or_404(conn, subject_type, subject_id, user["org_id"])
        subject.pop("org_id", None)
        return {"ok": True, "subject": subject}

    def _setup_save_object_permissions(self, conn, user, subject_type, subject_id, body):
        body = self._require_dict(body)
        subject = self._subject_or_404(conn, subject_type, subject_id, user["org_id"])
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
            if not obj or obj["org_id"] != user["org_id"]:
                raise ApiError(400, "One of the selected objects does not exist.")
            seen[object_id] = security.normalize_object_grant(item)
        conn.execute("DELETE FROM object_permissions WHERE subject_type = ? AND subject_id = ?", (subject_type, subject_id))
        for object_id, grant in seen.items():
            if any(grant.values()):
                conn.execute(
                    """INSERT INTO object_permissions (subject_type, subject_id, object_id, can_create, can_read, can_edit, can_delete, view_all, modify_all)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (subject_type, subject_id, object_id, int(grant["can_create"]), int(grant["can_read"]),
                     int(grant["can_edit"]), int(grant["can_delete"]), int(grant["view_all"]), int(grant["modify_all"])),
                )
        audit.log_event(conn, user["org_id"], user["id"], f"{subject_type}.object_permissions", subject_type, subject_id,
                        f"Saved object permissions for {subject['name']}")
        conn.commit()
        return {"ok": True}

    def _setup_save_field_permissions(self, conn, user, subject_type, subject_id, body):
        body = self._require_dict(body)
        subject = self._subject_or_404(conn, subject_type, subject_id, user["org_id"])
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
                "SELECT f.id, f.type FROM fields f JOIN objects o ON o.id = f.object_id WHERE f.id = ? AND o.org_id = ?",
                (field_id, user["org_id"]),
            ).fetchone()
            if not field:
                raise ApiError(400, "One of the selected fields does not exist.")
            can_edit = bool(item.get("can_edit")) and field["type"] not in meta.READONLY_TYPES
            can_read = bool(item.get("can_read")) or can_edit
            seen[field_id] = {"can_read": can_read, "can_edit": can_edit}
        for field_id, grant in seen.items():
            if grant["can_read"]:
                conn.execute(
                    """INSERT INTO field_permissions (subject_type, subject_id, field_id, can_read, can_edit)
                       VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(subject_type, subject_id, field_id)
                       DO UPDATE SET can_read = excluded.can_read, can_edit = excluded.can_edit""",
                    (subject_type, subject_id, field_id, int(grant["can_read"]), int(grant["can_edit"])),
                )
            else:
                conn.execute(
                    "DELETE FROM field_permissions WHERE subject_type = ? AND subject_id = ? AND field_id = ?",
                    (subject_type, subject_id, field_id),
                )
        audit.log_event(conn, user["org_id"], user["id"], f"{subject_type}.field_permissions", subject_type, subject_id,
                        f"Saved field permissions for {subject['name']}")
        conn.commit()
        return {"ok": True}

    def _effective_permissions(self, conn, user, query):
        target_id = (query.get("user_id") or [""])[0] or user["id"]
        target = security.load_user(conn, target_id, user["org_id"])
        if not target:
            raise ApiError(404, "User is not a member of this tenant.")
        profile = conn.execute("SELECT id, name FROM profiles WHERE id = ?", (target["profile_id"],)).fetchone()
        ps_rows = conn.execute(
            """SELECT ps.id, ps.name FROM membership_permission_sets mps JOIN permission_sets ps ON ps.id = mps.permission_set_id
               WHERE mps.membership_id = ? ORDER BY ps.name""",
            (target["membership_id"],),
        ).fetchall()
        subjects = [(security.SUBJECT_PROFILE, target["profile_id"], "Profile: " + profile["name"])] + [
            (security.SUBJECT_PERMISSION_SET, row["id"], "Permission set: " + row["name"]) for row in ps_rows
        ]
        objects_rows = conn.execute(
            "SELECT * FROM objects WHERE org_id = ? AND archived_at IS NULL ORDER BY sort_order, label", (user["org_id"],)
        ).fetchall()
        objects = []
        for obj in objects_rows:
            effective = security.effective_object_permission(conn, target, obj)
            provenance = []
            if security.is_admin(target):
                provenance.append({"subject_type": "profile", "subject_id": target["profile_id"],
                                   "subject_name": "Profile: " + profile["name"], "all": True})
            for subject_type, subject_id, subject_name in subjects:
                row = conn.execute(
                    "SELECT * FROM object_permissions WHERE subject_type = ? AND subject_id = ? AND object_id = ?",
                    (subject_type, subject_id, obj["id"]),
                ).fetchone()
                if row and any(row[key] for key in security.PERM_KEYS):
                    provenance.append({"subject_type": subject_type, "subject_id": subject_id, "subject_name": subject_name,
                                       **{key: bool(row[key]) for key in security.PERM_KEYS}})
            obj_fields = meta.get_fields(conn, obj["id"])
            field_perms = security.effective_field_permissions(conn, target, obj, obj_fields, effective)
            fields = [{
                "field_id": field["id"], "api_name": field["api_name"], "label": field["label"],
                "type": field["type"], "can_read": bool(field_perms[field["id"]]["can_read"]),
                "can_edit": bool(field_perms[field["id"]]["can_edit"]),
            } for field in obj_fields]
            objects.append({"object_id": obj["id"], "api_name": obj["api_name"], "label": obj["label"],
                            "effective": effective, "provenance": provenance, "fields": fields})
        apps = []
        for app_row in conn.execute(
            "SELECT * FROM apps WHERE org_id = ? AND status != 'archived' ORDER BY sort_order, label", (user["org_id"],)
        ).fetchall():
            can_access = platform.app_visible_to(conn, app_row, target)
            tabs = []
            for tab in conn.execute(
                """SELECT t.object_id, t.label, o.api_name AS object_api FROM app_tabs t
                   JOIN objects o ON o.id = t.object_id
                   WHERE t.app_id = ? AND o.archived_at IS NULL ORDER BY t.sort_order, t.label""",
                (app_row["id"],),
            ).fetchall():
                visible = bool(
                    can_access and security.effective_tab_visible(conn, target, app_row["id"], tab["object_id"])
                    and security.effective_object_permission(
                        conn, target, conn.execute("SELECT * FROM objects WHERE id = ?", (tab["object_id"],)).fetchone()
                    )["can_read"]
                )
                tabs.append({"object_id": tab["object_id"], "object_api": tab["object_api"],
                             "label": tab["label"], "visible": visible})
            apps.append({
                "id": app_row["id"], "api_name": app_row["api_name"], "label": app_row["label"],
                "status": app_row["status"], "can_access": bool(can_access), "tabs": tabs,
            })
        last = conn.execute(
            """SELECT created_at FROM login_history WHERE org_id = ? AND user_id = ? AND success = 1
               ORDER BY created_at DESC, rowid DESC LIMIT 1""",
            (user["org_id"], target["id"]),
        ).fetchone()
        return {
            "user": self._serialize_user(conn, target),
            "profile": {"id": profile["id"], "name": profile["name"]},
            "role": {"id": target["role_id"], "name": target["role_name"]},
            "login": {"allowed": bool(target.get("profile_allow_login", True)),
                      "last_login_at": last["created_at"] if last else None},
            "permission_sets": [{"id": r["id"], "name": r["name"]} for r in ps_rows],
            "apps": apps,
            "objects": objects,
        }


def _parse_json_value(raw):
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return raw


def _connect(db_path):
    from .database import db_connect
    return db_connect(db_path)
