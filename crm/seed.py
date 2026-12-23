"""Seed a demo organization with standard objects, a custom object, and sample data.

All demo users use the password "gemnava".
"""

import json
from datetime import datetime, timedelta, timezone

from .auth import hash_password
from .database import now_iso

DEMO_PASSWORD = "gemnava"


def _ts(minutes_ago):
    return now_iso(datetime.now(timezone.utc) - timedelta(minutes=minutes_ago))


def _add_field(conn, fid, object_id, api_name, label, ftype, sort, required=False,
               unique=False, reference_to=None, picklist_values=None, is_system=False):
    conn.execute(
        """
        INSERT INTO fields
            (id, object_id, api_name, label, type, required, unique_flag,
             reference_to, picklist_values, sort_order, is_system)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            fid,
            object_id,
            api_name,
            label,
            ftype,
            1 if required else 0,
            1 if unique else 0,
            reference_to,
            json.dumps(picklist_values) if picklist_values is not None else None,
            sort,
            1 if is_system else 0,
        ),
    )


def _grant(conn, subject_type, subject_id, object_id, create=0, read=0, edit=0, delete=0,
           view_all=0, modify_all=0, no_read=(), no_edit=()):
    conn.execute(
        """
        INSERT INTO object_permissions
            (subject_type, subject_id, object_id, can_create, can_read, can_edit,
             can_delete, view_all, modify_all)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (subject_type, subject_id, object_id, create, read, edit, delete, view_all, modify_all),
    )
    fields = conn.execute(
        "SELECT id, api_name FROM fields WHERE object_id = ?", (object_id,)
    ).fetchall()
    for field in fields:
        field_read = 0 if field["api_name"] in no_read else 1
        field_edit = 1 if (edit and field_read and field["api_name"] not in no_edit) else 0
        conn.execute(
            """
            INSERT INTO field_permissions
                (subject_type, subject_id, field_id, can_read, can_edit)
            VALUES (?, ?, ?, ?, ?)
            """,
            (subject_type, subject_id, field["id"], field_read, field_edit),
        )


def _add_record(conn, rid, object_id, owner_id, data, minutes_ago, actor_id=None):
    actor_id = actor_id or owner_id
    created = _ts(minutes_ago + 43200)
    updated = _ts(minutes_ago)
    conn.execute(
        """
        INSERT INTO records
            (id, object_id, owner_id, data, created_by_id, updated_by_id, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (rid, object_id, owner_id, json.dumps(data, ensure_ascii=False), actor_id, actor_id, created, updated),
    )


def seed_database(conn):
    """Insert the demo organization once. Return True when rows were added."""
    if conn.execute("SELECT COUNT(*) AS n FROM orgs").fetchone()["n"] > 0:
        return False

    now = now_iso()
    try:
        # ---------- Organization, roles, profiles, permission sets ----------
        conn.execute("INSERT INTO orgs (id, name, created_at) VALUES (?, ?, ?)",
                     ("org_gemnava", "Gemnava Inc.", now))

        roles = [
            ("role_ceo", "CEO", None),
            ("role_vp_sales", "VP of Sales", "role_ceo"),
            ("role_sales_rep", "Sales Representative", "role_vp_sales"),
            ("role_vp_service", "VP of Service", "role_ceo"),
            ("role_service_agent", "Service Agent", "role_vp_service"),
        ]
        for role_id, name, parent_id in roles:
            conn.execute(
                "INSERT INTO roles (id, org_id, name, parent_id) VALUES (?, ?, ?, ?)",
                (role_id, "org_gemnava", name, parent_id),
            )

        profiles = [
            ("profile_sales", "Sales User", "Works with accounts, contacts, and opportunities.", 0),
            ("profile_service", "Service Agent", "Works with service cases and customer records.", 0),
            ("profile_readonly", "Read Only", "Can view records but cannot change them.", 0),
            ("profile_admin", "System Administrator", "Full access to setup and all records. Cannot be restricted.", 1),
        ]
        for profile_id, name, description, is_admin in profiles:
            conn.execute(
                "INSERT INTO profiles (id, org_id, name, description, is_admin) VALUES (?, ?, ?, ?, ?)",
                (profile_id, "org_gemnava", name, description, is_admin),
            )

        permission_sets = [
            ("ps_sales_ops", "Sales Operations", "Adds delete rights and access to the Project custom object."),
            ("ps_service_lead", "Service Team Lead", "Adds View All on cases, accounts, and contacts for service leads."),
        ]
        for ps_id, name, description in permission_sets:
            conn.execute(
                "INSERT INTO permission_sets (id, org_id, name, description) VALUES (?, ?, ?, ?)",
                (ps_id, "org_gemnava", name, description),
            )

        # ---------- Users (one password per user, unique salt) ----------
        users = [
            ("usr_jordan", "Jordan Lee", "admin@gemnava.demo", "role_ceo", "profile_admin"),
            ("usr_alex", "Alex Morgan", "alex@gemnava.demo", "role_vp_sales", "profile_sales"),
            ("usr_maya", "Maya Chen", "maya@gemnava.demo", "role_sales_rep", "profile_sales"),
            ("usr_daniel", "Daniel Ortiz", "daniel@gemnava.demo", "role_sales_rep", "profile_sales"),
            ("usr_priya", "Priya Nair", "priya@gemnava.demo", "role_service_agent", "profile_service"),
        ]
        for user_id, name, email, role_id, profile_id in users:
            conn.execute(
                """
                INSERT INTO users
                    (id, org_id, name, email, password_hash, role_id, profile_id, active, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (user_id, "org_gemnava", name, email, hash_password(DEMO_PASSWORD), role_id, profile_id, now),
            )

        for user_id, ps_id in [
            ("usr_alex", "ps_sales_ops"),
            ("usr_maya", "ps_sales_ops"),
            ("usr_priya", "ps_service_lead"),
        ]:
            conn.execute(
                "INSERT INTO permission_set_assignments (user_id, permission_set_id) VALUES (?, ?)",
                (user_id, ps_id),
            )

        # ---------- Objects and fields ----------
        def add_object(oid, api_name, label, plural, kind, description, owd, hierarchy, sort_order, is_system):
            conn.execute(
                """
                INSERT INTO objects
                    (id, org_id, api_name, label, plural_label, kind, description, owd,
                     grant_hierarchy, is_system, sort_order, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (oid, "org_gemnava", api_name, label, plural, kind, description, owd,
                 1 if hierarchy else 0, 1 if is_system else 0, sort_order, now),
            )

        add_object(
            "obj_account", "Account", "Account", "Accounts", "standard",
            "Companies and organizations you do business with.", "private", True, 1, True,
        )
        _add_field(conn, "fld_acc_name", "obj_account", "Name", "Account Name", "text", 1, required=True, is_system=True)
        _add_field(conn, "fld_acc_industry", "obj_account", "Industry", "Industry", "picklist", 2,
                   picklist_values=["Technology", "Financial Services", "Healthcare", "Manufacturing", "Retail", "Other"])
        _add_field(conn, "fld_acc_tier", "obj_account", "Tier__c", "Tier", "picklist", 3,
                   picklist_values=["Strategic", "Enterprise", "Mid-Market", "SMB"])
        _add_field(conn, "fld_acc_type", "obj_account", "Type", "Type", "picklist", 4,
                   picklist_values=["Prospect", "Customer", "Partner"])
        _add_field(conn, "fld_acc_revenue", "obj_account", "AnnualRevenue", "Annual Revenue", "currency", 5)
        _add_field(conn, "fld_acc_employees", "obj_account", "Employees", "Employees", "number", 6)
        _add_field(conn, "fld_acc_phone", "obj_account", "Phone", "Phone", "phone", 7)
        _add_field(conn, "fld_acc_website", "obj_account", "Website", "Website", "url", 8)
        _add_field(conn, "fld_acc_description", "obj_account", "Description", "Description", "textarea", 9)

        add_object(
            "obj_contact", "Contact", "Contact", "Contacts", "standard",
            "People at your customer accounts.", "private", True, 2, True,
        )
        _add_field(conn, "fld_con_first", "obj_contact", "FirstName", "First Name", "text", 1)
        _add_field(conn, "fld_con_last", "obj_contact", "LastName", "Last Name", "text", 2, required=True)
        _add_field(conn, "fld_con_account", "obj_contact", "AccountId", "Account", "lookup", 3, reference_to="Account")
        _add_field(conn, "fld_con_title", "obj_contact", "Title", "Title", "text", 4)
        _add_field(conn, "fld_con_email", "obj_contact", "Email", "Email", "email", 5)
        _add_field(conn, "fld_con_phone", "obj_contact", "Phone", "Phone", "phone", 6)

        add_object(
            "obj_opportunity", "Opportunity", "Opportunity", "Opportunities", "standard",
            "Deals in progress and their expected value.", "private", True, 3, True,
        )
        _add_field(conn, "fld_opp_name", "obj_opportunity", "Name", "Opportunity Name", "text", 1, required=True, is_system=True)
        _add_field(conn, "fld_opp_account", "obj_opportunity", "AccountId", "Account", "lookup", 2, reference_to="Account")
        _add_field(conn, "fld_opp_stage", "obj_opportunity", "StageName", "Stage", "picklist", 3, required=True,
                   picklist_values=["Prospecting", "Qualification", "Proposal", "Negotiation", "Closed Won", "Closed Lost"])
        _add_field(conn, "fld_opp_amount", "obj_opportunity", "Amount", "Amount", "currency", 4)
        _add_field(conn, "fld_opp_close", "obj_opportunity", "CloseDate", "Close Date", "date", 5)
        _add_field(conn, "fld_opp_prob", "obj_opportunity", "Probability", "Probability (%)", "percent", 6)
        _add_field(conn, "fld_opp_desc", "obj_opportunity", "Description", "Description", "textarea", 7)

        add_object(
            "obj_case", "Case", "Case", "Cases", "standard",
            "Customer questions and service requests.", "private", True, 4, True,
        )
        _add_field(conn, "fld_case_subject", "obj_case", "Subject", "Subject", "text", 1, required=True, is_system=True)
        _add_field(conn, "fld_case_account", "obj_case", "AccountId", "Account", "lookup", 2, reference_to="Account")
        _add_field(conn, "fld_case_contact", "obj_case", "ContactId", "Contact", "lookup", 3, reference_to="Contact")
        _add_field(conn, "fld_case_status", "obj_case", "Status", "Status", "picklist", 4, required=True,
                   picklist_values=["New", "Working", "Escalated", "Closed"])
        _add_field(conn, "fld_case_priority", "obj_case", "Priority", "Priority", "picklist", 5,
                   picklist_values=["Low", "Medium", "High"])
        _add_field(conn, "fld_case_origin", "obj_case", "Origin", "Origin", "picklist", 6,
                   picklist_values=["Email", "Phone", "Web"])
        _add_field(conn, "fld_case_desc", "obj_case", "Description", "Description", "textarea", 7)

        add_object(
            "obj_project", "Project__c", "Project", "Projects", "custom",
            "Delivery projects linked to customer accounts. A custom object example.", "private", True, 5, False,
        )
        _add_field(conn, "fld_prj_name", "obj_project", "Name", "Project Name", "text", 1, required=True, is_system=True)
        _add_field(conn, "fld_prj_account", "obj_project", "AccountId", "Account", "lookup", 2, reference_to="Account")
        _add_field(conn, "fld_prj_status", "obj_project", "Status__c", "Status", "picklist", 3,
                   picklist_values=["Planning", "In Progress", "On Hold", "Completed"])
        _add_field(conn, "fld_prj_budget", "obj_project", "Budget__c", "Budget", "currency", 4)
        _add_field(conn, "fld_prj_margin", "obj_project", "Margin__c", "Margin (%)", "percent", 5)
        _add_field(conn, "fld_prj_golive", "obj_project", "GoLiveDate__c", "Go-Live Date", "date", 6)
        _add_field(conn, "fld_prj_desc", "obj_project", "Description__c", "Description", "textarea", 7)

        # ---------- Profile grants (base permissions) ----------
        # System Administrator is implicit: it always has full access.
        # Sales User: manage accounts, contacts, and opportunities. No Project access.
        _grant(conn, "profile", "profile_sales", "obj_account", create=1, read=1, edit=1)
        _grant(conn, "profile", "profile_sales", "obj_contact", create=1, read=1, edit=1)
        _grant(conn, "profile", "profile_sales", "obj_opportunity", create=1, read=1, edit=1)

        # Service Agent: read accounts (AnnualRevenue hidden), read contacts, work cases.
        _grant(conn, "profile", "profile_service", "obj_account", read=1, no_read=("AnnualRevenue",))
        _grant(conn, "profile", "profile_service", "obj_contact", read=1)
        _grant(conn, "profile", "profile_service", "obj_case", create=1, read=1, edit=1)

        # Read Only: view every object, edit nothing.
        for object_id in ("obj_account", "obj_contact", "obj_opportunity", "obj_case", "obj_project"):
            _grant(conn, "profile", "profile_readonly", object_id, read=1)

        # ---------- Permission set grants (additive) ----------
        _grant(conn, "permission_set", "ps_sales_ops", "obj_account", create=1, read=1, edit=1, delete=1)
        _grant(conn, "permission_set", "ps_sales_ops", "obj_contact", create=1, read=1, edit=1, delete=1)
        _grant(conn, "permission_set", "ps_sales_ops", "obj_opportunity", create=1, read=1, edit=1, delete=1)
        _grant(conn, "permission_set", "ps_sales_ops", "obj_project", create=1, read=1, edit=1, delete=1, view_all=1)

        _grant(conn, "permission_set", "ps_service_lead", "obj_account", read=1, view_all=1,
               no_read=("AnnualRevenue",))
        _grant(conn, "permission_set", "ps_service_lead", "obj_contact", read=1, view_all=1)
        _grant(conn, "permission_set", "ps_service_lead", "obj_case", create=1, read=1, edit=1, view_all=1)

        # ---------- Sample records ----------
        # Accounts
        _add_record(conn, "acc_northwind", "obj_account", "usr_maya", {
            "Name": "Northwind Traders", "Industry": "Retail", "Tier__c": "Enterprise", "Type": "Customer",
            "AnnualRevenue": 4500000, "Employees": 320, "Phone": "+1 (415) 555-0142",
            "Website": "https://northwind.example",
            "Description": "National retail chain expanding point-of-sale and loyalty systems across 48 stores.",
        }, minutes_ago=1800)
        _add_record(conn, "acc_acme", "obj_account", "usr_daniel", {
            "Name": "Acme Robotics", "Industry": "Manufacturing", "Tier__c": "Strategic", "Type": "Customer",
            "AnnualRevenue": 12000000, "Employees": 480, "Phone": "+1 (312) 555-0188",
            "Website": "https://acmerobotics.example",
            "Description": "Industrial robotics maker. Warehouse automation program is underway.",
        }, minutes_ago=2400)
        _add_record(conn, "acc_lakeside", "obj_account", "usr_alex", {
            "Name": "Lakeside Health", "Industry": "Healthcare", "Tier__c": "Enterprise", "Type": "Prospect",
            "AnnualRevenue": 8200000, "Employees": 210, "Phone": "+1 (206) 555-0119",
            "Website": "https://lakesidehealth.example",
            "Description": "Regional hospital network evaluating patient engagement tools.",
        }, minutes_ago=3000)
        _add_record(conn, "acc_summit", "obj_account", "usr_maya", {
            "Name": "Summit Retail Group", "Industry": "Retail", "Tier__c": "Mid-Market", "Type": "Prospect",
            "AnnualRevenue": 2100000, "Employees": 95, "Phone": "+1 (720) 555-0164",
            "Website": "https://summitretail.example",
            "Description": "Growing specialty retailer with 22 locations in the Mountain West.",
        }, minutes_ago=3600)
        _add_record(conn, "acc_blueharbor", "obj_account", "usr_daniel", {
            "Name": "Blue Harbor Logistics", "Industry": "Other", "Tier__c": "SMB", "Type": "Customer",
            "AnnualRevenue": 5600000, "Employees": 260, "Phone": "+1 (617) 555-0175",
            "Website": "https://blueharbor.example",
            "Description": "Freight and fleet services company. Looking to replace spreadsheets with a CRM.",
        }, minutes_ago=4200)

        # Contacts
        _add_record(conn, "con_elena", "obj_contact", "usr_maya", {
            "FirstName": "Elena", "LastName": "Park", "AccountId": "acc_northwind",
            "Title": "VP of Store Operations", "Email": "elena.park@northwind.example",
            "Phone": "+1 (415) 555-0143",
        }, minutes_ago=1500)
        _add_record(conn, "con_marcus", "obj_contact", "usr_maya", {
            "FirstName": "Marcus", "LastName": "Reed", "AccountId": "acc_northwind",
            "Title": "IT Director", "Email": "marcus.reed@northwind.example",
            "Phone": "+1 (415) 555-0144",
        }, minutes_ago=1400)
        _add_record(conn, "con_sofia", "obj_contact", "usr_daniel", {
            "FirstName": "Sofia", "LastName": "Alvarez", "AccountId": "acc_acme",
            "Title": "Operations Manager", "Email": "sofia.alvarez@acmerobotics.example",
            "Phone": "+1 (312) 555-0189",
        }, minutes_ago=1300)
        _add_record(conn, "con_james", "obj_contact", "usr_alex", {
            "FirstName": "James", "LastName": "Okafor", "AccountId": "acc_lakeside",
            "Title": "Chief Information Officer", "Email": "james.okafor@lakesidehealth.example",
            "Phone": "+1 (206) 555-0120",
        }, minutes_ago=1200)
        _add_record(conn, "con_hannah", "obj_contact", "usr_maya", {
            "FirstName": "Hannah", "LastName": "Kim", "AccountId": "acc_summit",
            "Title": "Head of Digital", "Email": "hannah.kim@summitretail.example",
            "Phone": "+1 (720) 555-0165",
        }, minutes_ago=1100)
        _add_record(conn, "con_liam", "obj_contact", "usr_daniel", {
            "FirstName": "Liam", "LastName": "Foster", "AccountId": "acc_blueharbor",
            "Title": "VP of Customer Experience", "Email": "liam.foster@blueharbor.example",
            "Phone": "+1 (617) 555-0176",
        }, minutes_ago=1000)

        # Opportunities
        _add_record(conn, "opp_northwind_pos", "obj_opportunity", "usr_maya", {
            "Name": "Northwind - POS Rollout", "AccountId": "acc_northwind", "StageName": "Proposal",
            "Amount": 180000, "CloseDate": "2027-01-15", "Probability": 60,
            "Description": "Replace legacy checkout terminals in 48 stores.",
        }, minutes_ago=60)
        _add_record(conn, "opp_northwind_loyalty", "obj_opportunity", "usr_maya", {
            "Name": "Northwind - Loyalty Add-on", "AccountId": "acc_northwind", "StageName": "Qualification",
            "Amount": 45000, "CloseDate": "2027-02-20", "Probability": 30,
            "Description": "Add loyalty points and rewards to the new POS platform.",
        }, minutes_ago=300)
        _add_record(conn, "opp_acme_warehouse", "obj_opportunity", "usr_daniel", {
            "Name": "Acme - Warehouse Automation", "AccountId": "acc_acme", "StageName": "Negotiation",
            "Amount": 320000, "CloseDate": "2027-01-20", "Probability": 75,
            "Description": "Final pricing review for the automated picking line.",
        }, minutes_ago=120)
        _add_record(conn, "opp_lakeside_portal", "obj_opportunity", "usr_alex", {
            "Name": "Lakeside - Patient Portal", "AccountId": "acc_lakeside", "StageName": "Closed Won",
            "Amount": 240000, "CloseDate": "2026-11-28", "Probability": 100,
            "Description": "Signed in November. Implementation starts in January.",
        }, minutes_ago=2000)
        _add_record(conn, "opp_summit_analytics", "obj_opportunity", "usr_maya", {
            "Name": "Summit - Store Analytics", "AccountId": "acc_summit", "StageName": "Prospecting",
            "Amount": 95000, "CloseDate": "2027-03-10", "Probability": 20,
            "Description": "Early discovery on store performance dashboards.",
        }, minutes_ago=90)
        _add_record(conn, "opp_blueharbor_crm", "obj_opportunity", "usr_daniel", {
            "Name": "Blue Harbor - Fleet CRM", "AccountId": "acc_blueharbor", "StageName": "Proposal",
            "Amount": 150000, "CloseDate": "2027-02-05", "Probability": 55,
            "Description": "Proposal sent to replace spreadsheets across the dispatch team.",
        }, minutes_ago=600)

        # Cases (owned by the service agent; she also has View All through her permission set)
        _add_record(conn, "case_pos_offline", "obj_case", "usr_priya", {
            "Subject": "POS terminal offline at Store 12", "AccountId": "acc_northwind",
            "ContactId": "con_elena", "Status": "Escalated", "Priority": "High", "Origin": "Phone",
            "Description": "Store manager reports the main checkout terminal will not connect. A backup terminal is active.",
        }, minutes_ago=15)
        _add_record(conn, "case_password", "obj_case", "usr_priya", {
            "Subject": "Cannot reset loyalty portal password", "AccountId": "acc_northwind",
            "ContactId": "con_marcus", "Status": "Working", "Priority": "Medium", "Origin": "Email",
            "Description": "Password reset link expires before the customer can complete the form.",
        }, minutes_ago=45)
        _add_record(conn, "case_invoice_logo", "obj_case", "usr_priya", {
            "Subject": "Invoice PDF missing company logo", "AccountId": "acc_acme",
            "ContactId": "con_sofia", "Status": "New", "Priority": "Low", "Origin": "Web",
            "Description": "Invoices generated this week show a blank header instead of the Acme Robotics logo.",
        }, minutes_ago=400)
        _add_record(conn, "case_duplicate_contacts", "obj_case", "usr_priya", {
            "Subject": "Duplicate contacts after data import", "AccountId": "acc_summit",
            "ContactId": "con_hannah", "Status": "Closed", "Priority": "Low", "Origin": "Email",
            "Description": "Import job created duplicate contact rows. Merged and the import mapping was corrected.",
        }, minutes_ago=5000)
        _add_record(conn, "case_sso_setup", "obj_case", "usr_priya", {
            "Subject": "Request for patient portal SSO setup", "AccountId": "acc_lakeside",
            "ContactId": "con_james", "Status": "New", "Priority": "Medium", "Origin": "Phone",
            "Description": "Customer wants single sign-on enabled for the patient portal pilot.",
        }, minutes_ago=75)

        # Projects (custom object; only users with Sales Operations can open it)
        _add_record(conn, "prj_northwind_refresh", "obj_project", "usr_maya", {
            "Name": "Northwind Store Refresh", "AccountId": "acc_northwind", "Status__c": "Planning",
            "Budget__c": 120000, "Margin__c": 22.5, "GoLiveDate__c": "2027-04-01",
            "Description__c": "Hardware refresh for the first 12 stores.",
        }, minutes_ago=240)
        _add_record(conn, "prj_acme_pilot", "obj_project", "usr_alex", {
            "Name": "Acme Pilot Line", "AccountId": "acc_acme", "Status__c": "In Progress",
            "Budget__c": 85000, "Margin__c": 18, "GoLiveDate__c": "2027-02-15",
            "Description__c": "Pilot automation line with weekly status reviews.",
        }, minutes_ago=480)
        _add_record(conn, "prj_lakeside_phase2", "obj_project", "usr_alex", {
            "Name": "Lakeside Portal Phase 2", "AccountId": "acc_lakeside", "Status__c": "Completed",
            "Budget__c": 65000, "Margin__c": 30, "GoLiveDate__c": "2026-12-01",
            "Description__c": "Second phase of the patient portal rollout. Closed on time.",
        }, minutes_ago=1500)

        # ---------- Manual share ----------
        # Northwind Traders is owned by Maya. Daniel receives Edit through a manual share.
        conn.execute(
            "INSERT INTO record_shares (record_id, user_id, access, created_at) VALUES (?, ?, ?, ?)",
            ("acc_northwind", "usr_daniel", "edit", now),
        )

        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise
