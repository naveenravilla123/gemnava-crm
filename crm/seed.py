"""Seed two demo tenants with metadata, apps, users, and sample records.

Tenant A: Gemnava Inc. - Sales + Service for a computer reseller.
Tenant B: Harbor Facilities Co. - Marketing + a custom Facilities Operations app.

All demo users use the password "gemnava". Set GEMNAVA_SEED_DEMO=0 to skip demo
records for a clean production-style install (the default tenant is still made).
"""

import json
import os
from datetime import datetime, timedelta, timezone

from . import catalog
from . import metadata as meta
from . import platform
from . import records as record_service
from .auth import hash_password
from .database import now_iso

DEMO_PASSWORD = "gemnava"


def _ts(minutes_ago):
    return now_iso(datetime.now(timezone.utc) - timedelta(minutes=minutes_ago))


def _add_record(conn, org_id, rid, object_id, owner_id, data, minutes_ago, actor_id=None):
    actor_id = actor_id or owner_id
    created = _ts(minutes_ago + 43200)
    updated = _ts(minutes_ago)
    conn.execute(
        """
        INSERT INTO records
            (id, org_id, object_id, owner_id, data, created_by_id, updated_by_id, created_at, updated_at, version)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
        """,
        (rid, org_id, object_id, owner_id, json.dumps(data, ensure_ascii=False), actor_id, actor_id, created, updated),
    )


def _org_id(conn, api_name, org_id):
    row = meta.get_object_by_api(conn, api_name, org_id)
    return row["id"] if row else None


def _insert_membership(conn, user_id, org_id, profile_id, role_id, permission_set_ids=(), created=None):
    membership_id = "mem_" + user_id + ("" if org_id == "org_gemnava" else "_" + org_id)
    if conn.execute("SELECT 1 FROM tenant_memberships WHERE id = ?", (membership_id,)).fetchone():
        return
    conn.execute(
        """INSERT INTO tenant_memberships (id, user_id, org_id, profile_id, role_id, active, created_at)
           VALUES (?, ?, ?, ?, ?, 1, ?)""",
        (membership_id, user_id, org_id, profile_id, role_id, created or now_iso()),
    )
    for ps_id in permission_set_ids:
        conn.execute(
            "INSERT OR IGNORE INTO membership_permission_sets (membership_id, permission_set_id) VALUES (?, ?)",
            (membership_id, ps_id),
        )


def _seed_gemnava(conn, now):
    org_id = "org_gemnava"
    settings = {"installed_apps": ["sales", "service"], "email_provider": "fake"}
    conn.execute(
        """INSERT INTO orgs (id, name, created_at, slug, timezone, locale, currency, brand_color, logo_text, settings, status)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active')""",
        (org_id, "Gemnava Inc.", now, "gemnava-inc", "America/Los_Angeles", "en-US", "USD", "#2563eb", "G", json.dumps(settings)),
    )
    result = catalog.bootstrap_tenant(conn, org_id, ["sales", "service"], legacy=True)

    # Project__c is the original custom object example.
    project = meta.create_object_definition(
        conn, org_id, label="Project", plural_label="Projects", api_name="Project__c",
        kind="custom", description="Delivery projects linked to customer accounts. A custom object example.",
        owd="private", grant_hierarchy=True, is_system=False, sort_order=30,
    )
    for sort_order, (label, api, ftype, opts) in enumerate([
        ("Project Name", "Name", "text", {"required": True, "is_system": True}),
        ("Account", "AccountId", "lookup", {"reference_to": "Account"}),
        ("Status", "Status__c", "picklist", {"picklist_values": ["Planning", "In Progress", "On Hold", "Completed"]}),
        ("Budget", "Budget__c", "currency", {}),
        ("Margin (%)", "Margin__c", "percent", {}),
        ("Go-Live Date", "GoLiveDate__c", "date", {}),
        ("Description", "Description__c", "textarea", {}),
    ], start=1):
        if api == "Name":
            continue
        meta.create_field_definition(conn, project["id"], label=label, api_name=api, ftype=ftype,
                                     required=opts.get("required", False), unique_flag=False,
                                     reference_to=opts.get("reference_to"), picklist_values=opts.get("picklist_values"),
                                     sort_order=sort_order, description="", layout_object=project)
    catalog._apply_grant(conn, org_id, "permission_set", "ps_sales_ops", project["id"],
                         {"can_create": True, "can_read": True, "can_edit": True, "can_delete": True, "view_all": True})

    # Users: profile_admin, profile_sales, profile_service, ps_sales_ops, ps_service_lead come from bootstrap.
    users = [
        ("usr_jordan", "Jordan Lee", "admin@gemnava.demo", "role_ceo", "profile_admin", "Chief Executive Officer", ["ps_sales_ops"]),
        ("usr_alex", "Alex Morgan", "alex@gemnava.demo", "role_vp_sales", "profile_sales", "VP of Sales", ["ps_sales_ops"]),
        ("usr_maya", "Maya Chen", "maya@gemnava.demo", "role_sales_rep", "profile_sales", "Sales Representative", ["ps_sales_ops"]),
        ("usr_daniel", "Daniel Ortiz", "daniel@gemnava.demo", "role_sales_rep", "profile_sales", "Sales Representative", []),
        ("usr_priya", "Priya Nair", "priya@gemnava.demo", "role_service_agent", "profile_service", "Service Agent", ["ps_service_lead"]),
    ]
    conn.execute("UPDATE users SET is_platform_admin = 1 WHERE id = 'usr_jordan'") if False else None
    for user_id, name, email, role_id, profile_id, title, ps_ids in users:
        conn.execute(
            """INSERT INTO users (id, org_id, name, email, password_hash, role_id, profile_id, active, created_at, title, is_platform_admin)
               VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)""",
            (user_id, org_id, name, email, hash_password(DEMO_PASSWORD), role_id, profile_id, now, title,
             1 if user_id == "usr_jordan" else 0),
        )
        _insert_membership(conn, user_id, org_id, profile_id, role_id, ps_ids, now)

    # ---------------- Accounts, Contacts, Opportunities, Cases (original demo data)
    acc, con, opp, case = "obj_account", "obj_contact", "obj_opportunity", "obj_case"
    _add_record(conn, org_id, "acc_northwind", acc, "usr_maya", {
        "Name": "Northwind Traders", "Industry": "Retail", "Tier__c": "Enterprise", "Type": "Customer",
        "AnnualRevenue": 4500000, "Employees": 320, "Phone": "+1 (415) 555-0142",
        "Website": "https://northwind.example",
        "Description": "National retail chain expanding point-of-sale and loyalty systems across 48 stores.",
    }, 1800)
    _add_record(conn, org_id, "acc_acme", acc, "usr_daniel", {
        "Name": "Acme Robotics", "Industry": "Manufacturing", "Tier__c": "Strategic", "Type": "Customer",
        "AnnualRevenue": 12000000, "Employees": 480, "Phone": "+1 (312) 555-0188",
        "Website": "https://acmerobotics.example",
        "Description": "Industrial robotics maker. Warehouse automation program is underway.",
    }, 2400)
    _add_record(conn, org_id, "acc_lakeside", acc, "usr_alex", {
        "Name": "Lakeside Health", "Industry": "Healthcare", "Tier__c": "Enterprise", "Type": "Prospect",
        "AnnualRevenue": 8200000, "Employees": 210, "Phone": "+1 (206) 555-0119",
        "Website": "https://lakesidehealth.example",
        "Description": "Regional hospital network evaluating patient engagement tools.",
    }, 3000)
    _add_record(conn, org_id, "acc_summit", acc, "usr_maya", {
        "Name": "Summit Retail Group", "Industry": "Retail", "Tier__c": "Mid-Market", "Type": "Prospect",
        "AnnualRevenue": 2100000, "Employees": 95, "Phone": "+1 (720) 555-0164",
        "Website": "https://summitretail.example",
        "Description": "Growing specialty retailer with 22 locations in the Mountain West.",
    }, 3600)
    _add_record(conn, org_id, "acc_blueharbor", acc, "usr_daniel", {
        "Name": "Blue Harbor Logistics", "Industry": "Other", "Tier__c": "SMB", "Type": "Customer",
        "AnnualRevenue": 5600000, "Employees": 260, "Phone": "+1 (617) 555-0175",
        "Website": "https://blueharbor.example",
        "Description": "Freight and fleet services company. Looking to replace spreadsheets with a CRM.",
    }, 4200)

    _add_record(conn, org_id, "con_elena", con, "usr_maya", {
        "FirstName": "Elena", "LastName": "Park", "AccountId": "acc_northwind",
        "Title": "VP of Store Operations", "Email": "elena.park@northwind.example", "Phone": "+1 (415) 555-0143",
    }, 1500)
    _add_record(conn, org_id, "con_marcus", con, "usr_maya", {
        "FirstName": "Marcus", "LastName": "Reed", "AccountId": "acc_northwind",
        "Title": "IT Director", "Email": "marcus.reed@northwind.example", "Phone": "+1 (415) 555-0144",
    }, 1400)
    _add_record(conn, org_id, "con_sofia", con, "usr_daniel", {
        "FirstName": "Sofia", "LastName": "Alvarez", "AccountId": "acc_acme",
        "Title": "Operations Manager", "Email": "sofia.alvarez@acmerobotics.example", "Phone": "+1 (312) 555-0189",
    }, 1300)
    _add_record(conn, org_id, "con_james", con, "usr_alex", {
        "FirstName": "James", "LastName": "Okafor", "AccountId": "acc_lakeside",
        "Title": "Chief Information Officer", "Email": "james.okafor@lakesidehealth.example", "Phone": "+1 (206) 555-0120",
    }, 1200)
    _add_record(conn, org_id, "con_hannah", con, "usr_maya", {
        "FirstName": "Hannah", "LastName": "Kim", "AccountId": "acc_summit",
        "Title": "Head of Digital", "Email": "hannah.kim@summitretail.example", "Phone": "+1 (720) 555-0165",
    }, 1100)
    _add_record(conn, org_id, "con_liam", con, "usr_daniel", {
        "FirstName": "Liam", "LastName": "Foster", "AccountId": "acc_blueharbor",
        "Title": "VP of Customer Experience", "Email": "liam.foster@blueharbor.example", "Phone": "+1 (617) 555-0176",
    }, 1000)

    _add_record(conn, org_id, "opp_northwind_pos", opp, "usr_maya", {
        "Name": "Northwind - POS Rollout", "AccountId": "acc_northwind", "StageName": "Proposal",
        "Amount": 180000, "CloseDate": "2027-01-15", "Probability": 60,
        "Description": "Replace legacy checkout terminals in 48 stores.",
    }, 60)
    _add_record(conn, org_id, "opp_northwind_loyalty", opp, "usr_maya", {
        "Name": "Northwind - Loyalty Add-on", "AccountId": "acc_northwind", "StageName": "Qualification",
        "Amount": 45000, "CloseDate": "2027-02-20", "Probability": 30,
        "Description": "Add loyalty points and rewards to the new POS platform.",
    }, 300)
    _add_record(conn, org_id, "opp_acme_warehouse", opp, "usr_daniel", {
        "Name": "Acme - Warehouse Automation", "AccountId": "acc_acme", "StageName": "Negotiation",
        "Amount": 320000, "CloseDate": "2027-01-20", "Probability": 75,
        "Description": "Final pricing review for the automated picking line.",
    }, 120)
    _add_record(conn, org_id, "opp_lakeside_portal", opp, "usr_alex", {
        "Name": "Lakeside - Patient Portal", "AccountId": "acc_lakeside", "StageName": "Closed Won",
        "Amount": 240000, "CloseDate": "2026-11-28", "Probability": 100,
        "Description": "Signed in November. Implementation starts in January.",
    }, 2000)
    _add_record(conn, org_id, "opp_summit_analytics", opp, "usr_maya", {
        "Name": "Summit - Store Analytics", "AccountId": "acc_summit", "StageName": "Prospecting",
        "Amount": 95000, "CloseDate": "2027-03-10", "Probability": 20,
        "Description": "Early discovery on store performance dashboards.",
    }, 90)
    _add_record(conn, org_id, "opp_blueharbor_crm", opp, "usr_daniel", {
        "Name": "Blue Harbor - Fleet CRM", "AccountId": "acc_blueharbor", "StageName": "Proposal",
        "Amount": 150000, "CloseDate": "2027-02-05", "Probability": 55,
        "Description": "Proposal sent to replace spreadsheets across the dispatch team.",
    }, 600)

    _add_record(conn, org_id, "case_pos_offline", case, "usr_priya", {
        "Subject": "POS terminal offline at Store 12", "CaseNumber": "CS-00001", "AccountId": "acc_northwind",
        "ContactId": "con_elena", "Status": "Escalated", "Priority": "High", "Origin": "Phone", "Queue": "Support",
        "AssignedTo": "usr_priya", "SLA_ResponseBy__c": "2026-12-23T20:00:00Z", "SLA_ResolutionBy__c": "2026-12-24T18:00:00Z",
        "Description": "Store manager reports the main checkout terminal will not connect. A backup terminal is active.",
    }, 15)
    _add_record(conn, org_id, "case_password", case, "usr_priya", {
        "Subject": "Cannot reset loyalty portal password", "CaseNumber": "CS-00002", "AccountId": "acc_northwind",
        "ContactId": "con_marcus", "Status": "Working", "Priority": "Medium", "Origin": "Email", "Queue": "Support",
        "AssignedTo": "usr_priya", "SLA_ResponseBy__c": "2026-12-24T02:00:00Z", "SLA_ResolutionBy__c": "2026-12-26T02:00:00Z",
        "Description": "Password reset link expires before the customer can complete the form.",
    }, 45)
    _add_record(conn, org_id, "case_invoice_logo", case, "usr_priya", {
        "Subject": "Invoice PDF missing company logo", "CaseNumber": "CS-00003", "AccountId": "acc_acme",
        "ContactId": "con_sofia", "Status": "New", "Priority": "Low", "Origin": "Web", "Queue": "Billing",
        "SLA_ResponseBy__c": "2026-12-25T18:00:00Z", "SLA_ResolutionBy__c": "2026-12-28T18:00:00Z",
        "Description": "Invoices generated this week show a blank header instead of the Acme Robotics logo.",
    }, 400)
    _add_record(conn, org_id, "case_duplicate_contacts", case, "usr_priya", {
        "Subject": "Duplicate contacts after data import", "CaseNumber": "CS-00004", "AccountId": "acc_summit",
        "ContactId": "con_hannah", "Status": "Closed", "Priority": "Low", "Origin": "Email", "Queue": "Support",
        "AssignedTo": "usr_priya", "ResolvedAt": "2026-12-20T17:00:00Z",
        "Description": "Import job created duplicate contact rows. Merged and the import mapping was corrected.",
    }, 5000)
    _add_record(conn, org_id, "case_sso_setup", case, "usr_priya", {
        "Subject": "Request for patient portal SSO setup", "CaseNumber": "CS-00005", "AccountId": "acc_lakeside",
        "ContactId": "con_james", "Status": "New", "Priority": "Medium", "Origin": "Phone", "Queue": "Support",
        "SLA_ResponseBy__c": "2026-12-24T01:00:00Z", "SLA_ResolutionBy__c": "2026-12-26T01:00:00Z",
        "Description": "Customer wants single sign-on enabled for the patient portal pilot.",
    }, 75)

    # Projects
    prj = _org_id(conn, "Project__c", org_id)
    _add_record(conn, org_id, "prj_northwind_refresh", prj, "usr_maya", {
        "Name": "Northwind Store Refresh", "AccountId": "acc_northwind", "Status__c": "Planning",
        "Budget__c": 120000, "Margin__c": 22.5, "GoLiveDate__c": "2027-04-01",
        "Description__c": "Hardware refresh for the first 12 stores.",
    }, 240)
    _add_record(conn, org_id, "prj_acme_pilot", prj, "usr_alex", {
        "Name": "Acme Pilot Line", "AccountId": "acc_acme", "Status__c": "In Progress",
        "Budget__c": 85000, "Margin__c": 18, "GoLiveDate__c": "2027-02-15",
        "Description__c": "Pilot automation line with weekly status reviews.",
    }, 480)
    _add_record(conn, org_id, "prj_lakeside_phase2", prj, "usr_alex", {
        "Name": "Lakeside Portal Phase 2", "AccountId": "acc_lakeside", "Status__c": "Completed",
        "Budget__c": 65000, "Margin__c": 30, "GoLiveDate__c": "2026-12-01",
        "Description__c": "Second phase of the patient portal rollout. Closed on time.",
    }, 1500)

    # ---------------- Sales demo data: leads, products, quotes, orders, assets
    lead = _org_id(conn, "Lead", org_id)
    _add_record(conn, org_id, "lead_cascade", lead, "usr_maya", {
        "FirstName": "Dana", "LastName": "Whitfield", "Company": "Cascade Coffee", "Title": "Retail Director",
        "Status": "New", "LeadSource": "Web", "Email": "dana.whitfield@cascadecoffee.example", "Phone": "+1 (503) 555-0111",
        "Description": "Wants POS terminals for 15 new cafes.",
    }, 30)
    _add_record(conn, org_id, "lead_harborpoint", lead, "usr_alex", {
        "FirstName": "Owen", "LastName": "Brooks", "Company": "Harbor Point Clinics", "Title": "Practice Manager",
        "Status": "Working", "LeadSource": "Referral", "Email": "owen.brooks@harborpoint.example", "Phone": "+1 (207) 555-0122",
        "Description": "Needs front-desk checkout and loyalty for four clinics.",
    }, 180)

    product = _org_id(conn, "Product", org_id)
    for rid, data, ago in [
        ("prod_pos", {"Name": "Retail POS Terminal", "ProductCode": "POS-100", "Family": "Hardware", "UnitPrice": 1200,
                      "Active": True, "TrackSerial": True, "WarrantyMonths": 24, "Description": "All-in-one touch terminal."}, 9000),
        ("prod_scanner", {"Name": "Barcode Scanner", "ProductCode": "SCAN-20", "Family": "Hardware", "UnitPrice": 250,
                          "Active": True, "TrackSerial": True, "WarrantyMonths": 12, "Description": "Wireless handheld scanner."}, 8900),
        ("prod_install", {"Name": "Onsite Installation", "ProductCode": "SVC-INSTALL", "Family": "Service", "UnitPrice": 500,
                          "Active": True, "TrackSerial": False, "WarrantyMonths": 0, "Description": "Per-store installation and training."}, 8800),
        ("prod_loyalty", {"Name": "Loyalty Suite License", "ProductCode": "LIC-LOYALTY", "Family": "Software", "UnitPrice": 5000,
                          "Active": True, "TrackSerial": False, "WarrantyMonths": 12, "Description": "Annual loyalty platform license."}, 8700),
    ]:
        _add_record(conn, org_id, rid, product, "usr_jordan", data, ago)

    pbe = _org_id(conn, "PricebookEntry", org_id)
    _add_record(conn, org_id, "pbe_pos", pbe, "usr_jordan", {"Name": "Standard Price - Retail POS Terminal", "ProductId": "prod_pos", "UnitPrice": 1200, "Active": True}, 8600)
    _add_record(conn, org_id, "pbe_scanner", pbe, "usr_jordan", {"Name": "Standard Price - Barcode Scanner", "ProductId": "prod_scanner", "UnitPrice": 250, "Active": True}, 8500)

    quote, qli = _org_id(conn, "Quote", org_id), _org_id(conn, "QuoteLineItem", org_id)
    _add_record(conn, org_id, "quote_northwind", quote, "usr_maya", {
        "Name": "Northwind POS Quote", "OpportunityId": "opp_northwind_pos", "AccountId": "acc_northwind",
        "Status": "Draft", "ValidUntil": "2027-01-10", "DiscountPercent": 5, "Subtotal": 13000, "Total": 12350,
    }, 55)
    _add_record(conn, org_id, "qli_northwind_pos", qli, "usr_maya", {
        "Name": "QL-00001", "QuoteId": "quote_northwind", "ProductId": "prod_pos", "Quantity": 10, "UnitPrice": 1200, "LineTotal": 12000,
    }, 54)
    _add_record(conn, org_id, "qli_northwind_scanner", qli, "usr_maya", {
        "Name": "QL-00002", "QuoteId": "quote_northwind", "ProductId": "prod_scanner", "Quantity": 4, "UnitPrice": 250, "LineTotal": 1000,
    }, 53)
    conn.execute("UPDATE autonumbers SET next_value = 3 WHERE object_id = ?", (qli,))

    order, oi, asset = _org_id(conn, "Order", org_id), _org_id(conn, "OrderItem", org_id), _org_id(conn, "Asset", org_id)
    _add_record(conn, org_id, "order_lakeside", order, "usr_alex", {
        "Name": "Lakeside Portal Order", "AccountId": "acc_lakeside", "Status": "Draft", "OrderDate": "2026-12-01",
        "Total": 2400, "Description": "Two POS terminals for the patient portal pilot.",
    }, 1900)
    _add_record(conn, org_id, "oi_lakeside_pos", oi, "usr_alex", {
        "Name": "OI-00001", "OrderId": "order_lakeside", "ProductId": "prod_pos", "Quantity": 2, "UnitPrice": 1200,
        "LineTotal": 2400, "ShippedQuantity": 0,
    }, 1899)
    _add_record(conn, org_id, "asset_lakeside_pos", asset, "usr_alex", {
        "Name": "Retail POS Terminal LKS-POS-0001", "SerialNumber": "LKS-POS-0001", "ProductId": "prod_pos",
        "AccountId": "acc_lakeside", "OrderId": "order_lakeside", "OrderItemId": "oi_lakeside_pos",
        "PurchasedDate": "2026-12-02", "WarrantyEndDate": "2028-12-02", "Status": "Active",
    }, 1880)
    conn.execute("UPDATE autonumbers SET next_value = 2 WHERE object_id IN (?, ?)", (oi, qli))

    # ---------------- Service demo data
    comment, kb = _org_id(conn, "CaseComment", org_id), _org_id(conn, "KnowledgeArticle", org_id)
    _add_record(conn, org_id, "cc_pos_1", comment, "usr_priya", {
        "Name": "CC-00001", "CaseId": "case_pos_offline", "Body": "Remote diagnostics started. Router link looks down at Store 12.",
        "IsPublished": True,
    }, 10)
    _add_record(conn, org_id, "kb_password_reset", kb, "usr_priya", {
        "Name": "Fix an expired password reset link", "Summary": "Ask the customer to request a new link and clear the old email.",
        "Body": "1. Confirm the email address. 2. Send a new reset link. 3. Ask the customer to use the link within 30 minutes.",
        "Status": "Published", "ArticleNumber": "KB-0001",
    }, 6000)
    _add_record(conn, org_id, "kb_pos_offline", kb, "usr_priya", {
        "Name": "POS terminal offline troubleshooting", "Summary": "Check power, network, and the store router.",
        "Body": "1. Check the terminal power light. 2. Test the store router. 3. Restart the terminal and confirm the connection.",
        "Status": "Published", "ArticleNumber": "KB-0002",
    }, 5900)
    conn.execute("UPDATE autonumbers SET next_value = 2 WHERE object_id = ?", (comment,))

    # Manual share: Northwind Traders is owned by Maya. Daniel receives Edit through a manual share.
    conn.execute(
        "INSERT INTO record_shares (record_id, user_id, access, created_at) VALUES (?, ?, ?, ?)",
        ("acc_northwind", "usr_daniel", "edit", now),
    )

    # A validation rule and a published automation show the rules engine on the demo tenant.
    platform.save_validation_rule(conn, meta.get_object_by_id(conn, opp), {
        "name": "Closed deals need an amount", "formula": "AND(StageName = 'Closed Won', ISBLANK(Amount))",
        "error_message": "Closed Won opportunities need an Amount.", "active": True,
    })
    platform.save_automation(conn, meta.get_object_by_id(conn, case), {
        "name": "Escalated cases join the Support queue",
        "trigger": "before_save",
        "condition": "Status = 'Escalated'",
        "actions": [{"type": "field_update", "field": "Queue", "value": "Support"}],
        "status": "published",
    })
    return result


def _seed_harbor(conn, now):
    org_id = "org_harbor"
    settings = {"installed_apps": ["marketing", "facilities"], "email_provider": "fake"}
    conn.execute(
        """INSERT INTO orgs (id, name, created_at, slug, timezone, locale, currency, brand_color, logo_text, settings, status)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active')""",
        (org_id, "Harbor Facilities Co.", now, "harbor-facilities", "America/New_York", "en-US", "USD", "#059669", "HF", json.dumps(settings)),
    )
    result = catalog.bootstrap_tenant(conn, org_id, ["marketing", "facilities"], legacy=False)

    # Jordan also administers Harbor. Noah is the marketing user for this client.
    _insert_membership(conn, "usr_jordan", org_id, result["profiles"]["admin"], result["roles"]["ceo"], [], now)
    conn.execute(
        """INSERT INTO users (id, org_id, name, email, password_hash, role_id, profile_id, active, created_at, title)
           VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)""",
        ("usr_noah", org_id, "Noah Williams", "noah@harbor.demo", hash_password(DEMO_PASSWORD),
         result["roles"]["marketing_manager"], result["profiles"]["marketing"], now, "Marketing Manager"),
    )
    _insert_membership(conn, "usr_noah", org_id, result["profiles"]["marketing"], result["roles"]["marketing_manager"],
                       [result["permission_sets"]["marketing_manager"]], now)

    account = _org_id(conn, "Account", org_id)
    contact = _org_id(conn, "Contact", org_id)
    lead = _org_id(conn, "Lead", org_id)
    _add_record(conn, org_id, "harbor_acc_towers", account, "usr_noah", {
        "Name": "Harbor Towers", "Industry": "Other", "Type": "Customer", "AnnualRevenue": 3500000,
        "Employees": 60, "Phone": "+1 (212) 555-0101", "Website": "https://harbortowers.example",
        "Description": "Residential tower managed by Harbor Facilities.",
    }, 700)
    _add_record(conn, org_id, "harbor_acc_clinic", account, "usr_noah", {
        "Name": "Seaport Medical Group", "Industry": "Healthcare", "Type": "Prospect", "AnnualRevenue": 1800000,
        "Employees": 45, "Phone": "+1 (212) 555-0102", "Website": "https://seaportmedical.example",
        "Description": "Multi-site clinic group evaluating facilities support.",
    }, 650)
    _add_record(conn, org_id, "harbor_con_elena", contact, "usr_noah", {
        "FirstName": "Elena", "LastName": "Ruiz", "AccountId": "harbor_acc_towers",
        "Title": "Building Manager", "Email": "elena.ruiz@harbortowers.example", "Phone": "+1 (212) 555-0103",
    }, 600)
    _add_record(conn, org_id, "harbor_con_sam", contact, "usr_noah", {
        "FirstName": "Sam", "LastName": "Patel", "AccountId": "harbor_acc_clinic",
        "Title": "Operations Lead", "Email": "sam.patel@seaportmedical.example", "Phone": "+1 (212) 555-0104",
    }, 580)
    _add_record(conn, org_id, "harbor_lead_tessa", lead, "usr_noah", {
        "FirstName": "Tessa", "LastName": "Grant", "Company": "BrightMart Stores", "Status": "Working",
        "LeadSource": "Event", "Email": "tessa.grant@brightmart.example", "Phone": "+1 (212) 555-0105",
        "Description": "Asked about winter webinar on store maintenance.",
    }, 500)

    campaign = _org_id(conn, "Campaign", org_id)
    _add_record(conn, org_id, "harbor_campaign_webinar", campaign, "usr_noah", {
        "Name": "Winter Facilities Webinar", "Type": "Webinar", "Status": "In Progress",
        "StartDate": "2026-12-20", "EndDate": "2027-01-15", "Budget": 2500,
        "Description": "Email campaign to contacts and qualified leads.",
    }, 400)
    member = _org_id(conn, "CampaignMember", org_id)
    _add_record(conn, org_id, "harbor_member_elena", member, "usr_noah", {
        "Name": "CM-00001", "CampaignId": "harbor_campaign_webinar", "ContactId": "harbor_con_elena",
        "Status": "Targeted", "Email__c": "elena.ruiz@harbortowers.example",
    }, 390)
    conn.execute("UPDATE autonumbers SET next_value = 2 WHERE object_id = ?", (member,))

    segment = _org_id(conn, "Segment", org_id)
    _add_record(conn, org_id, "harbor_segment_contacts", segment, "usr_noah", {
        "Name": "All Contacts", "Description": "Every readable contact with a valid email.",
        "Criteria": "TRUE", "SourceObject": "Contact", "Active": True,
    }, 380)
    _add_record(conn, org_id, "harbor_segment_leads", segment, "usr_noah", {
        "Name": "Working Leads", "Description": "Leads that are working or qualified.",
        "Criteria": "OR(Status = 'Working', Status = 'Qualified')", "SourceObject": "Lead", "Active": True,
    }, 370)

    consent = _org_id(conn, "Consent", org_id)
    _add_record(conn, org_id, "harbor_consent_elena", consent, "usr_noah", {
        "Name": "CN-00001", "Email__c": "elena.ruiz@harbortowers.example", "Channel__c": "Email",
        "Status__c": "Subscribed", "Source__c": "Web form", "ContactId": "harbor_con_elena",
    }, 360)
    conn.execute("UPDATE autonumbers SET next_value = 2 WHERE object_id = ?", (consent,))

    template = _org_id(conn, "MessageTemplate", org_id)
    _add_record(conn, org_id, "harbor_template_webinar", template, "usr_noah", {
        "Name": "Winter Webinar Invite", "Subject": "Join our winter facilities webinar",
        "Body": "Hi {name}, join our winter webinar on January 10. Reply to this email to save your seat.",
        "Channel": "Email", "Active": True,
    }, 350)

    work_order = _org_id(conn, "Work_Order__c", org_id)
    _add_record(conn, org_id, "harbor_wo_boiler", work_order, "usr_noah", {
        "Name": "Boiler annual inspection", "AccountId": "harbor_acc_towers", "Status__c": "Open",
        "Priority__c": "High", "ScheduledDate__c": "2027-01-08", "ExpiryDate__c": "2027-06-30", "Cost__c": 850,
        "Notes__c": "Schedule with building manager. Access after 9 AM.",
    }, 300)
    _add_record(conn, org_id, "harbor_wo_hvac", work_order, "usr_noah", {
        "Name": "HVAC filter replacement", "AccountId": "harbor_acc_clinic", "Status__c": "Scheduled",
        "Priority__c": "Medium", "ScheduledDate__c": "2026-12-29", "ExpiryDate__c": "2027-03-31", "Cost__c": 320,
        "Notes__c": "Replace filters in all four clinic zones.",
    }, 250)
    return result


def seed_database(conn):
    """Insert demo tenants once. Return True when rows were added."""
    if conn.execute("SELECT COUNT(*) AS n FROM orgs").fetchone()["n"] > 0:
        return False
    now = now_iso()
    try:
        _seed_gemnava(conn, now)
        if os.environ.get("GEMNAVA_SEED_DEMO", "1") != "0":
            _seed_harbor(conn, now)
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise


def upgrade_existing_tenants(conn):
    """Backfill apps, layouts, and memberships for tenants created by older builds."""
    upgraded = []
    for org in conn.execute("SELECT * FROM orgs").fetchall():
        has_apps = conn.execute("SELECT 1 FROM apps WHERE org_id = ? LIMIT 1", (org["id"],)).fetchone()
        platform.backfill_default_layouts(conn, org["id"])
        if not has_apps:
            try:
                settings = json.loads(org["settings"] or "{}")
            except (TypeError, ValueError):
                settings = {}
            apps = settings.get("installed_apps") or ["sales", "service"]
            catalog.bootstrap_tenant(conn, org["id"], apps, legacy=False)
            settings["installed_apps"] = apps
            conn.execute("UPDATE orgs SET settings = ? WHERE id = ?", (json.dumps(settings), org["id"]))
            upgraded.append(org["slug"] or org["id"])
    conn.commit()
    return upgraded
