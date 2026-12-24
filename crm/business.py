"""Sales, Service, and Marketing domain flows for GemNava CRM.

Each function enforces permissions and runs inside the caller's transaction.
Repeat requests are idempotent where a business action can be retried.
"""

import calendar
import hashlib
import hmac
import json
import re
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import audit
from . import formulas
from . import metadata as meta
from . import platform
from . import records as record_service
from . import security
from .database import iso_from_now, now_iso
from .errors import ApiError

EMAIL_RE = meta.EMAIL_RE


def _loads(raw):
    try:
        value = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _record_or_404(conn, user, record_id, api_name=None):
    row = conn.execute("SELECT * FROM records WHERE id = ?", (record_id,)).fetchone()
    if not row:
        raise ApiError(404, "Record not found.")
    obj = meta.get_object_by_id(conn, row["object_id"])
    if not obj or obj["org_id"] != user["org_id"]:
        raise ApiError(404, "Record not found.")
    if api_name and obj["api_name"] != api_name:
        raise ApiError(400, f"This record is not a {api_name}.")
    return row, obj


def _require(conn, user, obj, right):
    perm = security.effective_object_permission(conn, user, obj)
    if not perm.get(right):
        raise ApiError(403, f"You do not have {right.replace('can_', '')} access to {obj['plural_label']}.")


def _system_update(conn, user, obj, record, changes):
    """Server-side update of protected fields (totals, status rollups, conversion links)."""
    data = _loads(record["data"])
    before = dict(data)
    data.update(changes)
    audit.log_field_history(conn, obj["org_id"], record["id"], obj["id"],
                            {k: (before.get(k), data.get(k)) for k in changes if before.get(k) != data.get(k)}, user["id"])
    conn.execute(
        "UPDATE records SET data = ?, updated_by_id = ?, updated_at = ?, version = version + 1 WHERE id = ?",
        (json.dumps(data, ensure_ascii=False), user["id"], now_iso(), record["id"]),
    )
    return conn.execute("SELECT * FROM records WHERE id = ?", (record["id"],)).fetchone()


# --------------------------------------------------------------- derived hooks

def after_create(conn, user, obj, record):
    api = obj["api_name"]
    data = _loads(record["data"])
    if api == "Case":
        _apply_case_sla(conn, user, obj, record, data)
    elif api == "QuoteLineItem":
        sync_quote_line(conn, user, record)
    elif api == "OrderItem":
        sync_order_item(conn, user, record)
    elif api == "Order":
        if data.get("QuoteId"):
            _copy_quote_to_order(conn, user, obj, record)
    elif api == "CampaignMember":
        _validate_campaign_member(conn, user, obj, record, data)


def after_update(conn, user, obj, record):
    api = obj["api_name"]
    if api == "Quote":
        recalc_quote(conn, user, record["id"])
    elif api == "QuoteLineItem":
        sync_quote_line(conn, user, record)
    elif api == "OrderItem":
        sync_order_item(conn, user, record)
    elif api == "Order":
        recalc_order(conn, user, record["id"])


def before_delete(conn, user, obj, record):
    return True


def after_delete(conn, user, obj, record):
    data = _loads(record["data"])
    api = obj["api_name"]
    if api == "QuoteLineItem" and data.get("QuoteId"):
        recalc_quote(conn, user, data["QuoteId"])
    elif api == "OrderItem" and data.get("OrderId"):
        recalc_order(conn, user, data["OrderId"])


def _product(conn, product_id):
    if not product_id:
        return None
    row = conn.execute("SELECT * FROM records WHERE id = ?", (product_id,)).fetchone()
    return _loads(row["data"]) if row else None


def sync_quote_line(conn, user, line):
    data = _loads(line["data"])
    qty = float(data.get("Quantity") or 0)
    price = float(data.get("UnitPrice") or 0)
    total = round(qty * price, 2)
    obj = meta.get_object_by_id(conn, line["object_id"])
    if data.get("LineTotal") != total:
        _system_update(conn, user, obj, line, {"LineTotal": total})
    if data.get("QuoteId"):
        recalc_quote(conn, user, data["QuoteId"])


def recalc_quote(conn, user, quote_id):
    row = conn.execute("SELECT * FROM records WHERE id = ?", (quote_id,)).fetchone()
    if not row:
        return
    obj = meta.get_object_by_id(conn, row["object_id"])
    if not obj or obj["api_name"] != "Quote" or obj["org_id"] != user["org_id"]:
        return
    data = _loads(row["data"])
    subtotal = 0.0
    if "QuoteLineItem" in _object_apis(conn, obj["org_id"]):
        line_obj = meta.get_object_by_api(conn, "QuoteLineItem", obj["org_id"])
        for line in conn.execute("SELECT data FROM records WHERE object_id = ?", (line_obj["id"],)).fetchall():
            ld = _loads(line["data"])
            if ld.get("QuoteId") == quote_id:
                subtotal += float(ld.get("LineTotal") or 0)
    subtotal = round(subtotal, 2)
    discount = float(data.get("DiscountPercent") or 0)
    total = round(subtotal * (1 - discount / 100.0), 2)
    changes = {}
    if data.get("Subtotal") != subtotal:
        changes["Subtotal"] = subtotal
    if data.get("Total") != total:
        changes["Total"] = total
    if changes:
        _system_update(conn, user, obj, row, changes)


def sync_order_item(conn, user, item):
    data = _loads(item["data"])
    qty = float(data.get("Quantity") or 0)
    price = float(data.get("UnitPrice") or 0)
    total = round(qty * price, 2)
    obj = meta.get_object_by_id(conn, item["object_id"])
    if data.get("LineTotal") != total:
        _system_update(conn, user, obj, item, {"LineTotal": total})
    if data.get("OrderId"):
        recalc_order(conn, user, data["OrderId"])


def recalc_order(conn, user, order_id):
    row = conn.execute("SELECT * FROM records WHERE id = ?", (order_id,)).fetchone()
    if not row:
        return
    obj = meta.get_object_by_id(conn, row["object_id"])
    if not obj or obj["api_name"] != "Order" or obj["org_id"] != user["org_id"]:
        return
    data = _loads(row["data"])
    total = 0.0
    if "OrderItem" in _object_apis(conn, obj["org_id"]):
        item_obj = meta.get_object_by_api(conn, "OrderItem", obj["org_id"])
        for item in conn.execute("SELECT data FROM records WHERE object_id = ?", (item_obj["id"],)).fetchall():
            item_data = _loads(item["data"])
            if item_data.get("OrderId") == order_id:
                total += float(item_data.get("LineTotal") or 0)
    total = round(total, 2)
    if data.get("Total") != total:
        _system_update(conn, user, obj, row, {"Total": total})


def _object_apis(conn, org_id):
    return {row["api_name"] for row in conn.execute("SELECT api_name FROM objects WHERE org_id = ?", (org_id,)).fetchall()}


def _validate_campaign_member(conn, user, obj, record, data):
    if not data.get("LeadId") and not data.get("ContactId"):
        raise ApiError(400, "A campaign member needs a Lead or a Contact.")
    if data.get("LeadId") and data.get("ContactId"):
        raise ApiError(400, "Choose either a Lead or a Contact, not both.")
    email = data.get("Email__c")
    if not email:
        if data.get("LeadId"):
            lead = conn.execute("SELECT * FROM records WHERE id = ?", (data["LeadId"],)).fetchone()
            email = _loads(lead["data"]).get("Email") if lead else None
        elif data.get("ContactId"):
            contact = conn.execute("SELECT * FROM records WHERE id = ?", (data["ContactId"],)).fetchone()
            email = _loads(contact["data"]).get("Email") if contact else None
        if email:
            _system_update(conn, user, obj, record, {"Email__c": email})


# ------------------------------------------------------------------- service

def _add_business_hours(start_utc, hours, tz_name, work_start=9, work_end=17):
    try:
        tz = ZoneInfo(tz_name or "UTC")
    except Exception:
        tz = timezone.utc
    cur = start_utc.astimezone(tz)
    remaining = float(hours)
    guard = 0
    while remaining > 0 and guard < 400:
        guard += 1
        if cur.weekday() >= 5:
            cur = (cur + timedelta(days=1)).replace(hour=work_start, minute=0, second=0, microsecond=0)
            continue
        if cur.hour < work_start:
            cur = cur.replace(hour=work_start, minute=0, second=0, microsecond=0)
        if cur.hour >= work_end:
            cur = (cur + timedelta(days=1)).replace(hour=work_start, minute=0, second=0, microsecond=0)
            continue
        day_end = cur.replace(hour=work_end, minute=0, second=0, microsecond=0)
        available = (day_end - cur).total_seconds() / 3600.0
        if remaining <= available:
            return (cur + timedelta(hours=remaining)).astimezone(timezone.utc)
        remaining -= available
        cur = (cur + timedelta(days=1)).replace(hour=work_start, minute=0, second=0, microsecond=0)
    return cur.astimezone(timezone.utc)


def _apply_case_sla(conn, user, obj, record, data):
    if data.get("SLA_ResponseBy__c") and data.get("SLA_ResolutionBy__c"):
        return
    org = conn.execute("SELECT timezone FROM orgs WHERE id = ?", (obj["org_id"],)).fetchone()
    tz_name = org["timezone"] if org else "UTC"
    priority = data.get("Priority") or "Medium"
    response_hours = {"High": 4, "Medium": 8, "Low": 24}.get(priority, 8)
    resolution_hours = {"High": 24, "Medium": 48, "Low": 72}.get(priority, 48)
    now = datetime.now(timezone.utc)
    changes = {}
    if not data.get("SLA_ResponseBy__c"):
        changes["SLA_ResponseBy__c"] = _add_business_hours(now, response_hours, tz_name).strftime("%Y-%m-%dT%H:%M:%SZ")
    if not data.get("SLA_ResolutionBy__c"):
        changes["SLA_ResolutionBy__c"] = _add_business_hours(now, resolution_hours, tz_name).strftime("%Y-%m-%dT%H:%M:%SZ")
    if not data.get("Queue"):
        changes["Queue"] = "Support"
    if changes:
        _system_update(conn, user, obj, record, changes)


def case_comment(conn, user, case_id, body):
    case_row, case_obj = _record_or_404(conn, user, case_id, "Case")
    body = body or {}
    text = str(body.get("body") or "").strip()
    if not text:
        raise ApiError(400, "Comment body is required.")
    comment_obj = meta.get_object_by_api(conn, "CaseComment", user["org_id"])
    if not comment_obj:
        raise ApiError(404, "Case comments are not installed for this tenant.")
    comment = record_service.create_record(conn, user, comment_obj, {
        "CaseId": case_id, "Body": text, "IsPublished": bool(body.get("is_published", True)),
    })
    audit.log_event(conn, user["org_id"], user["id"], "case.comment", "Case", case_id, "Added a case comment")
    return {"ok": True, "comment_id": comment["id"], "case_id": case_id}


def assign_case(conn, user, case_id, body):
    case_row, case_obj = _record_or_404(conn, user, case_id, "Case")
    perm = security.effective_object_permission(conn, user, case_obj)
    access = security.record_access(conn, user, case_obj, case_row, perm)
    if not access["can_edit"]:
        raise ApiError(403, "You do not have edit access to this case.")
    body = body or {}
    changes = {}
    if "queue" in body:
        queue = str(body.get("queue") or "").strip()
        field = meta.get_object_field(conn, case_obj["id"], "Queue")
        if field and queue not in meta.parse_picklist(field["picklist_values"]):
            raise ApiError(400, "Choose a valid queue.")
        changes["Queue"] = queue
    if "assigned_to" in body:
        assigned = str(body.get("assigned_to") or "").strip() or None
        if assigned:
            ok = conn.execute(
                "SELECT 1 FROM tenant_memberships WHERE user_id = ? AND org_id = ? AND active = 1", (assigned, user["org_id"])
            ).fetchone()
            if not ok:
                raise ApiError(400, "Choose an active member of this tenant.")
        changes["AssignedTo"] = assigned
    if body.get("status"):
        field = meta.get_object_field(conn, case_obj["id"], "Status")
        if field and body["status"] not in meta.parse_picklist(field["picklist_values"]):
            raise ApiError(400, "Choose a valid case status.")
        changes["Status"] = body["status"]
    elif body.get("assigned_to") and _loads(case_row["data"]).get("Status") == "New":
        changes["Status"] = "Working"
    if not changes:
        raise ApiError(400, "Send queue, assigned_to, or status to update the case.")
    updated = record_service.update_record(conn, user, case_obj, case_row, changes)
    audit.log_event(conn, user["org_id"], user["id"], "case.assign", "Case", case_id, "Routed or assigned case")
    return {"ok": True, "case_id": case_id, "values": _loads(updated["data"])}


def resolve_case(conn, user, case_id, body=None):
    case_row, case_obj = _record_or_404(conn, user, case_id, "Case")
    perm = security.effective_object_permission(conn, user, case_obj)
    access = security.record_access(conn, user, case_obj, case_row, perm)
    if not access["can_edit"]:
        raise ApiError(403, "You do not have edit access to this case.")
    if _loads(case_row["data"]).get("Status") == "Closed":
        return {"ok": True, "case_id": case_id, "status": "Closed", "already_resolved": True}
    updated = record_service.update_record(conn, user, case_obj, case_row, {"Status": "Closed"})
    _system_update(conn, user, case_obj, updated, {"ResolvedAt": now_iso()})
    audit.log_event(conn, user["org_id"], user["id"], "case.resolve", "Case", case_id, "Resolved case")
    return {"ok": True, "case_id": case_id, "status": "Closed", "already_resolved": False}


def reopen_case(conn, user, case_id):
    case_row, case_obj = _record_or_404(conn, user, case_id, "Case")
    perm = security.effective_object_permission(conn, user, case_obj)
    access = security.record_access(conn, user, case_obj, case_row, perm)
    if not access["can_edit"]:
        raise ApiError(403, "You do not have edit access to this case.")
    if _loads(case_row["data"]).get("Status") != "Closed":
        return {"ok": True, "case_id": case_id, "status": _loads(case_row["data"]).get("Status"), "already_open": True}
    updated = record_service.update_record(conn, user, case_obj, case_row, {"Status": "Working"})
    _system_update(conn, user, case_obj, updated, {"ResolvedAt": None})
    audit.log_event(conn, user["org_id"], user["id"], "case.reopen", "Case", case_id, "Reopened case")
    return {"ok": True, "case_id": case_id, "status": "Working", "already_open": False}


# --------------------------------------------------------------------- sales

def convert_lead(conn, user, lead_id, body):
    body = body or {}
    lead_row, lead_obj = _record_or_404(conn, user, lead_id, "Lead")
    perm = security.effective_object_permission(conn, user, lead_obj)
    access = security.record_access(conn, user, lead_obj, lead_row, perm)
    if not access["can_edit"]:
        raise ApiError(403, "You do not have edit access to this lead.")
    lead = _loads(lead_row["data"])
    if lead.get("Status") == "Unqualified":
        raise ApiError(400, "Qualify the lead before you convert it.")
    if lead.get("ConvertedAccountId") or lead.get("ConvertedContactId"):
        return {
            "ok": True, "already_converted": True, "lead_id": lead_id,
            "account_id": lead.get("ConvertedAccountId"), "contact_id": lead.get("ConvertedContactId"),
            "opportunity_id": lead.get("ConvertedOpportunityId"),
        }
    account_obj = meta.get_object_by_api(conn, "Account", user["org_id"])
    contact_obj = meta.get_object_by_api(conn, "Contact", user["org_id"])
    opp_obj = meta.get_object_by_api(conn, "Opportunity", user["org_id"])
    account_id = str(body.get("account_id") or "").strip() or None
    account_created = False
    contact_created = False
    opportunity_created = False
    if account_id:
        existing = conn.execute("SELECT * FROM records WHERE id = ? AND object_id = ?", (account_id, account_obj["id"])).fetchone()
        if not existing:
            raise ApiError(400, "The selected account does not exist in this tenant.")
        existing_access = security.record_access(conn, user, account_obj, existing,
                                                  security.effective_object_permission(conn, user, account_obj))
        if not existing_access["can_read"]:
            raise ApiError(403, "You do not have access to the selected account.")
    elif body.get("create_account", True):
        if not perm_create(conn, user, account_obj):
            raise ApiError(403, "You do not have permission to create Accounts.")
        account = record_service.create_record(conn, user, account_obj, {
            "Name": str(body.get("account_name") or lead.get("Company") or "Converted Account").strip(),
            "Phone": lead.get("Phone") or "",
            "Website": lead.get("Website") or "",
            "Description": f"Created from lead {meta.record_title('Lead', lead) or lead_id}.",
        } if lead.get("Website") else {
            "Name": str(body.get("account_name") or lead.get("Company") or "Converted Account").strip(),
            "Phone": lead.get("Phone") or "",
            "Description": f"Created from lead {meta.record_title('Lead', lead) or lead_id}.",
        })
        account_id = account["id"]
        account_created = True

    contact_id = None
    if account_id and body.get("create_contact", True):
        if not perm_create(conn, user, contact_obj):
            raise ApiError(403, "You do not have permission to create Contacts.")
        contact = record_service.create_record(conn, user, contact_obj, {
            "FirstName": lead.get("FirstName") or "",
            "LastName": lead.get("LastName") or "Lead",
            "AccountId": account_id,
            "Email": lead.get("Email") or "",
            "Phone": lead.get("Phone") or "",
            "Title": lead.get("Title") or "",
        })
        contact_id = contact["id"]
        contact_created = True

    opportunity_id = None
    if body.get("create_opportunity") and account_id and opp_obj:
        if not perm_create(conn, user, opp_obj):
            raise ApiError(403, "You do not have permission to create Opportunities.")
        close_date = str(body.get("close_date") or (date.today() + timedelta(days=30)).isoformat())
        opp = record_service.create_record(conn, user, opp_obj, {
            "Name": str(body.get("opportunity_name") or f"{lead.get('Company') or 'Lead'} Opportunity").strip(),
            "AccountId": account_id,
            "StageName": "Qualification",
            "Amount": body.get("amount", 0) or 0,
            "CloseDate": close_date,
            "Description": f"Created from lead {meta.record_title('Lead', lead) or lead_id}.",
        })
        opportunity_id = opp["id"]
        opportunity_created = True

    changes = {"Status": "Converted"}
    if account_id:
        changes["ConvertedAccountId"] = account_id
    if contact_id:
        changes["ConvertedContactId"] = contact_id
    if opportunity_id:
        changes["ConvertedOpportunityId"] = opportunity_id
    _system_update(conn, user, lead_obj, lead_row, changes)
    audit.log_event(conn, user["org_id"], user["id"], "lead.convert", "Lead", lead_id,
                    f"Converted lead to Account {account_id}, Contact {contact_id}, Opportunity {opportunity_id}")
    return {
        "ok": True, "already_converted": False, "lead_id": lead_id,
        "account_id": account_id, "contact_id": contact_id, "opportunity_id": opportunity_id,
        "account_created": account_created, "contact_created": contact_created,
        "opportunity_created": opportunity_created,
    }


def perm_create(conn, user, obj):
    return bool(security.effective_object_permission(conn, user, obj)["can_create"])


def _quote_or_404(conn, user, quote_id):
    return _record_or_404(conn, user, quote_id, "Quote")


def _update_quote_status(conn, user, quote, changes):
    quote_obj = meta.get_object_by_id(conn, quote["object_id"])
    return _system_update(conn, user, quote_obj, quote, changes)


def submit_quote(conn, user, quote_id):
    quote, obj = _quote_or_404(conn, user, quote_id)
    perm = security.effective_object_permission(conn, user, obj)
    access = security.record_access(conn, user, obj, quote, perm)
    if not access["can_edit"]:
        raise ApiError(403, "You do not have edit access to this quote.")
    data = _loads(quote["data"])
    if data.get("Status") in ("Accepted", "Rejected"):
        raise ApiError(400, f"A {data.get('Status').lower()} quote cannot be submitted again.")
    line_obj = meta.get_object_by_api(conn, "QuoteLineItem", user["org_id"])
    lines = [ln for ln in conn.execute("SELECT data FROM records WHERE object_id = ?", (line_obj["id"],)).fetchall()
             if _loads(ln["data"]).get("QuoteId") == quote_id] if line_obj else []
    if not lines:
        raise ApiError(400, "Add at least one quote line before you submit the quote.")
    updated = record_service.update_record(conn, user, obj, quote, {"Status": "In Review"})
    recalc_quote(conn, user, updated["id"])
    audit.log_event(conn, user["org_id"], user["id"], "quote.submit", "Quote", quote_id, "Submitted quote for review")
    return {"ok": True, "quote_id": quote_id, "status": "In Review"}


def approve_quote(conn, user, quote_id, body=None):
    body = body or {}
    quote, obj = _quote_or_404(conn, user, quote_id)
    perm = security.effective_object_permission(conn, user, obj)
    access = security.record_access(conn, user, obj, quote, perm)
    if not access["can_edit"]:
        raise ApiError(403, "You do not have edit access to this quote.")
    data = _loads(quote["data"])
    if data.get("Status") == "Accepted":
        raise ApiError(400, "An accepted quote cannot be changed.")
    discount = float(data.get("DiscountPercent") or 0)
    approver_limit = body.get("discount_limit")
    if discount > 0 and user["profile_is_admin"] is False and discount > 25 and user["role_name"] not in ("VP of Sales", "CEO", "Sales Manager"):
        raise ApiError(403, "Discounts above 25% need a sales manager or administrator approval.")
    if data.get("Status") not in ("In Review", "Draft"):
        raise ApiError(400, "Only draft or in-review quotes can be approved.")
    updated = record_service.update_record(conn, user, obj, quote, {"Status": "Approved"})
    recalc_quote(conn, user, updated["id"])
    audit.log_event(conn, user["org_id"], user["id"], "quote.approve", "Quote", quote_id, "Approved quote")
    return {"ok": True, "quote_id": quote_id, "status": "Approved"}


def accept_quote(conn, user, quote_id, body=None):
    quote, obj = _quote_or_404(conn, user, quote_id)
    perm = security.effective_object_permission(conn, user, obj)
    access = security.record_access(conn, user, obj, quote, perm)
    if not access["can_edit"]:
        raise ApiError(403, "You do not have edit access to this quote.")
    data = _loads(quote["data"])
    if data.get("Status") == "Accepted":
        return {"ok": True, "quote_id": quote_id, "status": "Accepted", "already_accepted": True,
                "accepted_date": data.get("AcceptedDate")}
    if data.get("Status") != "Approved":
        raise ApiError(400, "Approve the quote before the customer accepts it.")
    updated = record_service.update_record(conn, user, obj, quote, {"Status": "Accepted"})
    _system_update(conn, user, obj, updated, {"AcceptedDate": date.today().isoformat()})
    audit.log_event(conn, user["org_id"], user["id"], "quote.accept", "Quote", quote_id, "Customer accepted quote")
    return {"ok": True, "quote_id": quote_id, "status": "Accepted", "already_accepted": False,
            "accepted_date": date.today().isoformat()}


def create_order_from_quote(conn, user, quote_id, body=None):
    body = body or {}
    quote, quote_obj = _quote_or_404(conn, user, quote_id)
    data = _loads(quote["data"])
    if data.get("Status") != "Accepted":
        raise ApiError(400, "Only an accepted quote can become an order.")
    order_obj = meta.get_object_by_api(conn, "Order", user["org_id"])
    existing = None
    for row in conn.execute("SELECT * FROM records WHERE object_id = ?", (order_obj["id"],)).fetchall():
        if _loads(row["data"]).get("QuoteId") == quote_id:
            existing = row
            break
    if existing:
        return {"ok": True, "order_id": existing["id"], "already_created": True, "quote_id": quote_id}
    if not perm_create(conn, user, order_obj):
        raise ApiError(403, "You do not have permission to create Orders.")
    order_name = str(body.get("order_name") or f"Order - {data.get('Name') or quote_id}").strip()
    order = record_service.create_record(conn, user, order_obj, {
        "Name": order_name,
        "AccountId": data.get("AccountId") or None,
        "QuoteId": quote_id,
        "Status": "Activated",
        "OrderDate": date.today().isoformat(),
    })
    items_created = _copy_quote_to_order(conn, user, order_obj, order, quote_override=data)
    return {"ok": True, "order_id": order["id"], "already_created": False, "items_created": items_created,
            "quote_id": quote_id}


def _copy_quote_to_order(conn, user, order_obj, order, quote_override=None):
    order_data = _loads(order["data"])
    quote_id = order_data.get("QuoteId")
    if not quote_id:
        return 0
    item_obj = meta.get_object_by_api(conn, "OrderItem", order_obj["org_id"])
    line_obj = meta.get_object_by_api(conn, "QuoteLineItem", order_obj["org_id"])
    if not item_obj or not line_obj:
        return 0
    existing_items = [row for row in conn.execute("SELECT * FROM records WHERE object_id = ?", (item_obj["id"],)).fetchall()
                      if _loads(row["data"]).get("OrderId") == order["id"]]
    if existing_items:
        return 0
    quote_row = conn.execute("SELECT * FROM records WHERE id = ?", (quote_id,)).fetchone()
    quote_values = quote_override if quote_override is not None else (_loads(quote_row["data"]) if quote_row else {})
    discount = float(quote_values.get("DiscountPercent") or 0)
    created = 0
    for line in conn.execute("SELECT * FROM records WHERE object_id = ? ORDER BY created_at", (line_obj["id"],)).fetchall():
        line_data = _loads(line["data"])
        if line_data.get("QuoteId") != quote_id:
            continue
        unit_price = round(float(line_data.get("UnitPrice") or 0) * (1 - discount / 100.0), 2)
        item = record_service.create_record(conn, user, item_obj, {
            "OrderId": order["id"],
            "ProductId": line_data.get("ProductId"),
            "Quantity": line_data.get("Quantity") or 1,
            "UnitPrice": unit_price,
            "ShippedQuantity": 0,
        })
        sync_order_item(conn, user, item)
        created += 1
    recalc_order(conn, user, order["id"])
    if quote_override is None:
        quote = conn.execute("SELECT * FROM records WHERE id = ?", (quote_id,)).fetchone()
        quote_override = _loads(quote["data"]) if quote else {}
    quote_data = quote_override
    if quote_data.get("AccountId") != order_data.get("AccountId"):
        quote = conn.execute("SELECT * FROM records WHERE id = ?", (quote_id,)).fetchone()
        if quote and quote_data.get("AccountId"):
            _system_update(conn, user, order_obj, order, {"AccountId": quote_data.get("AccountId")})
    return created


def _add_months(day, months):
    month_index = day.month - 1 + int(months)
    year = day.year + month_index // 12
    month = month_index % 12 + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(day.day, last_day))


def ship_order_item(conn, user, item_id, body):
    body = body or {}
    item_row, item_obj = _record_or_404(conn, user, item_id, "OrderItem")
    perm = security.effective_object_permission(conn, user, item_obj)
    access = security.record_access(conn, user, item_obj, item_row, perm)
    if not access["can_edit"]:
        raise ApiError(403, "You do not have edit access to this order item.")
    data = _loads(item_row["data"])
    ordered = float(data.get("Quantity") or 0)
    shipped = float(data.get("ShippedQuantity") or 0)
    remaining = round(ordered - shipped, 6)
    if remaining <= 0:
        raise ApiError(400, "This order item is fully shipped.")
    try:
        qty = float(body.get("quantity") if body.get("quantity") is not None else remaining)
    except (TypeError, ValueError):
        raise ApiError(400, "Quantity must be a number.")
    if qty <= 0:
        raise ApiError(400, "Quantity must be greater than zero.")
    if qty > remaining + 1e-9:
        raise ApiError(400, f"Only {remaining:g} units remain to ship.")
    order = conn.execute("SELECT * FROM records WHERE id = ? AND object_id = ?", (data.get("OrderId"), meta.get_object_by_api(conn, "Order", user["org_id"])["id"])).fetchone()
    if not order:
        raise ApiError(400, "The order for this item is missing.")
    order_data = _loads(order["data"])
    if order_data.get("Status") == "Cancelled":
        raise ApiError(400, "A cancelled order cannot ship.")
    product = _product(conn, data.get("ProductId"))
    serials = body.get("serials")
    if isinstance(serials, str):
        serials = [part.strip() for part in re.split(r"[,\n;]+", serials) if part.strip()]
    if serials is None:
        serials = []
    if not isinstance(serials, list) or any(not isinstance(s, str) for s in serials):
        raise ApiError(400, "serials must be a list of serial numbers.")
    serials = [s.strip() for s in serials if s.strip()]
    track_serial = bool(product.get("TrackSerial", True)) if product else True
    if track_serial and len(serials) != int(qty):
        raise ApiError(400, f"Provide exactly {int(qty) if float(qty).is_integer() else qty} serial number(s) for this shipment.")
    if len(serials) > len(set(s.casefold() for s in serials)):
        raise ApiError(400, "Serial numbers in one shipment must be unique.")

    asset_obj = meta.get_object_by_api(conn, "Asset", user["org_id"])
    assets = []
    today = date.today()
    for serial in serials:
        if asset_obj:
            for row in conn.execute("SELECT * FROM records WHERE object_id = ?", (asset_obj["id"],)).fetchall():
                if str(_loads(row["data"]).get("SerialNumber") or "").casefold() == serial.casefold():
                    raise ApiError(400, f"Serial number {serial} is already registered to an asset.")
            warranty_months = int(product.get("WarrantyMonths") or 0) if product else 0
            warranty_end = _add_months(today, warranty_months) if warranty_months else None
            if perm_create(conn, user, asset_obj):
                asset = record_service.create_record(conn, user, asset_obj, {
                    "Name": f"{product.get('Name') if product else 'Item'} {serial}".strip(),
                    "SerialNumber": serial,
                    "ProductId": data.get("ProductId"),
                    "AccountId": order_data.get("AccountId") or None,
                    "OrderId": order["id"],
                    "OrderItemId": item_id,
                    "PurchasedDate": today.isoformat(),
                    "WarrantyEndDate": warranty_end.isoformat() if warranty_end else None,
                    "Status": "Active",
                })
                assets.append({"id": asset["id"], "serial": serial})
            else:
                assets.append({"id": None, "serial": serial})
    shipped_values = list(serials)
    old_serials = str(data.get("SerialNumbers") or "").strip()
    if old_serials:
        shipped_values = [s.strip() for s in old_serials.split(",") if s.strip()] + shipped_values
    changes = {"ShippedQuantity": round(shipped + qty, 6)}
    if asset_obj:
        changes["SerialNumbers"] = ", ".join(shipped_values)[:255]
    updated_item = _system_update(conn, user, item_obj, item_row, changes)

    order_obj = meta.get_object_by_id(conn, order["object_id"])
    item_rows = [row for row in conn.execute("SELECT * FROM records WHERE object_id = ?", (item_obj["id"],)).fetchall()]
    status = "Partially Shipped"
    relevant = [row for row in item_rows if _loads(row["data"]).get("OrderId") == order["id"]]
    if relevant and all(float(_loads(r["data"]).get("ShippedQuantity") or 0) >= float(_loads(r["data"]).get("Quantity") or 0) for r in relevant):
        status = "Shipped"
    if order_data.get("Status") != status:
        _system_update(conn, user, order_obj, order, {"Status": status})
    audit.log_event(conn, user["org_id"], user["id"], "order.ship", "Order", order["id"],
                    f"Shipped {qty:g} unit(s) on {item_id}; order {status}")
    return {"ok": True, "order_item_id": item_id, "order_id": order["id"], "quantity_shipped": qty,
            "shipped_quantity": changes["ShippedQuantity"], "order_status": status, "assets": assets}


# ----------------------------------------------------------------- marketing

def _segment_audience(conn, user, segment):
    """Return (audience, skipped) for a segment using only readable records and fields."""
    data = _loads(segment["data"])
    source = data.get("SourceObject") or "Contact"
    source_obj = meta.get_object_by_api(conn, source, user["org_id"])
    if not source_obj:
        raise ApiError(400, "The segment source object is not installed in this tenant.")
    perm, all_fields, visible, field_perms = meta.context_for_object(conn, user, source_obj)
    if not perm["can_read"]:
        raise ApiError(403, f"You do not have access to {source_obj['plural_label']}.")
    visible_apis = {f["api_name"] for f in visible}
    criteria = str(data.get("Criteria") or "TRUE").strip() or "TRUE"
    try:
        formulas.validate_formula(criteria, visible_apis)
    except formulas.FormulaError as exc:
        raise ApiError(400, f"Segment criteria is not valid: {exc}")
    rows = conn.execute("SELECT * FROM records WHERE object_id = ? ORDER BY created_at", (source_obj["id"],)).fetchall()
    audience, skipped = [], []
    seen = set()
    for row in rows:
        access = security.record_access(conn, user, source_obj, row, perm)
        if not access["can_read"]:
            continue
        raw = _loads(row["data"])
        source_values = {api: raw.get(api) for api in visible_apis}
        try:
            matched = formulas._truthy(formulas.evaluate(criteria, source_values))
        except formulas.FormulaError:
            matched = False
        if not matched:
            continue
        email = str(raw.get("Email") or "").strip()
        if not EMAIL_RE.match(email):
            skipped.append({"id": row["id"], "reason": "Missing or invalid email"})
            continue
        key = email.casefold()
        if key in seen:
            skipped.append({"id": row["id"], "reason": "Duplicate email"})
            continue
        seen.add(key)
        name = meta.record_title(source_obj["api_name"], raw) or email
        audience.append({"id": row["id"], "object_api": source_obj["api_name"], "name": name, "email": email, "values": source_values})
    return audience, skipped, source_obj["api_name"]


def preview_segment(conn, user, segment_id):
    segment, segment_obj = _record_or_404(conn, user, segment_id, "Segment")
    access = security.record_access(conn, user, segment_obj, segment,
                                    security.effective_object_permission(conn, user, segment_obj))
    if not access["can_read"]:
        raise ApiError(403, "You do not have access to this segment.")
    audience, skipped, source = _segment_audience(conn, user, segment)
    suppressed = []
    active = []
    for recipient in audience:
        consent = _consent_for(conn, user["org_id"], recipient["email"], "Email")
        if consent and consent.get("Status__c") in ("Unsubscribed", "Suppressed"):
            suppressed.append({**recipient, "reason": f"{consent['Status__c']} ({consent.get('Source__c') or 'consent'})"})
        else:
            active.append(recipient)
    return {
        "segment_id": segment_id, "segment_name": meta.record_title("Segment", _loads(segment["data"])),
        "source_object": source, "audience": audience, "eligible": active, "suppressed": suppressed,
        "skipped": skipped,
        "counts": {"audience": len(audience), "eligible": len(active), "suppressed": len(suppressed), "skipped": len(skipped)},
    }


def _consent_for(conn, org_id, email, channel):
    obj = meta.get_object_by_api(conn, "Consent", org_id)
    if not obj:
        return None
    latest = None
    for row in conn.execute("SELECT * FROM records WHERE object_id = ?", (obj["id"],)).fetchall():
        data = _loads(row["data"])
        if str(data.get("Email__c") or "").casefold() == str(email).casefold() and (data.get("Channel__c") or "Email") == channel:
            if latest is None or row["updated_at"] > latest[0]:
                latest = (row["updated_at"], data)
    return latest[1] if latest else None


def ensure_consent(conn, user, email, channel, status, source=""):
    obj = meta.get_object_by_api(conn, "Consent", user["org_id"])
    if not obj:
        return None
    existing = None
    for row in conn.execute("SELECT * FROM records WHERE object_id = ?", (obj["id"],)).fetchall():
        data = _loads(row["data"])
        if str(data.get("Email__c") or "").casefold() == str(email).casefold() and (data.get("Channel__c") or "Email") == channel:
            existing = (row, data)
            break
    if existing:
        row, data = existing
        if data.get("Status__c") != status:
            return record_service.update_record(conn, user, obj, row, {"Status__c": status, "Source__c": source or data.get("Source__c") or "API"}, system=True)
        return row
    return record_service.create_record(conn, user, obj, {
        "Email__c": email, "Channel__c": channel, "Status__c": status, "Source__c": source or "API",
    }, system=True)


def _webhook_secret(conn, org_id, create=True):
    row = conn.execute("SELECT settings FROM orgs WHERE id = ?", (org_id,)).fetchone()
    if not row:
        return None
    settings = _loads(row["settings"])
    secret = settings.get("webhook_secret")
    if not secret and create:
        import secrets
        secret = secrets.token_urlsafe(24)
        settings["webhook_secret"] = secret
        conn.execute("UPDATE orgs SET settings = ? WHERE id = ?", (json.dumps(settings), org_id))
    return secret


def marketing_config(conn, user):
    secret = _webhook_secret(conn, user["org_id"], create=True)
    org = conn.execute("SELECT slug FROM orgs WHERE id = ?", (user["org_id"],)).fetchone()
    return {"webhook_path": f"/api/webhooks/email/{user['org_id']}", "webhook_secret": secret,
            "slack": None, "provider": "fake", "tenant_slug": org["slug"] if org else ""}


class FakeEmailProvider:
    name = "fake"

    def send(self, org_id, job_id, recipient, subject, body):
        message_id = "fake-" + hashlib.sha256(f"{org_id}:{job_id}:{recipient.casefold()}".encode()).hexdigest()[:20]
        return {"provider_message_id": message_id}


class FakeSmsProvider(FakeEmailProvider):
    name = "fake-sms"


class FakeWhatsAppProvider(FakeEmailProvider):
    name = "fake-whatsapp"


def provider_for(channel):
    return {"Email": FakeEmailProvider(), "SMS": FakeSmsProvider(), "WhatsApp": FakeWhatsAppProvider()}.get(channel, FakeEmailProvider())


def _render_template(text, recipient):
    def repl(match):
        key = match.group(1)
        if key == "name":
            return recipient.get("name") or ""
        if key == "email":
            return recipient.get("email") or ""
        return str(recipient.get("values", {}).get(key, "") or "")
    return re.sub(r"\{\{?\s*([A-Za-z0-9_]+)\s*\}?\}", repl, str(text or ""))


def create_send_job(conn, user, body):
    body = body or {}
    template_obj = meta.get_object_by_api(conn, "MessageTemplate", user["org_id"])
    segment_obj = meta.get_object_by_api(conn, "Segment", user["org_id"])
    job_obj = meta.get_object_by_api(conn, "SendJob", user["org_id"])
    if not template_obj or not segment_obj or not job_obj:
        raise ApiError(400, "The Marketing module is not installed for this tenant.")
    template = conn.execute("SELECT * FROM records WHERE id = ? AND object_id = ?", (str(body.get("template_id") or ""), template_obj["id"])).fetchone()
    if not template:
        raise ApiError(400, "Choose a message template.")
    segment = conn.execute("SELECT * FROM records WHERE id = ? AND object_id = ?", (str(body.get("segment_id") or ""), segment_obj["id"])).fetchone()
    if not segment:
        raise ApiError(400, "Choose a segment.")
    template_data = _loads(template["data"])
    if template_data.get("Active") is False:
        raise ApiError(400, "This message template is inactive.")
    campaign_id = str(body.get("campaign_id") or "").strip() or None
    if campaign_id:
        campaign_obj = meta.get_object_by_api(conn, "Campaign", user["org_id"])
        if not campaign_obj or not conn.execute("SELECT 1 FROM records WHERE id = ? AND object_id = ?", (campaign_id, campaign_obj["id"])).fetchone():
            raise ApiError(400, "Choose a valid campaign.")
    scheduled_for = str(body.get("scheduled_for") or "").strip()
    if scheduled_for:
        try:
            parsed = datetime.fromisoformat(scheduled_for.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            scheduled_for = parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            raise ApiError(400, "Scheduled time must be an ISO date and time.")
    else:
        scheduled_for = now_iso()
    if not body.get("approved", True):
        raise ApiError(400, "Approve the send before scheduling it.")
    idempotency_key = str(body.get("idempotency_key") or "").strip()
    if idempotency_key:
        for row in conn.execute("SELECT * FROM records WHERE object_id = ?", (job_obj["id"],)).fetchall():
            data = _loads(row["data"])
            if data.get("IdempotencyKey__c") == idempotency_key:
                return {"ok": True, "already_created": True, "job_id": row["id"], "status": data.get("Status")}
    send_job = record_service.create_record(conn, user, job_obj, {
        "TemplateId": template["id"], "CampaignId": campaign_id, "SegmentId": segment["id"],
        "Status": "Scheduled", "ScheduledFor": scheduled_for,
    }, system=False) if _can_create_send_job(conn, user, job_obj) else None
    if send_job is None:
        raise ApiError(403, "You do not have permission to create Send Jobs.")
    job_id = send_job["id"]
    if idempotency_key:
        _system_update(conn, user, job_obj, send_job, {"IdempotencyKey__c": idempotency_key})
    queued = record_service.enqueue_job(conn, user["org_id"], "marketing.send",
                                        {"send_job_id": job_id, "actor_id": user["id"]},
                                        dedupe_key=f"send:{job_id}", run_after=scheduled_for)
    audit.log_event(conn, user["org_id"], user["id"], "marketing.schedule", "SendJob", job_id,
                    f"Scheduled send job {meta.record_title('SendJob', _loads(send_job['data']))}")
    return {"ok": True, "already_created": False, "job_id": job_id, "queue_job_id": queued,
            "status": "Scheduled", "scheduled_for": scheduled_for}


def _can_create_send_job(conn, user, obj):
    return bool(security.effective_object_permission(conn, user, obj)["can_create"])


def process_send_job(conn, user, send_job_id):
    job_row, job_obj = _record_or_404(conn, user, send_job_id, "SendJob")
    perm = security.effective_object_permission(conn, user, job_obj)
    access = security.record_access(conn, user, job_obj, job_row, perm)
    if not access["can_read"]:
        raise ApiError(403, "You do not have access to this send job.")
    data = _loads(job_row["data"])
    if data.get("Status") == "Completed":
        return {"ok": True, "job_id": send_job_id, "status": "Completed", "already_completed": True}
    if data.get("Status") not in ("Scheduled", "Sending", "Failed"):
        raise ApiError(400, "Only scheduled or failed send jobs can run.")
    if str(data.get("Status")) == "Scheduled" and data.get("ScheduledFor") and data["ScheduledFor"] > now_iso() and not _force(user, conn):
        raise ApiError(400, "This send is scheduled for a later time.")
    template_obj = meta.get_object_by_api(conn, "MessageTemplate", user["org_id"])
    segment_obj = meta.get_object_by_api(conn, "Segment", user["org_id"])
    template = conn.execute("SELECT * FROM records WHERE id = ?", (data.get("TemplateId"),)).fetchone()
    segment = conn.execute("SELECT * FROM records WHERE id = ?", (data.get("SegmentId"),)).fetchone()
    if not template or not segment:
        record_service_fn = _set_send_status(conn, user, job_obj, job_row, "Failed", "Template or segment is missing.")
        raise ApiError(400, "Template or segment is missing.")
    template_data = _loads(template["data"])
    channel = template_data.get("Channel") or "Email"
    preview = preview_segment(conn, user, segment["id"])
    suppressed_emails = {r["email"].casefold() for r in preview["suppressed"]}
    audience = preview["eligible"] + preview["suppressed"]
    provider = provider_for(channel)
    sent = skipped = suppressed = failed = 0
    errors = []
    campaign_id = data.get("CampaignId")
    campaign_obj = meta.get_object_by_api(conn, "Campaign", user["org_id"])
    member_obj = meta.get_object_by_api(conn, "CampaignMember", user["org_id"])
    event_obj = meta.get_object_by_api(conn, "DeliveryEvent", user["org_id"])
    for recipient in audience:
        email = recipient["email"]
        key = email.casefold()
        consent = _consent_for(conn, user["org_id"], email, channel)
        if consent and consent.get("Status__c") in ("Unsubscribed", "Suppressed") or key in suppressed_emails:
            suppressed += 1
            continue
        subject = _render_template(template_data.get("Subject") or template_data.get("Name") or "", recipient)
        body_text = _render_template(template_data.get("Body") or "", recipient)
        try:
            result = provider.send(user["org_id"], send_job_id, email, subject, body_text)
        except Exception as exc:
            failed += 1
            errors.append(f"{email}: {exc}")
            continue
        sent += 1
        if event_obj:
            _record_delivery_event(conn, user, event_obj, job_row, recipient, "Sent",
                                   result.get("provider_message_id"), job_row["updated_at"])
        if member_obj and campaign_id:
            _upsert_campaign_member(conn, user, member_obj, campaign_id, recipient, "Sent")
    status = "Completed" if failed == 0 else ("Failed" if sent == 0 else "Completed")
    status_message = f"Sent {sent}, suppressed {suppressed}, skipped {skipped}, failed {failed}."
    if errors:
        status_message += " " + "; ".join(errors[:3])
    _system_update(conn, user, job_obj, job_row, {
        "Status": status, "StatusMessage": status_message[:500], "SentCount": sent,
        "SkippedCount": skipped, "SuppressedCount": suppressed, "FailedCount": failed,
    })
    audit.log_event(conn, user["org_id"], user["id"], "marketing.send", "SendJob", send_job_id, status_message)
    return {"ok": True, "job_id": send_job_id, "status": status, "sent": sent, "suppressed": suppressed,
            "skipped": skipped, "failed": failed, "status_message": status_message, "already_completed": False}


def _force(user, conn):
    return bool(user.get("_force_send"))


def _set_send_status(conn, user, job_obj, job_row, status, message):
    return _system_update(conn, user, job_obj, job_row, {"Status": status, "StatusMessage": message[:500]})


def _record_delivery_event(conn, user, event_obj, job_row, recipient, event_type, provider_event_id, occurred_at):
    if provider_event_id:
        for row in conn.execute("SELECT * FROM records WHERE object_id = ?", (event_obj["id"],)).fetchall():
            if _loads(row["data"]).get("ProviderEventId__c") == provider_event_id:
                return row, False
    record = record_service.create_record(conn, user, event_obj, {
        "JobId": job_row["id"],
        "Recipient__c": recipient["email"],
        "EventType__c": event_type,
        "ProviderEventId__c": provider_event_id or f"evt-{meta.new_id('x')}",
        "OccurredAt__c": occurred_at or now_iso(),
    }, system=True)
    return record, True


def _upsert_campaign_member(conn, user, member_obj, campaign_id, recipient, status):
    for row in conn.execute("SELECT * FROM records WHERE object_id = ?", (member_obj["id"],)).fetchall():
        data = _loads(row["data"])
        if data.get("CampaignId") != campaign_id:
            continue
        same = (recipient.get("id") and (data.get("LeadId") == recipient["id"] or data.get("ContactId") == recipient["id"])) or \
               (str(data.get("Email__c") or "").casefold() == str(recipient["email"]).casefold() and data.get("Email__c"))
        if same:
            if data.get("Status") in ("Unsubscribed", "Bounced"):
                return row
            if data.get("Status") != status and status not in ("Sent",):
                record_service.update_record(conn, user, member_obj, row, {"Status": status}, system=True)
            return row
    payload = {"CampaignId": campaign_id, "Status": status, "Email__c": recipient["email"]}
    if recipient.get("object_api") == "Lead":
        payload["LeadId"] = recipient["id"]
    elif recipient.get("object_api") == "Contact":
        payload["ContactId"] = recipient["id"]
    return record_service.create_record(conn, user, member_obj, payload, system=True)


def verify_webhook_signature(conn, org_id, raw_body, signature):
    secret = _webhook_secret(conn, org_id, create=False)
    if not secret or not signature:
        return False
    expected = hmac.new(secret.encode("utf-8"), raw_body or b"", hashlib.sha256).hexdigest()
    supplied = str(signature).strip().lower()
    if supplied.startswith("sha256="):
        supplied = supplied[7:]
    return hmac.compare_digest(expected, supplied)


def handle_email_webhook(conn, org_id, raw_body, signature, body):
    """Process a provider event: verify signature, map tenant, dedupe replay."""
    org = conn.execute("SELECT * FROM orgs WHERE id = ?", (org_id,)).fetchone()
    if not org:
        raise ApiError(404, "Tenant not found.")
    if not verify_webhook_signature(conn, org_id, raw_body, signature):
        raise ApiError(401, "Invalid webhook signature.")
    body = body if isinstance(body, dict) else {}
    events = body.get("events") if isinstance(body.get("events"), list) else [body]
    admin_row = conn.execute(
        """SELECT m.user_id FROM tenant_memberships m JOIN profiles p ON p.id = m.profile_id
           WHERE m.org_id = ? AND m.active = 1 AND p.is_admin = 1 ORDER BY m.created_at LIMIT 1""",
        (org_id,),
    ).fetchone()
    if not admin_row:
        raise ApiError(400, "Tenant has no active administrator.")
    user = security.load_user(conn, admin_row["user_id"], org_id)
    job_obj = meta.get_object_by_api(conn, "SendJob", org_id)
    event_obj = meta.get_object_by_api(conn, "DeliveryEvent", org_id)
    member_obj = meta.get_object_by_api(conn, "CampaignMember", org_id)
    if not job_obj or not event_obj:
        raise ApiError(400, "Marketing is not installed for this tenant.")
    results = []
    for event in events:
        if not isinstance(event, dict):
            continue
        job_id = str(event.get("job_id") or event.get("send_job_id") or "")
        recipient = str(event.get("recipient") or event.get("email") or "").strip().lower()
        event_type = str(event.get("type") or event.get("event_type") or "").strip()
        provider_event_id = str(event.get("id") or event.get("provider_event_id") or "").strip()
        occurred_at = str(event.get("occurred_at") or now_iso()).strip()
        allowed = ("Sent", "Delivered", "Opened", "Clicked", "Bounced", "Unsubscribed", "Failed")
        if event_type not in allowed:
            results.append({"event": event_type, "status": "rejected", "reason": "Unknown event type"})
            continue
        if not EMAIL_RE.match(recipient):
            results.append({"event": event_type, "status": "rejected", "reason": "Invalid recipient"})
            continue
        if not provider_event_id:
            provider_event_id = "hook-" + hashlib.sha256(f"{job_id}:{recipient}:{event_type}:{occurred_at}".encode()).hexdigest()[:20]
        job_row = conn.execute("SELECT * FROM records WHERE id = ? AND object_id = ?", (job_id, job_obj["id"])).fetchone()
        if not job_row:
            results.append({"event": event_type, "status": "rejected", "reason": "Unknown send job"})
            continue
        record, created = _record_delivery_event(conn, user, event_obj, job_row, {"email": recipient}, event_type,
                                                 provider_event_id, occurred_at if occurred_at else now_iso())
        if not created:
            results.append({"event": event_type, "recipient": recipient, "status": "duplicate", "event_id": record["id"]})
            continue
        job_data = _loads(job_row["data"])
        if event_type == "Unsubscribed":
            ensure_consent(conn, user, recipient, "Email", "Unsubscribed", "Provider webhook")
        elif event_type == "Bounced":
            ensure_consent(conn, user, recipient, "Email", "Suppressed", "Provider bounce")
        if member_obj and job_data.get("CampaignId"):
            for row in conn.execute("SELECT * FROM records WHERE object_id = ?", (member_obj["id"],)).fetchall():
                mdata = _loads(row["data"])
                if mdata.get("CampaignId") == job_data["CampaignId"] and str(mdata.get("Email__c") or "").casefold() == recipient:
                    if mdata.get("Status") not in ("Unsubscribed", "Bounced"):
                        new_status = {"Unsubscribed": "Unsubscribed", "Bounced": "Bounced", "Opened": "Opened", "Clicked": "Responded"}.get(event_type)
                        if new_status:
                            record_service.update_record(conn, user, member_obj, row, {"Status": new_status}, system=True)
        audit.log_event(conn, org_id, None, "marketing.event", "SendJob", job_id, f"Provider event {event_type} for {recipient}")
        results.append({"event": event_type, "recipient": recipient, "status": "recorded", "event_id": record["id"]})
    return {"ok": True, "processed": len(results), "results": results}


def process_jobs(conn, limit=20, now=None):
    """Run queued durable jobs. Returns a summary of each job attempt."""
    now = now or now_iso()
    rows = conn.execute(
        "SELECT * FROM jobs WHERE status = 'queued' AND run_after <= ? ORDER BY run_after, created_at LIMIT ?",
        (now, int(limit)),
    ).fetchall()
    results = []
    for row in rows:
        payload = _loads(row["payload"])
        attempts = int(row["attempts"]) + 1
        conn.execute("UPDATE jobs SET status = 'running', attempts = ?, updated_at = ? WHERE id = ?",
                     (attempts, now_iso(), row["id"]))
        try:
            handler = row["job_type"]
            if handler == "marketing.send":
                actor = security.load_user(conn, payload.get("actor_id") or "", row["org_id"])
                if not actor:
                    raise RuntimeError("Send job actor is not an active member of this tenant.")
                actor["_force_send"] = bool(payload.get("force"))
                results.append(process_send_job(conn, actor, payload["send_job_id"]))
            elif handler == "email.send":
                # Fake provider for workflow email actions. Real SMTP needs a configured provider.
                audit.log_event(conn, row["org_id"], payload.get("actor_id"), "email.send", "Job", row["id"],
                                f"Fake email to {payload.get('to')}: {payload.get('subject')}")
                results.append({"ok": True, "job_id": row["id"], "status": "completed", "to": payload.get("to")})
            else:
                raise RuntimeError(f"Unknown job type: {handler}")
            conn.execute("UPDATE jobs SET status = 'completed', last_error = '', updated_at = ? WHERE id = ?",
                         (now_iso(), row["id"]))
        except Exception as exc:
            if attempts >= int(row["max_attempts"]):
                conn.execute("UPDATE jobs SET status = 'failed', last_error = ?, updated_at = ? WHERE id = ?",
                             (str(exc)[:500], now_iso(), row["id"]))
            else:
                retry_at = iso_from_now(seconds=30 * attempts)
                conn.execute(
                    "UPDATE jobs SET status = 'queued', last_error = ?, run_after = ?, updated_at = ? WHERE id = ?",
                    (str(exc)[:500], retry_at, now_iso(), row["id"]),
                )
            results.append({"ok": False, "job_id": row["id"], "status": "failed" if attempts >= int(row["max_attempts"]) else "retry", "error": str(exc)})
    return results


def list_jobs(conn, org_id, limit=50):
    rows = conn.execute("SELECT * FROM jobs WHERE org_id = ? ORDER BY created_at DESC LIMIT ?", (org_id, int(limit))).fetchall()
    return [{"id": r["id"], "job_type": r["job_type"], "status": r["status"], "attempts": r["attempts"],
             "max_attempts": r["max_attempts"], "last_error": r["last_error"], "run_after": r["run_after"],
             "created_at": r["created_at"], "updated_at": r["updated_at"]} for r in rows]


def campaign_report(conn, user, campaign_id):
    campaign, campaign_obj = _record_or_404(conn, user, campaign_id, "Campaign")
    access = security.record_access(conn, user, campaign_obj, campaign,
                                    security.effective_object_permission(conn, user, campaign_obj))
    if not access["can_read"]:
        raise ApiError(403, "You do not have access to this campaign.")
    member_obj = meta.get_object_by_api(conn, "CampaignMember", user["org_id"])
    member_status = {}
    sourced_leads = []
    emails = set()
    if member_obj:
        for row in conn.execute("SELECT * FROM records WHERE object_id = ?", (member_obj["id"],)).fetchall():
            data = _loads(row["data"])
            if data.get("CampaignId") != campaign_id:
                continue
            member_status[data.get("Status") or "Unknown"] = member_status.get(data.get("Status") or "Unknown", 0) + 1
            if data.get("Email__c"):
                emails.add(str(data["Email__c"]).casefold())
            if data.get("LeadId"):
                lead = conn.execute("SELECT * FROM records WHERE id = ?", (data["LeadId"],)).fetchone()
                if lead:
                    ld = _loads(lead["data"])
                    if ld.get("Status") in ("Qualified", "Converted"):
                        sourced_leads.append({"id": lead["id"], "title": meta.record_title("Lead", ld), "status": ld.get("Status")})
    events_by_type = {}
    event_obj = meta.get_object_by_api(conn, "DeliveryEvent", user["org_id"])
    job_obj = meta.get_object_by_api(conn, "SendJob", user["org_id"])
    if event_obj and job_obj:
        job_ids = {row["id"] for row in conn.execute("SELECT * FROM records WHERE object_id = ?", (job_obj["id"],)).fetchall()
                   if _loads(row["data"]).get("CampaignId") == campaign_id}
        for row in conn.execute("SELECT * FROM records WHERE object_id = ?", (event_obj["id"],)).fetchall():
            data = _loads(row["data"])
            if data.get("JobId") in job_ids:
                etype = data.get("EventType__c") or "Unknown"
                events_by_type[etype] = events_by_type.get(etype, 0) + 1
    return {"campaign_id": campaign_id, "campaign_name": meta.record_title("Campaign", _loads(campaign["data"])),
            "member_status": member_status, "events": events_by_type, "sourced_leads": sourced_leads,
            "unique_recipients": len(emails)}


# ----------------------------------------------------------------- dashboards

def dashboard(conn, user):
    org_id = user["org_id"]
    result = {"sales": {}, "service": {}, "marketing": {}}

    def readable(api):
        obj = meta.get_object_by_api(conn, api, org_id)
        if not obj or obj["archived_at"]:
            return None, None, None, []
        perm, all_fields, visible, field_perms = meta.context_for_object(conn, user, obj)
        if not perm["can_read"]:
            return None, None, None, []
        rows = []
        for row in conn.execute("SELECT * FROM records WHERE object_id = ?", (obj["id"],)).fetchall():
            if security.record_access(conn, user, obj, row, perm)["can_read"]:
                rows.append((row, _loads(row["data"])))
        return obj, perm, {f["api_name"] for f in visible}, rows

    obj, perm, visible, rows = readable("Opportunity")
    if obj:
        by_stage, won, open_total = {}, 0.0, 0.0
        for _row, data in rows:
            stage = data.get("StageName") or "Unknown"
            by_stage[stage] = by_stage.get(stage, 0) + 1
            amount = data.get("Amount") if "Amount" in visible else None
            if isinstance(amount, (int, float)) and not isinstance(amount, bool):
                if stage == "Closed Won":
                    won += amount
                elif stage not in ("Closed Lost",):
                    open_total += amount
        result["sales"] = {"pipeline_by_stage": by_stage, "open_pipeline": round(open_total, 2),
                           "closed_won": round(won, 2), "amount_visible": "Amount" in visible}
    obj, perm, visible, rows = readable("Order")
    if obj:
        status = {}
        for _row, data in rows:
            status[data.get("Status") or "Unknown"] = status.get(data.get("Status") or "Unknown", 0) + 1
        result["sales"]["orders_by_status"] = status
    obj, perm, visible, rows = readable("Case")
    if obj:
        by_status, by_queue, overdue = {}, {}, 0
        now = now_iso()
        for _row, data in rows:
            st = data.get("Status") or "Unknown"
            by_status[st] = by_status.get(st, 0) + 1
            queue = data.get("Queue") or "Unassigned"
            by_queue[queue] = by_queue.get(queue, 0) + 1
            if st != "Closed" and data.get("SLA_ResolutionBy__c") and data["SLA_ResolutionBy__c"] < now:
                overdue += 1
        result["service"] = {"by_status": by_status, "by_queue": by_queue, "sla_overdue": overdue}
    obj, perm, visible, rows = readable("Campaign")
    if obj:
        campaigns = [{"id": row["id"], "name": meta.record_title("Campaign", data), "status": data.get("Status")} for row, data in rows]
        result["marketing"]["campaigns"] = len(campaigns)
        result["marketing"]["active_campaigns"] = sum(1 for c in campaigns if c["status"] == "In Progress")
    obj, perm, visible, rows = readable("SendJob")
    if obj:
        jobs = {"Scheduled": 0, "Completed": 0, "Failed": 0, "Sending": 0, "Draft": 0}
        for _row, data in rows:
            st = data.get("Status") or "Draft"
            jobs[st] = jobs.get(st, 0) + 1
        result["marketing"]["send_jobs"] = jobs
    return result


# --------------------------------------------------------------- customer 360

def customer_360(conn, user, account_id):
    account, account_obj = _record_or_404(conn, user, account_id, "Account")
    perm, all_fields, visible, field_perms = meta.context_for_object(conn, user, account_obj)
    access = security.record_access(conn, user, account_obj, account, perm)
    if not access["can_read"]:
        raise ApiError(403, "You do not have access to this account.")
    payload = meta.record_payload(conn, user, account_obj, visible, account, perm, access=access)
    settings_row = conn.execute("SELECT settings FROM orgs WHERE id = ?", (user["org_id"],)).fetchone()
    settings = _loads(settings_row["settings"]) if settings_row else {}
    installed_apps = settings.get("installed_apps") or []

    def related(api, lookup_field, target_ids, match_any=False):
        obj = meta.get_object_by_api(conn, api, user["org_id"])
        if not obj or obj["archived_at"]:
            return []
        o_perm, o_all, o_visible, o_perms = meta.context_for_object(conn, user, obj)
        if not o_perm["can_read"]:
            return []
        out = []
        for row in conn.execute("SELECT * FROM records WHERE object_id = ? ORDER BY updated_at DESC", (obj["id"],)).fetchall():
            if not security.record_access(conn, user, obj, row, o_perm)["can_read"]:
                continue
            data = _loads(row["data"])
            value = data.get(lookup_field)
            if (match_any and value in target_ids) or (not match_any and value == account_id):
                item = meta.record_payload(conn, user, obj, o_visible, row, o_perm)
                if item:
                    out.append(item)
        return out

    contacts = related("Contact", "AccountId", {account_id})
    contact_ids = {c["id"] for c in contacts}
    tabs = []

    def tab(key, label, app, records=None, extra=None):
        if app and app not in installed_apps:
            return
        entry = {"key": key, "label": label, "records": records or []}
        if extra:
            entry.update(extra)
        tabs.append(entry)

    tab("overview", "Overview", None, None, {"account": payload})
    tab("contacts", "Contacts", None, contacts)
    tab("sales", "Sales", "sales", None, {
        "opportunities": related("Opportunity", "AccountId", {account_id}),
        "quotes": related("Quote", "AccountId", {account_id}),
        "orders": related("Order", "AccountId", {account_id}),
        "assets": related("Asset", "AccountId", {account_id}),
    })
    if "service" in installed_apps:
        case_obj = meta.get_object_by_api(conn, "Case", user["org_id"])
        cases = related("Case", "AccountId", {account_id})
        case_ids = {c["id"] for c in cases}
        comments = []
        if case_ids and case_obj:
            comments = related("CaseComment", "CaseId", case_ids, match_any=True)
        tab("service", "Service", "service", cases, {"comments": comments})
    if "marketing" in installed_apps:
        member_obj = meta.get_object_by_api(conn, "CampaignMember", user["org_id"])
        members = []
        if member_obj:
            m_perm, m_all, m_visible, _ = meta.context_for_object(conn, user, member_obj)
            if m_perm["can_read"]:
                for row in conn.execute("SELECT * FROM records WHERE object_id = ? ORDER BY updated_at DESC", (member_obj["id"],)).fetchall():
                    if not security.record_access(conn, user, member_obj, row, m_perm)["can_read"]:
                        continue
                    data = _loads(row["data"])
                    if data.get("ContactId") in contact_ids or (data.get("AccountId") == account_id):
                        item = meta.record_payload(conn, user, member_obj, m_visible, row, m_perm)
                        if item:
                            members.append(item)
        tab("marketing", "Marketing", "marketing", members)
    return {"account_id": account_id, "title": payload["title"] if payload else "", "tabs": tabs,
            "installed_apps": installed_apps}
