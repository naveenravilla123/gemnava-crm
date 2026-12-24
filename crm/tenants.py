"""Tenant provisioning, membership, invitations, and switching support."""

import json
import re
import secrets

from . import audit
from . import catalog
from . import metadata as meta
from . import security
from .auth import hash_password
from .database import now_iso
from .errors import ApiError

INSTALLABLE_APPS = ("sales", "service", "marketing", "facilities")
CURRENCY_RE = re.compile(r"^[A-Z]{3}$")


def slugify(value):
    slug = re.sub(r"[^a-z0-9]+", "-", str(value or "").lower()).strip("-")
    return slug or "tenant"


def serialize_tenant(row, membership=None):
    try:
        settings = json.loads(row["settings"] or "{}")
    except (TypeError, ValueError):
        settings = {}
    item = {
        "id": row["id"],
        "name": row["name"],
        "slug": row["slug"],
        "timezone": row["timezone"],
        "locale": row["locale"],
        "currency": row["currency"],
        "brand_color": row["brand_color"],
        "logo_text": row["logo_text"],
        "status": row["status"],
        "installed_apps": settings.get("installed_apps", []),
        "email_provider": (settings.get("email_provider") or "fake"),
        "settings": settings,
        "created_at": row["created_at"],
    }
    if membership is not None:
        item["membership"] = {
            "id": membership["membership_id"],
            "profile_id": membership["profile_id"],
            "profile_name": membership["profile_name"],
            "role_id": membership["role_id"],
            "role_name": membership["role_name"],
            "active": membership["active"],
            "is_admin": membership["profile_is_admin"],
        }
    return item


def get_tenant(conn, tenant_id):
    return conn.execute("SELECT * FROM orgs WHERE id = ?", (tenant_id,)).fetchone()


def tenants_for_user(conn, user):
    rows = conn.execute(
        """SELECT o.*, m.id AS membership_id, m.profile_id, m.role_id, m.active AS membership_active,
                  p.name AS profile_name, p.is_admin AS profile_is_admin, r.name AS role_name
           FROM tenant_memberships m
           JOIN orgs o ON o.id = m.org_id
           JOIN profiles p ON p.id = m.profile_id
           LEFT JOIN roles r ON r.id = m.role_id
           WHERE m.user_id = ? ORDER BY o.name""",
        (user["id"],),
    ).fetchall()
    result = []
    for row in rows:
        membership = {
            "membership_id": row["membership_id"], "profile_id": row["profile_id"],
            "profile_name": row["profile_name"], "role_id": row["role_id"],
            "role_name": row["role_name"] or "", "active": bool(row["membership_active"]),
            "profile_is_admin": bool(row["profile_is_admin"]),
        }
        item = serialize_tenant(row, membership)
        item["active"] = row["id"] == user["org_id"]
        result.append(item)
    return result


def _validate_provision_body(body):
    name = str(body.get("name") or "").strip()
    if not name or len(name) > 80:
        raise ApiError(400, "Business name is required and must be 80 characters or fewer.")
    slug = slugify(body.get("slug") or name)
    if not re.match(r"^[a-z0-9][a-z0-9-]{1,48}[a-z0-9]$", slug):
        raise ApiError(400, "Slug must use lowercase letters, numbers, and hyphens (3-50 characters).")
    timezone = str(body.get("timezone") or "UTC").strip() or "UTC"
    if not re.match(r"^[A-Za-z_]+/[A-Za-z_+-]+$|^UTC$", timezone):
        raise ApiError(400, "Timezone must look like UTC or America/New_York.")
    locale = str(body.get("locale") or "en-US").strip() or "en-US"
    currency = str(body.get("currency") or "USD").strip().upper()
    if not CURRENCY_RE.match(currency):
        raise ApiError(400, "Currency must be a 3-letter code such as USD.")
    apps = body.get("installed_apps") or ["sales"]
    if isinstance(apps, str):
        apps = [apps]
    if not isinstance(apps, list) or not apps or any(app not in INSTALLABLE_APPS for app in apps):
        raise ApiError(400, "Choose installed apps from: sales, service, marketing, facilities.")
    apps = list(dict.fromkeys(apps))
    brand_color = str(body.get("brand_color") or "#2563eb").strip()
    if not re.match(r"^#[0-9a-fA-F]{3,8}$", brand_color):
        brand_color = "#2563eb"
    return {
        "name": name, "slug": slug, "timezone": timezone, "locale": locale, "currency": currency,
        "installed_apps": apps, "brand_color": brand_color,
        "logo_text": str(body.get("logo_text") or name[:2].upper()).strip()[:4],
        "email_provider": str(body.get("email_provider") or "fake"),
    }


def provision_tenant(conn, actor, body):
    """Create one independent tenant. Resumable/idempotent through idempotency_key."""
    body = body or {}
    idem = str(body.get("idempotency_key") or "").strip() or None
    if idem:
        run = conn.execute("SELECT * FROM tenant_provision_runs WHERE idempotency_key = ?", (idem,)).fetchone()
        if run:
            tenant = get_tenant(conn, run["tenant_id"])
            if not tenant:
                raise ApiError(409, "A provisioning run for this key exists but its tenant is missing.")
            return {
                "ok": True, "idempotent": True, "tenant": serialize_tenant(tenant),
                "steps": json.loads(run["steps"] or "[]"),
            }
    clean = _validate_provision_body(body)
    if conn.execute("SELECT 1 FROM orgs WHERE slug = ?", (clean["slug"],)).fetchone():
        raise ApiError(400, f"The slug {clean['slug']} is already in use. Choose another slug.")

    tenant_id = "org_" + secrets.token_hex(6)
    now = now_iso()
    settings = {"installed_apps": clean["installed_apps"], "email_provider": clean["email_provider"]}
    steps = [{"step": "tenant", "status": "completed", "detail": f"Tenant {clean['name']} created."}]
    try:
        conn.execute(
            """INSERT INTO orgs (id, name, created_at, slug, timezone, locale, currency, brand_color, logo_text, settings, status)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active')""",
            (tenant_id, clean["name"], now, clean["slug"], clean["timezone"], clean["locale"],
             clean["currency"], clean["brand_color"], clean["logo_text"], json.dumps(settings)),
        )
        result = catalog.bootstrap_tenant(conn, tenant_id, clean["installed_apps"], legacy=False)
        steps.append({"step": "metadata", "status": "completed",
                      "detail": f"{len(result['objects'])} objects, profiles, roles, and permission sets created."})
        steps.append({"step": "apps", "status": "completed",
                      "detail": f"Installed apps: {', '.join(clean['installed_apps'])}."})

        admin_profile_id = result["profiles"]["admin"]
        ceo_role_id = result["roles"]["ceo"]
        # The creator becomes the first tenant admin unless another admin is invited.
        existing = conn.execute(
            "SELECT id FROM tenant_memberships WHERE user_id = ? AND org_id = ?", (actor["id"], tenant_id)
        ).fetchone()
        if not existing:
            conn.execute(
                """INSERT INTO tenant_memberships (id, user_id, org_id, profile_id, role_id, active, created_at)
                   VALUES (?, ?, ?, ?, ?, 1, ?)""",
                (meta.new_id("mem"), actor["id"], tenant_id, admin_profile_id, ceo_role_id, now),
            )
        steps.append({"step": "admin", "status": "completed", "detail": f"{actor['name']} is the first tenant admin."})

        invited = None
        invite_email = str(body.get("admin_email") or "").strip().lower()
        if invite_email and invite_email != actor["email"].lower():
            invited = _add_or_update_member(
                conn, tenant_id, result, {
                    "email": invite_email, "name": str(body.get("admin_name") or invite_email.split("@")[0]),
                    "profile_id": admin_profile_id, "role_id": ceo_role_id,
                    "password": str(body.get("admin_password") or ""), "permission_set_ids": [],
                }, now,
            )
            steps.append({"step": "invite", "status": "completed", "detail": f"Invited {invite_email} as tenant admin."})

        conn.execute(
            """INSERT INTO tenant_provision_runs (id, idempotency_key, tenant_id, slug, status, steps, created_at)
               VALUES (?, ?, ?, ?, 'completed', ?, ?)""",
            (meta.new_id("prov"), idem, tenant_id, clean["slug"], json.dumps(steps), now),
        )
        audit.log_event(conn, tenant_id, actor["id"], "tenant.provision", "tenant", tenant_id,
                        f"Provisioned tenant {clean['name']} ({clean['slug']})")
        conn.commit()
        tenant = get_tenant(conn, tenant_id)
        return {
            "ok": True, "idempotent": False, "tenant": serialize_tenant(tenant), "steps": steps, "invited": invited,
        }
    except Exception:
        conn.rollback()
        raise


def _add_or_update_member(conn, tenant_id, bootstrap_result, body, now=None):
    """Create or attach a user to a tenant with independent role/profile/permission sets."""
    now = now or now_iso()
    email = str(body.get("email") or "").strip().lower()
    if not meta.EMAIL_RE.match(email):
        raise ApiError(400, "Enter a valid email address.")
    profile_id = str(body.get("profile_id") or "")
    role_id = str(body.get("role_id") or "")
    profiles = {p["id"]: p for p in conn.execute("SELECT * FROM profiles WHERE org_id = ?", (tenant_id,)).fetchall()}
    roles = {r["id"]: r for r in conn.execute("SELECT * FROM roles WHERE org_id = ?", (tenant_id,)).fetchall()}
    if profile_id not in profiles:
        raise ApiError(400, "Choose a profile in this tenant.")
    if "allow_login" in profiles[profile_id].keys() and not bool(profiles[profile_id]["allow_login"]):
        raise ApiError(400, "This profile does not allow sign-in. Choose a profile with login allowed.")
    if role_id not in roles:
        raise ApiError(400, "Choose a role in this tenant.")
    ps_ids = body.get("permission_set_ids") or []
    if not isinstance(ps_ids, list):
        raise ApiError(400, "permission_set_ids must be a list.")
    ps_ids = sorted({str(item) for item in ps_ids})
    for ps_id in ps_ids:
        if not conn.execute("SELECT 1 FROM permission_sets WHERE id = ? AND org_id = ?", (ps_id, tenant_id)).fetchone():
            raise ApiError(400, "One of the selected permission sets does not exist in this tenant.")

    user = conn.execute("SELECT * FROM users WHERE lower(email) = ?", (email,)).fetchone()
    temporary_password = None
    if user:
        user_id = user["id"]
        if not bool(user["active"]):
            raise ApiError(400, "This user is inactive. Activate the user before adding a membership.")
    else:
        name = str(body.get("name") or "").strip()
        if not name:
            raise ApiError(400, "Name is required to invite a new user.")
        password = str(body.get("password") or "")
        if not password:
            password = "gm-" + secrets.token_urlsafe(6)
            temporary_password = password
        if len(password) < 6:
            raise ApiError(400, "Password must be at least 6 characters.")
        user_id = meta.new_id("usr")
        conn.execute(
            """INSERT INTO users (id, org_id, name, email, password_hash, role_id, profile_id, active, created_at, title)
               VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)""",
            (user_id, tenant_id, name, email, hash_password(password), role_id, profile_id, now,
             str(body.get("title") or "")),
        )

    membership = conn.execute(
        "SELECT * FROM tenant_memberships WHERE user_id = ? AND org_id = ?", (user_id, tenant_id)
    ).fetchone()
    if membership:
        membership_id = membership["id"]
        conn.execute(
            "UPDATE tenant_memberships SET profile_id = ?, role_id = ?, active = 1 WHERE id = ?",
            (profile_id, role_id, membership_id),
        )
    else:
        membership_id = meta.new_id("mem")
        conn.execute(
            """INSERT INTO tenant_memberships (id, user_id, org_id, profile_id, role_id, active, created_at)
               VALUES (?, ?, ?, ?, ?, 1, ?)""",
            (membership_id, user_id, tenant_id, profile_id, role_id, now),
        )
    conn.execute("UPDATE users SET profile_id = ?, role_id = ? WHERE id = ? AND org_id = ?",
                 (profile_id, role_id, user_id, tenant_id))
    conn.execute("DELETE FROM membership_permission_sets WHERE membership_id = ?", (membership_id,))
    for ps_id in ps_ids:
        conn.execute(
            "INSERT INTO membership_permission_sets (membership_id, permission_set_id) VALUES (?, ?)",
            (membership_id, ps_id),
        )
    result = {
        "user_id": user_id, "email": email, "membership_id": membership_id,
        "profile_id": profile_id, "profile_name": profiles[profile_id]["name"],
        "role_id": role_id, "role_name": roles[role_id]["name"],
        "permission_sets": ps_ids,
    }
    if temporary_password:
        result["temporary_password"] = temporary_password
    return result


def require_tenant_admin(user):
    if not security.is_admin(user):
        raise ApiError(403, "Tenant administrator access is required.")


def list_members(conn, tenant_id):
    rows = conn.execute(
        """SELECT m.id AS membership_id, m.user_id, m.profile_id, m.role_id, m.active, m.created_at,
                  u.name, u.email, u.title, u.active AS user_active, p.name AS profile_name, p.is_admin,
                  r.name AS role_name
           FROM tenant_memberships m
           JOIN users u ON u.id = m.user_id
           JOIN profiles p ON p.id = m.profile_id
           LEFT JOIN roles r ON r.id = m.role_id
           WHERE m.org_id = ? ORDER BY u.name""",
        (tenant_id,),
    ).fetchall()
    members = []
    for row in rows:
        ps_rows = conn.execute(
            """SELECT ps.id, ps.name FROM membership_permission_sets mps
               JOIN permission_sets ps ON ps.id = mps.permission_set_id
               WHERE mps.membership_id = ? ORDER BY ps.name""",
            (row["membership_id"],),
        ).fetchall()
        members.append({
            "membership_id": row["membership_id"], "user_id": row["user_id"], "name": row["name"],
            "email": row["email"], "title": row["title"], "active": bool(row["active"] and row["user_active"]),
            "profile_id": row["profile_id"], "profile_name": row["profile_name"], "is_admin": bool(row["is_admin"]),
            "role_id": row["role_id"], "role_name": row["role_name"] or "",
            "permission_sets": [{"id": p["id"], "name": p["name"]} for p in ps_rows],
            "created_at": row["created_at"],
        })
    return members


def add_member(conn, admin_user, tenant_id, body):
    require_tenant_admin(admin_user)
    tenant = get_tenant(conn, tenant_id)
    if not tenant:
        raise ApiError(404, "Tenant not found.")
    member = _add_or_update_member(conn, tenant_id, None, body or {})
    audit.log_event(conn, tenant_id, admin_user["id"], "tenant.member.invite", "user", member["user_id"],
                    f"Invited or updated {member['email']} as {member['profile_name']}")
    conn.commit()
    return member


def update_member(conn, admin_user, tenant_id, membership_id, body):
    require_tenant_admin(admin_user)
    row = conn.execute(
        "SELECT * FROM tenant_memberships WHERE id = ? AND org_id = ?", (membership_id, tenant_id)
    ).fetchone()
    if not row:
        raise ApiError(404, "Membership not found.")
    body = body or {}
    profile_id = str(body.get("profile_id") or row["profile_id"])
    role_id = str(body.get("role_id") or row["role_id"])
    active = bool(body.get("active", bool(row["active"])))
    if profile_id != row["profile_id"] or role_id != row["role_id"]:
        if not conn.execute("SELECT 1 FROM profiles WHERE id = ? AND org_id = ?", (profile_id, tenant_id)).fetchone():
            raise ApiError(400, "Choose a profile in this tenant.")
        if not conn.execute("SELECT 1 FROM roles WHERE id = ? AND org_id = ?", (role_id, tenant_id)).fetchone():
            raise ApiError(400, "Choose a role in this tenant.")
    if active:
        profile_row = conn.execute("SELECT allow_login FROM profiles WHERE id = ? AND org_id = ?", (profile_id, tenant_id)).fetchone()
        if profile_row and "allow_login" in profile_row.keys() and not bool(profile_row["allow_login"]):
            raise ApiError(400, "This profile does not allow sign-in. Choose a profile with login allowed or deactivate the user.")
    # Do not allow the last active admin to be demoted or deactivated.
    admin_count = conn.execute(
        """SELECT COUNT(*) AS n FROM tenant_memberships m JOIN profiles p ON p.id = m.profile_id
           WHERE m.org_id = ? AND m.active = 1 AND p.is_admin = 1""",
        (tenant_id,),
    ).fetchone()["n"]
    new_is_admin = bool(conn.execute("SELECT is_admin FROM profiles WHERE id = ?", (profile_id,)).fetchone()["is_admin"])
    if row["active"] and conn.execute("SELECT is_admin FROM profiles WHERE id = ?", (row["profile_id"],)).fetchone()["is_admin"]:
        if admin_count <= 1 and (not active or not new_is_admin):
            raise ApiError(400, "A tenant must keep at least one active administrator.")
    conn.execute(
        "UPDATE tenant_memberships SET profile_id = ?, role_id = ?, active = ? WHERE id = ?",
        (profile_id, role_id, 1 if active else 0, membership_id),
    )
    # Keep legacy home-tenant columns in sync so role/profile delete guards stay correct.
    if profile_id != row["profile_id"] or role_id != row["role_id"]:
        conn.execute(
            "UPDATE users SET profile_id = ?, role_id = ? WHERE id = ? AND org_id = ?",
            (profile_id, role_id, row["user_id"], tenant_id),
        )
    if "permission_set_ids" in body:
        ps_ids = body.get("permission_set_ids") or []
        if not isinstance(ps_ids, list):
            raise ApiError(400, "permission_set_ids must be a list.")
        ps_ids = sorted({str(item) for item in ps_ids})
        for ps_id in ps_ids:
            if not conn.execute("SELECT 1 FROM permission_sets WHERE id = ? AND org_id = ?", (ps_id, tenant_id)).fetchone():
                raise ApiError(400, "One of the selected permission sets does not exist in this tenant.")
        conn.execute("DELETE FROM membership_permission_sets WHERE membership_id = ?", (membership_id,))
        for ps_id in ps_ids:
            conn.execute(
                "INSERT INTO membership_permission_sets (membership_id, permission_set_id) VALUES (?, ?)",
                (membership_id, ps_id),
            )
    # Deactivating the membership ends active sessions bound to this tenant.
    if not active:
        conn.execute("DELETE FROM sessions WHERE active_org_id = ? AND user_id = ?", (tenant_id, row["user_id"]))
    audit.log_event(conn, tenant_id, admin_user["id"], "tenant.member.update", "membership", membership_id,
                    f"Updated membership: profile {profile_id}, role {role_id}, active={active}")
    conn.commit()
    return next(m for m in list_members(conn, tenant_id) if m["membership_id"] == membership_id)


def invite_existing_user_by_email(conn, tenant_id, body):
    """Attach an existing user (found by email) to a tenant, or create the user."""
    return _add_or_update_member(conn, tenant_id, None, body or {})
