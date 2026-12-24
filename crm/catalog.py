"""Catalog of standard objects, apps, profiles, permission sets, and grants.

This module is the single source for tenant provisioning. The same definitions
build a clean tenant and extend an existing one. Legacy IDs keep the original
Gemnava demo links (users, records, tests) valid.
"""

import json

from . import metadata as meta
from .auth import hash_password
from .database import now_iso

ROLE_DEFS = [
    ("ceo", "CEO", None),
    ("vp_sales", "VP of Sales", "ceo"),
    ("sales_rep", "Sales Representative", "vp_sales"),
    ("vp_service", "VP of Service", "ceo"),
    ("service_agent", "Service Agent", "vp_service"),
    ("marketing_manager", "Marketing Manager", "ceo"),
]

PROFILE_DEFS = [
    ("sales", "Sales User", "Works with leads, accounts, contacts, quotes, and orders.", 0),
    ("service", "Service Agent", "Works with service cases and customer records.", 0),
    ("marketing", "Marketing User", "Works with campaigns, segments, consent, and sends.", 0),
    ("readonly", "Read Only", "Can view records but cannot change them.", 0),
    ("admin", "System Administrator", "Full access to setup and all records. Cannot be restricted.", 1),
]

PERMISSION_SET_DEFS = [
    ("sales_ops", "Sales Operations", "Adds delete rights, order visibility, and custom object access."),
    ("service_lead", "Service Team Lead", "Adds View All on cases, comments, accounts, and contacts."),
    ("marketing_manager", "Marketing Manager", "Adds View All and delete on campaigns, segments, consent, and sends."),
]

LEGACY_ROLE_IDS = {
    "ceo": "role_ceo", "vp_sales": "role_vp_sales", "sales_rep": "role_sales_rep",
    "vp_service": "role_vp_service", "service_agent": "role_service_agent",
    "marketing_manager": "role_marketing_manager",
}
LEGACY_PROFILE_IDS = {
    "sales": "profile_sales", "service": "profile_service", "marketing": "profile_marketing",
    "readonly": "profile_readonly", "admin": "profile_admin",
}
LEGACY_PS_IDS = {
    "sales_ops": "ps_sales_ops", "service_lead": "ps_service_lead", "marketing_manager": "ps_marketing_manager",
}
LEGACY_OBJECT_IDS = {
    "Account": "obj_account", "Contact": "obj_contact", "Opportunity": "obj_opportunity",
    "Case": "obj_case", "Lead": "obj_lead", "Product": "obj_product", "PricebookEntry": "obj_pricebook",
    "Quote": "obj_quote", "QuoteLineItem": "obj_quote_line", "Order": "obj_order",
    "OrderItem": "obj_order_item", "Asset": "obj_asset", "CaseComment": "obj_case_comment",
    "KnowledgeArticle": "obj_kb", "Campaign": "obj_campaign", "CampaignMember": "obj_campaign_member",
    "Segment": "obj_segment", "Consent": "obj_consent", "MessageTemplate": "obj_message_template",
    "SendJob": "obj_send_job", "DeliveryEvent": "obj_delivery_event",
}
LEGACY_FIELD_IDS = {
    "Account.Name": "fld_acc_name", "Account.Industry": "fld_acc_industry", "Account.Tier__c": "fld_acc_tier",
    "Account.Type": "fld_acc_type", "Account.AnnualRevenue": "fld_acc_revenue",
    "Account.Employees": "fld_acc_employees", "Account.Phone": "fld_acc_phone",
    "Account.Website": "fld_acc_website", "Account.Description": "fld_acc_description",
    "Contact.FirstName": "fld_con_first", "Contact.LastName": "fld_con_last",
    "Contact.AccountId": "fld_con_account", "Contact.Title": "fld_con_title",
    "Contact.Email": "fld_con_email", "Contact.Phone": "fld_con_phone",
    "Opportunity.Name": "fld_opp_name", "Opportunity.AccountId": "fld_opp_account",
    "Opportunity.StageName": "fld_opp_stage", "Opportunity.Amount": "fld_opp_amount",
    "Opportunity.CloseDate": "fld_opp_close", "Opportunity.Probability": "fld_opp_prob",
    "Opportunity.Description": "fld_opp_desc",
    "Case.Subject": "fld_case_subject", "Case.AccountId": "fld_case_account",
    "Case.ContactId": "fld_case_contact", "Case.Status": "fld_case_status",
    "Case.Priority": "fld_case_priority", "Case.Origin": "fld_case_origin",
    "Case.Description": "fld_case_desc",
}


def F(api, label, ftype, req=False, uniq=False, ref=None, pick=None, sys=False, **opts):
    data = {"api_name": api, "label": label, "type": ftype, "required": req, "unique": uniq,
            "reference_to": ref, "picklist_values": pick, "is_system": sys, "readonly": opts.pop("readonly", False)}
    data.update(opts)
    return data


OBJECTS = {
    # ------------------------------------------------------------------ core
    "Account": {
        "label": "Account", "plural": "Accounts", "kind": "standard", "owd": "private",
        "description": "Companies and organizations you do business with.", "core": True,
        "fields": [
            F("Name", "Account Name", "text", req=True, sys=True),
            F("Industry", "Industry", "picklist", pick=["Technology", "Financial Services", "Healthcare", "Manufacturing", "Retail", "Other"]),
            F("Tier__c", "Tier", "picklist", pick=["Strategic", "Enterprise", "Mid-Market", "SMB"]),
            F("Type", "Type", "picklist", pick=["Prospect", "Customer", "Partner"]),
            F("AnnualRevenue", "Annual Revenue", "currency"),
            F("Employees", "Employees", "number"),
            F("Phone", "Phone", "phone"),
            F("Website", "Website", "url"),
            F("Description", "Description", "textarea"),
        ],
    },
    "Contact": {
        "label": "Contact", "plural": "Contacts", "kind": "standard", "owd": "private",
        "description": "People at your customer accounts.", "core": True,
        "fields": [
            F("FirstName", "First Name", "text"),
            F("LastName", "Last Name", "text", req=True),
            F("AccountId", "Account", "lookup", ref="Account"),
            F("Title", "Title", "text"),
            F("Email", "Email", "email"),
            F("Phone", "Phone", "phone"),
        ],
    },
    "Lead": {
        "label": "Lead", "plural": "Leads", "kind": "standard", "owd": "private",
        "description": "Potential customers before qualification.", "core": True,
        "fields": [
            F("FirstName", "First Name", "text"),
            F("LastName", "Last Name", "text", req=True),
            F("Company", "Company", "text", req=True),
            F("Status", "Status", "picklist", req=True, pick=["New", "Working", "Qualified", "Unqualified", "Converted"]),
            F("LeadSource", "Lead Source", "picklist", pick=["Web", "Phone", "Email", "Referral", "Event"]),
            F("Email", "Email", "email"),
            F("Phone", "Phone", "phone"),
            F("Description", "Description", "textarea"),
            F("ConvertedAccountId", "Converted Account", "lookup", ref="Account", readonly=True),
            F("ConvertedContactId", "Converted Contact", "lookup", ref="Contact", readonly=True),
            F("ConvertedOpportunityId", "Converted Opportunity", "lookup", ref="Opportunity", readonly=True),
        ],
    },
    # ----------------------------------------------------------------- sales
    "Opportunity": {
        "label": "Opportunity", "plural": "Opportunities", "kind": "standard", "owd": "private",
        "description": "Deals in progress and their expected value.", "app": "sales",
        "fields": [
            F("Name", "Opportunity Name", "text", req=True, sys=True),
            F("AccountId", "Account", "lookup", ref="Account"),
            F("StageName", "Stage", "picklist", req=True, pick=["Prospecting", "Qualification", "Proposal", "Negotiation", "Closed Won", "Closed Lost"]),
            F("Amount", "Amount", "currency"),
            F("CloseDate", "Close Date", "date"),
            F("Probability", "Probability (%)", "percent"),
            F("Description", "Description", "textarea"),
        ],
    },
    "Product": {
        "label": "Product", "plural": "Products", "kind": "standard", "owd": "read",
        "description": "Items you sell, with pricing and warranty terms.", "app": "sales",
        "fields": [
            F("Name", "Product Name", "text", req=True, sys=True),
            F("ProductCode", "Product Code", "text", uniq=True),
            F("Family", "Family", "picklist", pick=["Hardware", "Software", "Service", "Support", "Other"]),
            F("UnitPrice", "List Price", "currency", default="0"),
            F("Active", "Active", "checkbox", default="true"),
            F("TrackSerial", "Track Serial Numbers", "checkbox", default="true"),
            F("WarrantyMonths", "Warranty Months", "integer", default="12"),
            F("Description", "Description", "textarea"),
        ],
    },
    "PricebookEntry": {
        "label": "Price Book Entry", "plural": "Price Book Entries", "kind": "standard", "owd": "read",
        "description": "Product prices on a price book.", "app": "sales",
        "fields": [
            F("Name", "Entry Name", "text", req=True, sys=True),
            F("ProductId", "Product", "lookup", ref="Product", req=True),
            F("UnitPrice", "Unit Price", "currency", default="0"),
            F("Active", "Active", "checkbox", default="true"),
        ],
    },
    "Quote": {
        "label": "Quote", "plural": "Quotes", "kind": "standard", "owd": "private",
        "description": "Price quotes for opportunities.", "app": "sales",
        "fields": [
            F("Name", "Quote Name", "text", req=True, sys=True),
            F("OpportunityId", "Opportunity", "lookup", ref="Opportunity"),
            F("AccountId", "Account", "lookup", ref="Account"),
            F("Status", "Status", "picklist", req=True, pick=["Draft", "In Review", "Approved", "Accepted", "Rejected"]),
            F("ValidUntil", "Valid Until", "date"),
            F("DiscountPercent", "Discount (%)", "percent", default="0"),
            F("Subtotal", "Subtotal", "currency", readonly=True),
            F("Total", "Total", "currency", readonly=True),
            F("AcceptedDate", "Accepted Date", "date", readonly=True),
        ],
    },
    "QuoteLineItem": {
        "label": "Quote Line Item", "plural": "Quote Line Items", "kind": "standard", "owd": "private",
        "description": "Products and quantities on a quote.", "app": "sales",
        "name_type": "autonumber", "name_format": "QL-{0000}",
        "fields": [
            F("Name", "Line Number", "autonumber", req=True, sys=True),
            F("QuoteId", "Quote", "master_detail", req=True, ref="Quote", delrule="cascade"),
            F("ProductId", "Product", "lookup", ref="Product", req=True),
            F("Quantity", "Quantity", "decimal", req=True, default="1", precision=12, scale=2),
            F("UnitPrice", "Unit Price", "currency", req=True, default="0"),
            F("LineTotal", "Line Total", "currency", readonly=True),
        ],
    },
    "Order": {
        "label": "Order", "plural": "Orders", "kind": "standard", "owd": "private",
        "description": "Activated orders for delivery and invoicing.", "app": "sales",
        "fields": [
            F("Name", "Order Name", "text", req=True, sys=True),
            F("AccountId", "Account", "lookup", ref="Account"),
            F("QuoteId", "Quote", "lookup", ref="Quote", uniq=True),
            F("Status", "Status", "picklist", req=True, pick=["Draft", "Activated", "Partially Shipped", "Shipped", "Delivered", "Cancelled"]),
            F("OrderDate", "Order Date", "date"),
            F("Total", "Total", "currency", readonly=True),
            F("Description", "Description", "textarea"),
        ],
    },
    "OrderItem": {
        "label": "Order Item", "plural": "Order Items", "kind": "standard", "owd": "private",
        "description": "Products on an order, with shipped quantity and serial numbers.", "app": "sales",
        "name_type": "autonumber", "name_format": "OI-{0000}",
        "fields": [
            F("Name", "Item Number", "autonumber", req=True, sys=True),
            F("OrderId", "Order", "master_detail", req=True, ref="Order", delrule="cascade"),
            F("ProductId", "Product", "lookup", ref="Product", req=True),
            F("Quantity", "Quantity", "decimal", req=True, default="1", precision=12, scale=2),
            F("UnitPrice", "Unit Price", "currency", req=True, default="0"),
            F("LineTotal", "Line Total", "currency", readonly=True),
            F("ShippedQuantity", "Shipped Quantity", "decimal", precision=12, scale=2, default="0"),
            F("SerialNumbers", "Serial Numbers", "text"),
        ],
    },
    "Asset": {
        "label": "Asset", "plural": "Assets", "kind": "standard", "owd": "read",
        "description": "Purchased units with serial numbers and warranty dates.", "app": "sales",
        "fields": [
            F("Name", "Asset Name", "text", req=True, sys=True),
            F("SerialNumber", "Serial Number", "text", req=True, uniq=True),
            F("ProductId", "Product", "lookup", ref="Product", req=True),
            F("AccountId", "Account", "lookup", ref="Account"),
            F("OrderId", "Order", "lookup", ref="Order"),
            F("OrderItemId", "Order Item", "lookup", ref="OrderItem"),
            F("PurchasedDate", "Purchased Date", "date"),
            F("WarrantyEndDate", "Warranty End Date", "date"),
            F("Status", "Status", "picklist", req=True, pick=["Active", "Retired"]),
        ],
    },
    # --------------------------------------------------------------- service
    "Case": {
        "label": "Case", "plural": "Cases", "kind": "standard", "owd": "private",
        "description": "Customer questions and service requests.", "app": "service",
        "fields": [
            F("Subject", "Subject", "text", req=True, sys=True),
            F("CaseNumber", "Case Number", "autonumber", readonly=True),
            F("AccountId", "Account", "lookup", ref="Account"),
            F("ContactId", "Contact", "lookup", ref="Contact"),
            F("AssetId", "Asset / Serial", "lookup", ref="Asset"),
            F("Status", "Status", "picklist", req=True, pick=["New", "Working", "Escalated", "Closed"]),
            F("Priority", "Priority", "picklist", pick=["Low", "Medium", "High"]),
            F("Origin", "Origin", "picklist", pick=["Email", "Phone", "Web"]),
            F("Queue", "Queue", "picklist", pick=["Support", "Field Service", "Billing"]),
            F("AssignedTo", "Assigned Technician", "lookup", ref="User"),
            F("SLA_ResponseBy__c", "SLA Response Due", "datetime", readonly=True),
            F("SLA_ResolutionBy__c", "SLA Resolution Due", "datetime", readonly=True),
            F("ResolvedAt", "Resolved At", "datetime", readonly=True),
            F("Description", "Description", "textarea"),
        ],
    },
    "CaseComment": {
        "label": "Case Comment", "plural": "Case Comments", "kind": "standard", "owd": "private",
        "description": "Public replies and internal notes on cases.", "app": "service",
        "name_type": "autonumber", "name_format": "CC-{0000}",
        "fields": [
            F("Name", "Comment Number", "autonumber", req=True, sys=True),
            F("CaseId", "Case", "master_detail", req=True, ref="Case", delrule="cascade"),
            F("Body", "Body", "textarea", req=True),
            F("IsPublished", "Published to Customer", "checkbox", default="true"),
        ],
    },
    "KnowledgeArticle": {
        "label": "Knowledge Article", "plural": "Knowledge Articles", "kind": "standard", "owd": "read",
        "description": "Answers and procedures for service agents.", "app": "service",
        "fields": [
            F("Name", "Title", "text", req=True, sys=True),
            F("Summary", "Summary", "textarea"),
            F("Body", "Body", "textarea", req=True),
            F("Status", "Status", "picklist", req=True, pick=["Draft", "Published", "Archived"]),
            F("ArticleNumber", "Article Number", "text", uniq=True),
        ],
    },
    # ------------------------------------------------------------- marketing
    "Campaign": {
        "label": "Campaign", "plural": "Campaigns", "kind": "standard", "owd": "read",
        "description": "Marketing campaigns and their members.", "app": "marketing",
        "fields": [
            F("Name", "Campaign Name", "text", req=True, sys=True),
            F("Type", "Type", "picklist", pick=["Email", "Event", "Webinar", "Direct Mail", "Other"]),
            F("Status", "Status", "picklist", req=True, pick=["Planned", "In Progress", "Completed", "Aborted"]),
            F("StartDate", "Start Date", "date"),
            F("EndDate", "End Date", "date"),
            F("Budget", "Budget", "currency"),
            F("Description", "Description", "textarea"),
        ],
    },
    "CampaignMember": {
        "label": "Campaign Member", "plural": "Campaign Members", "kind": "standard", "owd": "private",
        "description": "Leads and contacts linked to a campaign.", "app": "marketing",
        "name_type": "autonumber", "name_format": "CM-{0000}",
        "fields": [
            F("Name", "Member Number", "autonumber", req=True, sys=True),
            F("CampaignId", "Campaign", "master_detail", req=True, ref="Campaign", delrule="cascade"),
            F("LeadId", "Lead", "lookup", ref="Lead"),
            F("ContactId", "Contact", "lookup", ref="Contact"),
            F("Status", "Member Status", "picklist", req=True, pick=["Targeted", "Sent", "Opened", "Responded", "Converted", "Unsubscribed", "Bounced"]),
            F("Email__c", "Email", "email"),
        ],
    },
    "Segment": {
        "label": "Segment", "plural": "Segments", "kind": "standard", "owd": "read",
        "description": "Reusable audience rules for campaigns.", "app": "marketing",
        "fields": [
            F("Name", "Segment Name", "text", req=True, sys=True),
            F("Description", "Description", "textarea"),
            F("Criteria", "Criteria (formula)", "textarea", default="TRUE"),
            F("SourceObject", "Source Object", "picklist", req=True, pick=["Lead", "Contact"], default="Contact"),
            F("Active", "Active", "checkbox", default="true"),
        ],
    },
    "Consent": {
        "label": "Consent", "plural": "Consent Records", "kind": "standard", "owd": "read",
        "description": "Per-channel consent, unsubscribe, and suppression state.", "app": "marketing",
        "name_type": "autonumber", "name_format": "CN-{0000}",
        "fields": [
            F("Name", "Consent Number", "autonumber", req=True, sys=True),
            F("Email__c", "Email", "email", req=True),
            F("Channel__c", "Channel", "picklist", req=True, pick=["Email", "SMS", "WhatsApp"], default="Email"),
            F("Status__c", "Status", "picklist", req=True, pick=["Subscribed", "Unsubscribed", "Suppressed"]),
            F("Source__c", "Source", "text"),
            F("ContactId", "Contact", "lookup", ref="Contact"),
            F("LeadId", "Lead", "lookup", ref="Lead"),
        ],
    },
    "MessageTemplate": {
        "label": "Message Template", "plural": "Message Templates", "kind": "standard", "owd": "read",
        "description": "Reusable email, SMS, and WhatsApp content.", "app": "marketing",
        "fields": [
            F("Name", "Template Name", "text", req=True, sys=True),
            F("Subject", "Subject", "text"),
            F("Body", "Body", "textarea", req=True),
            F("Channel", "Channel", "picklist", req=True, pick=["Email", "SMS", "WhatsApp"], default="Email"),
            F("Active", "Active", "checkbox", default="true"),
        ],
    },
    "SendJob": {
        "label": "Send Job", "plural": "Send Jobs", "kind": "standard", "owd": "private",
        "name_type": "autonumber", "name_format": "SJ-{0000}",
        "description": "Scheduled and approved marketing sends.", "app": "marketing",
        "fields": [
            F("Name", "Job Number", "autonumber", req=True, sys=True),
            F("TemplateId", "Template", "lookup", ref="MessageTemplate", req=True),
            F("CampaignId", "Campaign", "lookup", ref="Campaign"),
            F("SegmentId", "Segment", "lookup", ref="Segment", req=True),
            F("Status", "Status", "picklist", req=True, pick=["Draft", "Scheduled", "Sending", "Completed", "Failed", "Cancelled"], default="Draft"),
            F("ScheduledFor", "Scheduled For", "datetime"),
            F("StatusMessage", "Status Message", "textarea", readonly=True),
            F("SentCount", "Sent", "integer", default="0", readonly=True),
            F("SkippedCount", "Skipped", "integer", default="0", readonly=True),
            F("SuppressedCount", "Suppressed", "integer", default="0", readonly=True),
            F("FailedCount", "Failed", "integer", default="0", readonly=True),
            F("IdempotencyKey__c", "Idempotency Key", "text", uniq=True, readonly=True),
        ],
    },
    "DeliveryEvent": {
        "label": "Delivery Event", "plural": "Delivery Events", "kind": "standard", "owd": "private",
        "name_type": "autonumber", "name_format": "DE-{0000}",
        "description": "Provider events for sends: delivered, opened, bounced, unsubscribed.", "app": "marketing",
        "fields": [
            F("Name", "Event Number", "autonumber", req=True, sys=True),
            F("JobId", "Send Job", "lookup", ref="SendJob", req=True),
            F("Recipient__c", "Recipient", "email", req=True),
            F("EventType__c", "Event Type", "picklist", req=True, pick=["Sent", "Delivered", "Opened", "Clicked", "Bounced", "Unsubscribed", "Failed"]),
            F("ProviderEventId__c", "Provider Event ID", "text", uniq=True),
            F("OccurredAt__c", "Occurred At", "datetime"),
        ],
    },
}

# Custom objects installed with the Facilities Operations app for the second demo tenant.
FACILITIES_OBJECTS = {
    "Work_Order__c": {
        "label": "Work Order", "plural": "Work Orders", "kind": "custom", "owd": "private",
        "description": "Facilities maintenance work orders.", "custom": True,
        "fields": [
            F("Name", "Work Order Name", "text", req=True, sys=True),
            F("AccountId", "Account", "lookup", ref="Account", req=True),
            F("Status__c", "Status", "picklist", pick=["Open", "Scheduled", "In Progress", "Completed"], default="Open"),
            F("Priority__c", "Priority", "picklist", pick=["Low", "Medium", "High"]),
            F("ScheduledDate__c", "Scheduled Date", "date"),
            F("ExpiryDate__c", "Expiry Date", "date"),
            F("Cost__c", "Estimated Cost", "currency"),
            F("Notes__c", "Notes", "textarea"),
        ],
    },
}

APPS = {
    "sales": {
        "api_name": "Sales", "label": "Sales", "description": "Leads, accounts, quotes, and orders.", "icon": "trend",
        "color": "#2563eb", "landing": "Account",
        "tabs": ["Account", "Contact", "Lead", "Opportunity", "Quote", "Order", "Product", "PricebookEntry", "Asset"],
    },
    "service": {
        "api_name": "Service", "label": "Service", "description": "Cases, comments, assets, and knowledge.", "icon": "case",
        "color": "#d97706", "landing": "Case",
        "tabs": ["Case", "CaseComment", "Account", "Contact", "Asset", "KnowledgeArticle"],
    },
    "marketing": {
        "api_name": "Marketing", "label": "Marketing", "description": "Campaigns, segments, consent, and sends.", "icon": "share",
        "color": "#7c3aed", "landing": "Campaign",
        "tabs": ["Campaign", "CampaignMember", "Segment", "Consent", "MessageTemplate", "SendJob", "DeliveryEvent", "Lead", "Contact"],
    },
    "facilities": {
        "api_name": "Facilities", "label": "Facilities Operations", "description": "Work orders for facilities teams.", "icon": "cube",
        "color": "#059669", "landing": "Work_Order__c",
        "tabs": ["Work_Order__c", "Account", "Contact"],
    },
}

APP_OBJECTS = {
    "sales": ["Opportunity", "Product", "PricebookEntry", "Quote", "QuoteLineItem", "Order", "OrderItem", "Asset"],
    "service": ["Case", "CaseComment", "KnowledgeArticle", "Asset"],
    "marketing": ["Campaign", "CampaignMember", "Segment", "Consent", "MessageTemplate", "SendJob", "DeliveryEvent"],
    "facilities": ["Work_Order__c"],
}

# Profile grants: profile -> {object: (grant dict, no_read tuple, no_edit tuple)}
SALES_GRANT = {"can_create": True, "can_read": True, "can_edit": True}
SERVICE_GRANT = {"can_create": True, "can_read": True, "can_edit": True}
MARKETING_GRANT = {"can_create": True, "can_read": True, "can_edit": True}


def profile_grants(objects):
    """Return {profile_key: [(object_row, grant, no_read, no_edit), ...]} for present objects."""
    by_api = {obj["api_name"]: obj for obj in objects}

    def present(apis):
        return [by_api[api] for api in apis if api in by_api]

    sales_objects = ["Account", "Contact", "Lead", "Opportunity", "Product", "PricebookEntry",
                     "Quote", "QuoteLineItem", "Order", "OrderItem", "Asset"]
    service_objects = ["Account", "Contact", "Case", "CaseComment", "Asset", "KnowledgeArticle"]
    marketing_objects = ["Account", "Contact", "Lead", "Campaign", "CampaignMember", "Segment", "Consent",
                         "MessageTemplate", "SendJob", "DeliveryEvent"]
    grants = {"sales": [], "service": [], "marketing": [], "readonly": []}

    for obj in present(sales_objects):
        grants["sales"].append((obj, dict(SALES_GRANT), (), ()))
    for obj in present(service_objects):
        no_read = ("AnnualRevenue",) if obj["api_name"] == "Account" else ()
        grants["service"].append((obj, {"can_read": True, **({"can_create": True, "can_edit": True} if obj["api_name"] in ("Case", "CaseComment") else {})}, no_read, ()))
    for obj in present(marketing_objects):
        grants["marketing"].append((obj, dict(MARKETING_GRANT), (), ()))
    # Marketing users can use routine facilities work orders in the demo tenant.
    for obj in present(["Work_Order__c"]):
        grants["marketing"].append((obj, {"can_create": True, "can_read": True, "can_edit": True}, (), ()))
    for obj in objects:
        grants["readonly"].append((obj, {"can_read": True}, (), ()))
    return grants


def permission_set_grants(objects):
    by_api = {obj["api_name"]: obj for obj in objects}
    result = {"sales_ops": [], "service_lead": [], "marketing_manager": []}

    def add(key, apis, grant, no_read=()):
        for api in apis:
            if api in by_api:
                result[key].append((by_api[api], dict(grant), tuple(no_read), ()))

    add("sales_ops", ["Account", "Contact", "Lead", "Opportunity", "Quote", "Order"], {"can_create": True, "can_read": True, "can_edit": True, "can_delete": True})
    add("sales_ops", ["QuoteLineItem", "OrderItem", "Product", "PricebookEntry", "Asset"], {"can_create": True, "can_read": True, "can_edit": True, "can_delete": True, "view_all": True})
    add("sales_ops", ["Project__c"], {"can_create": True, "can_read": True, "can_edit": True, "can_delete": True, "view_all": True})
    add("service_lead", ["Case", "CaseComment"], {"can_create": True, "can_read": True, "can_edit": True, "view_all": True})
    add("service_lead", ["Contact"], {"can_read": True, "view_all": True})
    add("service_lead", ["Account"], {"can_read": True, "view_all": True}, no_read=("AnnualRevenue",))
    add("marketing_manager", ["Campaign", "CampaignMember", "Segment", "Consent", "MessageTemplate", "SendJob", "DeliveryEvent"],
        {"can_create": True, "can_read": True, "can_edit": True, "can_delete": True, "view_all": True})
    return result


# --------------------------------------------------------------- provisioning

def _insert_field(conn, object_id, object_api, field, sort_order, legacy=False):
    opts = field
    fid = None
    if legacy and f"{object_api}.{opts['api_name']}" in LEGACY_FIELD_IDS:
        fid = LEGACY_FIELD_IDS[f"{object_api}.{opts['api_name']}"]
    if fid is None:
        fid = meta.new_id("fld")
    default = opts.get("default")
    conn.execute(
        """INSERT INTO fields
           (id, object_id, api_name, label, type, required, unique_flag, reference_to, picklist_values,
            sort_order, is_system, default_value, precision, scale, formula, auto_format, controlling_field,
            delete_rule, reference_cardinality, description, readonly)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            fid, object_id, opts["api_name"], opts["label"], opts["type"],
            1 if opts.get("required") else 0, 1 if opts.get("unique") else 0,
            opts.get("reference_to"),
            json.dumps(opts["picklist_values"]) if opts.get("picklist_values") is not None else None,
            sort_order, 1 if opts.get("is_system") else 0,
            default, opts.get("precision"), opts.get("scale"), opts.get("formula"),
            opts.get("auto_format"), opts.get("controlling_field"),
            opts.get("delete_rule", "restrict"), opts.get("reference_cardinality", "many_to_one"),
            opts.get("description", ""), 1 if opts.get("readonly") else 0,
        ),
    )
    return fid


def ensure_object(conn, org_id, api_name, definition, legacy=False, sort_order=None):
    """Create an object with fields and its default layout. Return the object row."""
    existing = meta.get_object_by_api(conn, api_name, org_id)
    if existing:
        return existing
    now = now_iso()
    object_id = LEGACY_OBJECT_IDS.get(api_name, "") if legacy else ""
    if not object_id or conn.execute("SELECT 1 FROM objects WHERE id = ?", (object_id,)).fetchone():
        object_id = meta.new_id("obj")
    if sort_order is None:
        sort_order = conn.execute(
            "SELECT COALESCE(MAX(sort_order), 0) + 1 AS n FROM objects WHERE org_id = ?", (org_id,)
        ).fetchone()["n"]
    name_type = definition.get("name_type", "text")
    conn.execute(
        """INSERT INTO objects
           (id, org_id, api_name, label, plural_label, kind, description, owd, grant_hierarchy,
            is_system, sort_order, created_at, name_field_type, auto_number_format)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            object_id, org_id, api_name, definition["label"], definition["plural"], definition["kind"],
            definition.get("description", ""), definition.get("owd", "private"),
            1 if definition.get("hierarchy", True) else 0,
            1 if definition["kind"] == "standard" else 0,
            sort_order, now, name_type, definition.get("name_format", ""),
        ),
    )
    for index, field in enumerate(definition["fields"], start=1):
        _insert_field(conn, object_id, api_name, field, index, legacy=legacy)
    obj = meta.get_object_by_id(conn, object_id)
    from . import platform
    platform.ensure_default_layout(conn, org_id, obj)
    return obj


def _ensure_role(conn, org_id, key, name, parent_id, legacy):
    existing = conn.execute("SELECT * FROM roles WHERE org_id = ? AND name = ?", (org_id, name)).fetchone()
    if existing:
        return existing["id"]
    role_id = LEGACY_ROLE_IDS[key] if legacy else meta.new_id("role")
    if legacy and conn.execute("SELECT 1 FROM roles WHERE id = ?", (role_id,)).fetchone():
        role_id = meta.new_id("role")
    conn.execute("INSERT INTO roles (id, org_id, name, parent_id) VALUES (?, ?, ?, ?)", (role_id, org_id, name, parent_id))
    return role_id


def _ensure_profile(conn, org_id, key, name, description, is_admin, legacy):
    existing = conn.execute("SELECT * FROM profiles WHERE org_id = ? AND name = ?", (org_id, name)).fetchone()
    if existing:
        return existing["id"]
    profile_id = LEGACY_PROFILE_IDS[key] if legacy else meta.new_id("profile")
    if legacy and conn.execute("SELECT 1 FROM profiles WHERE id = ?", (profile_id,)).fetchone():
        profile_id = meta.new_id("profile")
    conn.execute(
        "INSERT INTO profiles (id, org_id, name, description, is_admin) VALUES (?, ?, ?, ?, ?)",
        (profile_id, org_id, name, description, 1 if is_admin else 0),
    )
    return profile_id


def _ensure_permission_set(conn, org_id, key, name, description, legacy):
    existing = conn.execute("SELECT * FROM permission_sets WHERE org_id = ? AND name = ?", (org_id, name)).fetchone()
    if existing:
        return existing["id"]
    ps_id = LEGACY_PS_IDS[key] if legacy else meta.new_id("ps")
    if legacy and conn.execute("SELECT 1 FROM permission_sets WHERE id = ?", (ps_id,)).fetchone():
        ps_id = meta.new_id("ps")
    conn.execute(
        "INSERT INTO permission_sets (id, org_id, name, description) VALUES (?, ?, ?, ?)",
        (ps_id, org_id, name, description),
    )
    return ps_id


def _apply_grant(conn, org_id, subject_type, subject_id, object_id, grant, no_read=(), no_edit=()):
    existing = conn.execute(
        "SELECT 1 FROM object_permissions WHERE subject_type = ? AND subject_id = ? AND object_id = ?",
        (subject_type, subject_id, object_id),
    ).fetchone()
    if existing:
        return
    conn.execute(
        """INSERT INTO object_permissions
           (subject_type, subject_id, object_id, can_create, can_read, can_edit, can_delete, view_all, modify_all)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (subject_type, subject_id, object_id, int(bool(grant.get("can_create"))), int(bool(grant.get("can_read"))),
         int(bool(grant.get("can_edit"))), int(bool(grant.get("can_delete"))),
         int(bool(grant.get("view_all"))), int(bool(grant.get("modify_all")))),
    )
    fields = conn.execute("SELECT id, api_name FROM fields WHERE object_id = ?", (object_id,)).fetchall()
    for field in fields:
        field_read = 0 if field["api_name"] in no_read else 1
        field_edit = 1 if (grant.get("can_edit") and field_read and field["api_name"] not in no_edit) else 0
        conn.execute(
            """INSERT OR IGNORE INTO field_permissions (subject_type, subject_id, field_id, can_read, can_edit)
               VALUES (?, ?, ?, ?, ?)""",
            (subject_type, subject_id, field["id"], field_read, field_edit),
        )


def ensure_app(conn, org_id, app_key, objects):
    """Create one app, its tabs and app permission rows. Existing apps are kept."""
    definition = APPS[app_key]
    existing = conn.execute(
        "SELECT * FROM apps WHERE org_id = ? AND api_name = ?", (org_id, definition["api_name"])
    ).fetchone()
    if existing:
        return existing
    by_api = {obj["api_name"]: obj for obj in objects}
    now = now_iso()
    app_id = meta.new_id("app")
    sort_order = conn.execute(
        "SELECT COALESCE(MAX(sort_order), 0) + 1 AS n FROM apps WHERE org_id = ?", (org_id,)
    ).fetchone()["n"]
    conn.execute(
        """INSERT INTO apps (id, org_id, api_name, label, description, icon, color, landing, status,
                             is_system, sort_order, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'published', 1, ?, ?, ?)""",
        (app_id, org_id, definition["api_name"], definition["label"], definition["description"],
         definition["icon"], definition["color"], definition["landing"], sort_order, now, now),
    )
    for index, api in enumerate(definition["tabs"], start=1):
        obj = by_api.get(api)
        if not obj:
            continue
        conn.execute(
            "INSERT INTO app_tabs (id, app_id, object_id, label, tab_type, sort_order) VALUES (?, ?, ?, ?, 'object', ?)",
            (meta.new_id("tab"), app_id, obj["id"], obj["plural_label"], index),
        )
    return conn.execute("SELECT * FROM apps WHERE id = ?", (app_id,)).fetchone()


def bootstrap_tenant(conn, org_id, app_keys, legacy=False, extra_objects=()):
    """Create roles, profiles, permission sets, app objects, grants, and apps for a tenant."""
    object_keys = ["Account", "Contact", "Lead"]
    for app_key in app_keys:
        for api in APP_OBJECTS.get(app_key, []):
            if api not in object_keys:
                object_keys.append(api)
    for api in extra_objects:
        if api not in object_keys:
            object_keys.append(api)

    sort_order = 0
    for api in object_keys:
        definition = OBJECTS.get(api) or FACILITIES_OBJECTS.get(api)
        if not definition:
            continue
        sort_order += 1
        ensure_object(conn, org_id, api, definition, legacy=legacy, sort_order=sort_order)
    # Include any existing tenant objects (custom objects, Project__c) in grant defaults.
    objects = conn.execute(
        "SELECT * FROM objects WHERE org_id = ? AND archived_at IS NULL ORDER BY sort_order, label", (org_id,)
    ).fetchall()

    role_ids = {}
    for key, name, parent_key in ROLE_DEFS:
        role_ids[key] = _ensure_role(conn, org_id, key, name, role_ids.get(parent_key), legacy)
    profile_ids = {}
    for key, name, description, is_admin in PROFILE_DEFS:
        profile_ids[key] = _ensure_profile(conn, org_id, key, name, description, is_admin, legacy)
    ps_ids = {}
    for key, name, description in PERMISSION_SET_DEFS:
        ps_ids[key] = _ensure_permission_set(conn, org_id, key, name, description, legacy)

    for profile_key, entries in profile_grants(objects).items():
        for obj, grant, no_read, no_edit in entries:
            _apply_grant(conn, org_id, "profile", profile_ids[profile_key], obj["id"], grant, no_read, no_edit)
    for ps_key, entries in permission_set_grants(objects).items():
        for obj, grant, no_read, no_edit in entries:
            _apply_grant(conn, org_id, "permission_set", ps_ids[ps_key], obj["id"], grant, no_read, no_edit)

    for app_key in app_keys:
        ensure_app(conn, org_id, app_key, objects)

    return {
        "objects": objects, "roles": role_ids, "profiles": profile_ids, "permission_sets": ps_ids,
    }
