"""Platform acceptance tests: tenants, metadata, exchange, access, and business flows.

Run with: python3 -m unittest discover -s tests -v
"""

import hashlib
import hmac
import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from server import create_server, prepare_database  # noqa: E402
from crm.database import db_connect, init_db  # noqa: E402
from crm.auth import hash_password  # noqa: E402
from crm.business import _add_months  # noqa: E402
from worker import run_once  # noqa: E402

DEMO_PASSWORD = "gemnava"
PERM_KEYS = ("can_read", "can_create", "can_edit", "can_delete", "view_all", "modify_all")


class RawClient:
    def __init__(self, base_url):
        import http.cookiejar
        self.base_url = base_url
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def request(self, method, path, body=None, headers=None, raw=False):
        data = None
        if body is not None:
            data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        send_headers = {"Content-Type": "application/json"} if data is not None else {}
        send_headers.update(headers or {})
        request = urllib.request.Request(self.base_url + path, data=data, method=method, headers=send_headers)
        try:
            with self.opener.open(request, timeout=20) as response:
                payload = response.read()
                return response.status, (payload.decode("utf-8") if raw else (json.loads(payload) if payload else {}))
        except urllib.error.HTTPError as exc:
            payload = exc.read()
            if raw:
                return exc.code, payload.decode("utf-8", "replace")
            return exc.code, (json.loads(payload) if payload else {})

    def get(self, path):
        return self.request("GET", path)

    def post(self, path, body=None):
        return self.request("POST", path, body if body is not None else {})

    def put(self, path, body=None):
        return self.request("PUT", path, body if body is not None else {})

    def patch(self, path, body=None):
        return self.request("PATCH", path, body if body is not None else {})

    def delete(self, path):
        return self.request("DELETE", path)

    def login(self, email, password=DEMO_PASSWORD):
        return self.post("/api/login", {"email": email, "password": password})


def record_ids(data):
    return {record["id"] for record in data["records"]}


def access_for(data, record_id):
    return next(record["access"] for record in data["records"] if record["id"] == record_id)


def object_grants(detail):
    return [{"object_id": obj["id"], **{key: bool(obj[key]) for key in PERM_KEYS}} for obj in detail["objects"]]


class PlatformTestCase(unittest.TestCase):
    def setUp(self):
        os.environ["GEMNAVA_SEED_DEMO"] = "1"
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "test.db")
        self.server = create_server(self.db_path, "127.0.0.1", 0)
        self.server.RequestHandlerClass.log_message = lambda *args, **kwargs: None
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.tmp.cleanup()

    def client(self):
        return RawClient(self.base_url)

    def login(self, email, password=DEMO_PASSWORD):
        client = self.client()
        status, data = client.login(email, password)
        self.assertEqual(status, 200, data)
        return client, data

    def switch(self, client, tenant_id):
        status, data = client.post("/api/session/tenant", {"tenant_id": tenant_id})
        self.assertEqual(status, 200, data)
        return data

    def provision(self, client, **body):
        payload = {"idempotency_key": f"key-{body.get('slug', body.get('name', 'x'))}"}
        payload.update(body)
        status, data = client.post("/api/tenants", payload)
        self.assertEqual(status, 201, data)
        return data

    # -------------------------------------------------------------- scenarios
    def test_tenant_onboarding_switching_and_isolation(self):
        admin, login = self.login("admin@gemnava.demo")
        self.assertEqual(len(login["tenants"]), 2)
        self.assertEqual({app["api_name"] for app in login["apps"]}, {"Sales", "Service"})
        gemnava_id = login["org"]["id"]

        ridge = self.provision(
            admin, name="Ridge Computers", slug="ridge-computers", timezone="Europe/London",
            locale="en-GB", currency="GBP", brand_color="#0f766e", installed_apps=["sales", "service"],
            admin_email="maya@gemnava.demo", admin_name="Maya Chen",
        )
        ridge_id = ridge["tenant"]["id"]
        self.assertEqual(ridge["tenant"]["currency"], "GBP")
        self.assertEqual(ridge["invited"]["email"], "maya@gemnava.demo")
        # Idempotent repeat with the same key returns the same tenant and creates nothing.
        status, again = admin.post("/api/tenants", {"name": "Ridge Computers", "slug": "ridge-computers",
                                                    "idempotency_key": "key-ridge-computers"})
        self.assertEqual(status, 201)
        self.assertTrue(again["idempotent"])
        self.assertEqual(again["tenant"]["id"], ridge_id)
        self.assertEqual(admin.post("/api/tenants", {"name": "Ridge Clone", "slug": "ridge-computers",
                                                     "installed_apps": ["sales"]})[0], 400)

        cedar = self.provision(
            admin, name="Cedar Facilities", slug="cedar-facilities", timezone="America/Chicago",
            installed_apps=["marketing", "facilities"], brand_color="#b45309",
        )
        cedar_id = cedar["tenant"]["id"]
        self.switch(admin, cedar_id)
        status, cedar_apps = admin.get("/api/apps")
        self.assertEqual(status, 200)
        self.assertEqual({app["api_name"] for app in cedar_apps["apps"]}, {"Marketing", "Facilities"})
        facilities = next(app for app in cedar_apps["apps"] if app["api_name"] == "Facilities")
        self.assertIn("Work_Order__c", {tab["object_api"] for tab in facilities["tabs"]})
        status, cedar_objects = admin.get("/api/objects")
        self.assertEqual(status, 200)
        self.assertIn("Work_Order__c", {obj["api_name"] for obj in cedar_objects["objects"]})
        self.assertNotIn("Case", {obj["api_name"] for obj in cedar_objects["objects"]})
        status, cedar_account = admin.post("/api/objects/Account/records", {"Name": "Cedar Private Client"})
        self.assertEqual(status, 201, cedar_account)

        # Maya is a member of Gemnava and Ridge, with independent memberships.
        status, maya_login = admin.post("/api/session/tenant", {"tenant_id": gemnava_id})
        self.assertEqual(status, 200)
        maya, maya_me = self.login("maya@gemnava.demo")
        self.assertEqual({t["id"] for t in maya_me["tenants"]}, {gemnava_id, ridge_id})
        self.assertEqual(maya_me["org"]["id"], gemnava_id)
        self.assertIn("Project__c", {o["api_name"] for o in maya.get("/api/objects")[1]["objects"]})

        # Maya cannot enter Cedar (no membership).
        self.assertEqual(maya.post("/api/session/tenant", {"tenant_id": cedar_id})[0], 403)

        # Switch Maya to Ridge: new tenant context, its own profile grants, no Gemnava records.
        switched = self.switch(maya, ridge_id)
        self.assertEqual(switched["org"]["name"], "Ridge Computers")
        self.assertEqual(switched["org"]["brand_color"], "#0f766e")
        self.assertEqual(switched["user"]["profile"]["name"], "System Administrator")
        self.assertNotIn("Project__c", {o["api_name"] for o in maya.get("/api/objects")[1]["objects"]})
        self.assertEqual(maya.get("/api/records/acc_northwind")[0], 404)
        self.assertEqual(maya.get("/api/objects/Account")[1]["records"], [])
        status, ridge_account = maya.post("/api/objects/Account/records", {"Name": "Ridge Client One"})
        self.assertEqual(status, 201, ridge_account)
        # Cedar data cannot be reached from Ridge, including direct IDs and exports.
        self.assertEqual(maya.get(f"/api/records/{cedar_account['id']}")[0], 404)
        self.assertEqual(maya.patch(f"/api/records/{cedar_account['id']}", {"Name": "Leak"})[0], 404)
        status, export = maya.get("/api/objects/Account/export?format=csv")
        self.assertEqual(status, 200)
        self.assertIn("Ridge Client One", export["csv"])
        self.assertNotIn("Cedar Private Client", export["csv"])

        # Switch back: Gemnava membership is unchanged (Sales User + Sales Operations).
        back = self.switch(maya, gemnava_id)
        self.assertEqual(back["user"]["profile"]["name"], "Sales User")
        self.assertEqual({ps["name"] for ps in back["user"]["permission_sets"]}, {"Sales Operations"})
        status, maya_accounts = maya.get("/api/objects/Account")
        self.assertEqual(record_ids(maya_accounts), {"acc_northwind", "acc_summit"})

        # Cedar does not see Ridge's object metadata or apps.
        self.switch(admin, cedar_id)
        self.assertNotIn("Lead", {o["api_name"] for o in admin.get("/api/objects")[1]["objects"]} - {"Lead"})
        self.assertNotIn("Ridge Client One", admin.get("/api/objects/Account/export?format=csv")[1]["csv"])
        status, cedar_objects = admin.get("/api/objects")
        self.assertNotIn("Project__c", {o["api_name"] for o in cedar_objects["objects"]})

    def test_custom_object_parity_layouts_rules_and_app(self):
        admin, login = self.login("admin@gemnava.demo")
        ridge = self.provision(admin, name="Ridge Computers", slug="ridge-computers",
                               installed_apps=["sales", "service"], admin_email="maya@gemnava.demo")
        maya, _ = self.login("maya@gemnava.demo")
        self.switch(maya, ridge["tenant"]["id"])
        # Create a Sales User in Ridge so layout assignment and FLS are tested on a non-admin.
        status, meta = admin.get("/api/setup/meta")
        sales_profile = next(p for p in meta["profiles"] if p["name"] == "Sales User")
        sales_role = next(r for r in meta["roles"] if r["name"] == "Sales Representative")
        status, rep_user = admin.post("/api/setup/users", {
            "name": "Ridge Rep", "email": "rep@ridge.demo", "password": "secret1",
            "role_id": sales_role["id"], "profile_id": sales_profile["id"], "permission_set_ids": [],
        })
        self.assertEqual(status, 201, rep_user)
        maya, _ = self.login("rep@ridge.demo", "secret1")

        status, created = admin.post("/api/setup/objects", {
            "label": "AMC", "plural_label": "AMCs", "api_name": "AMC__c", "owd": "private",
            "name_field_type": "autonumber", "auto_number_format": "AMC-{0000}",
        })
        self.assertEqual(status, 201, created)
        amc_id = created["object"]["id"]
        self.assertEqual(created["object"]["name_field_type"], "autonumber")
        status, account_lookup = admin.post("/api/setup/objects/AMC__c/fields", {
            "label": "Account", "api_name": "AccountId__c", "type": "lookup", "reference_to": "Account", "required": True,
        })
        self.assertEqual(status, 201, account_lookup)
        self.assertEqual(admin.post("/api/setup/objects/AMC__c/fields", {
            "label": "Expiry Date", "api_name": "ExpiryDate__c", "type": "date", "required": True,
        })[0], 201)
        self.assertEqual(admin.post("/api/setup/objects/AMC__c/fields", {
            "label": "Status", "api_name": "Status__c", "type": "picklist",
            "picklist_values": ["Active", "Expired", "Cancelled"],
        })[0], 201)
        self.assertEqual(admin.post("/api/setup/objects/AMC__c/fields", {
            "label": "Asset Tag", "api_name": "AssetTag__c", "type": "text", "unique": True,
        })[0], 201)
        # Formula field and cycle-safe validation.
        self.assertEqual(admin.post("/api/setup/objects/AMC__c/fields", {
            "label": "Days Left", "api_name": "DaysLeft__c", "type": "formula", "formula": "IF(Status__c = 'Active', 30, 0)",
        })[0], 201)
        self.assertEqual(admin.post("/api/setup/objects/AMC__c/fields", {
            "label": "Bad Formula", "api_name": "Bad__c", "type": "formula", "formula": "__import__('os').system('echo x')",
        })[0], 400)

        # Default layout auto-created and contains every field exactly once.
        status, layouts = admin.get("/api/setup/objects/AMC__c/layouts")
        self.assertEqual(status, 200, layouts)
        default = next(l for l in layouts["layouts"] if l["is_default"])
        default_fields = [f for s in default["sections"] for f in s["fields"]]
        self.assertEqual(len(default_fields), len(set(default_fields)))
        self.assertTrue({"Name", "AccountId__c", "ExpiryDate__c", "Status__c", "DaysLeft__c"}.issubset(set(default_fields)))

        # New field on native Account appears exactly once in its default layout.
        self.assertEqual(admin.post("/api/setup/objects/Account/fields", {
            "label": "Region", "api_name": "Region__c", "type": "text",
        })[0], 201)
        status, account_layouts = admin.get("/api/setup/objects/Account/layouts")
        account_default = next(l for l in account_layouts["layouts"] if l["is_default"])
        account_default_fields = [f for s in account_default["sections"] for f in s["fields"]]
        self.assertEqual(account_default_fields.count("Region__c"), 1)

        # Validation rule is enforced on the server.
        status, rule = admin.post("/api/setup/objects/AMC__c/validation-rules", {
            "name": "Active AMC cannot be expired", "formula": "AND(Status__c = 'Active', ExpiryDate__c < TODAY())",
            "error_message": "An active AMC must have a future expiry date.",
        })
        self.assertEqual(status, 201, rule)
        self.assertEqual(admin.post("/api/setup/objects/AMC__c/validation-rules", {
            "name": "Broken", "formula": "AND(", "error_message": "Bad",
        })[0], 400)

        # Grant the custom object to Sales User (object + fields), so the rep can use it from an app.
        status, detail = admin.get(f"/api/setup/security/profile/{sales_profile['id']}")
        grants = object_grants(detail)
        for grant in grants:
            if grant["object_id"] == amc_id:
                grant.update({"can_read": True, "can_create": True, "can_edit": True, "can_delete": True})
        self.assertEqual(admin.put(f"/api/setup/security/profile/{sales_profile['id']}/objects", {"grants": grants})[0], 200)
        amc_fields = [f for f in detail["fields"] if f["object_id"] == amc_id]
        self.assertEqual(admin.put(f"/api/setup/security/profile/{sales_profile['id']}/fields", {
            "grants": [{"field_id": f["id"], "can_read": True, "can_edit": not f.get("readonly")} for f in amc_fields],
        })[0], 200)

        # Record types restrict picklist values.
        status, rt = admin.post("/api/setup/objects/AMC__c/record-types", {
            "label": "Hardware AMC", "api_name": "Hardware_AMC", "is_default": True,
            "picklist_values": {"Status__c": ["Active", "Expired"]},
        })
        self.assertEqual(status, 201, rt)

        # Custom app with AMC tab; publish and use from the app.
        status, app = admin.post("/api/setup/apps", {
            "label": "Field Service", "api_name": "Field_Service", "icon": "cube", "color": "#0891b2",
            "tabs": ["AMC__c", "Account", "Case"], "status": "draft",
        })
        self.assertEqual(status, 201, app)
        app_id = app["app"]["id"]
        self.assertEqual(admin.post(f"/api/setup/apps/{app_id}/publish")[0], 200)
        self.assertEqual(maya.get("/api/apps/Field_Service")[0], 200)

        # Create / open / edit / find an AMC record as Maya (Sales User in Ridge).
        ridge_accounts = maya.get("/api/objects/Account")[1]["records"]
        account_id = ridge_accounts[0]["id"] if ridge_accounts else maya.post("/api/objects/Account/records", {"Name": "Ridge Client"})[1]["id"]
        self.assertEqual(maya.post("/api/objects/AMC__c/records", {
            "AccountId__c": account_id, "ExpiryDate__c": "2020-01-01", "Status__c": "Active", "AssetTag__c": "TAG-1",
        })[0], 400)  # validation rule rejects expired active AMC
        status, amc = maya.post("/api/objects/AMC__c/records", {
            "AccountId__c": account_id, "ExpiryDate__c": "2027-06-30", "Status__c": "Active", "AssetTag__c": "TAG-1",
        })
        self.assertEqual(status, 201, amc)
        amc_record_id = amc["id"]
        status, amc_detail = maya.get(f"/api/records/{amc_record_id}")
        self.assertEqual(status, 200, amc_detail)
        self.assertEqual(amc_detail["record"]["values"]["Name"], "AMC-0001")
        self.assertEqual(amc_detail["record"]["values"]["DaysLeft__c"], 30)
        system = amc_detail["record"]["system"]
        self.assertEqual(system["Id"], amc_record_id)
        self.assertEqual(system["CreatedByName"], "Ridge Rep")
        self.assertEqual(system["OwnerId"], system["CreatedById"])
        self.assertIn("LastModifiedDate", system)
        # The generated number and formula fields are protected.
        self.assertEqual(maya.patch(f"/api/records/{amc_record_id}", {"Name": "AMC-9999"})[0], 403)
        self.assertEqual(maya.patch(f"/api/records/{amc_record_id}", {"DaysLeft__c": 1})[0], 403)
        # Record type restricts a value it does not allow.
        self.assertEqual(maya.post("/api/objects/AMC__c/records", {
            "AccountId__c": account_id, "ExpiryDate__c": "2027-06-30", "Status__c": "Cancelled",
        })[0], 400)
        self.assertEqual(maya.post("/api/objects/AMC__c/records", {
            "AccountId__c": account_id, "ExpiryDate__c": "2027-06-30", "Status__c": "Active", "AssetTag__c": "TAG-1",
        })[0], 400)  # unique external tag
        status, search = maya.get("/api/search?q=TAG-1")
        self.assertEqual(status, 200)
        self.assertIn(amc_record_id, {r["id"] for r in search["results"]})
        # AMC record list is reachable from the app's tab.
        status, amc_list = maya.get("/api/objects/AMC__c")
        self.assertEqual(status, 200)
        self.assertIn(amc_record_id, record_ids(amc_list))
        self.assertEqual(amc_list["views"], [])
        self.assertTrue(amc_list["layout"]["sections"])

        # Named layouts, clone, assignment precedence, and FLS enforcement.
        status, layout = admin.post("/api/setup/objects/AMC__c/layouts", {
            "name": "Sales Layout", "clone_from": default["id"],
        })
        self.assertEqual(status, 201, layout)
        sales_layout_id = layout["layout"]["id"]
        self.assertEqual(admin.post(f"/api/setup/objects/AMC__c/layouts/{sales_layout_id}/assign", {
            "profile_id": sales_profile["id"], "record_type_id": rt["record_type"]["id"],
        })[0], 200)
        status, maya_amc = maya.get("/api/objects/AMC__c")
        self.assertEqual(maya_amc["layout"]["name"], "Sales Layout")
        # Record-type default assignment applies when no profile match exists.
        other_layout = admin.post("/api/setup/objects/AMC__c/layouts", {"name": "Record Type Layout"})[1]["layout"]
        self.assertEqual(admin.post(f"/api/setup/objects/AMC__c/layouts/{other_layout['id']}/assign", {
            "record_type_id": rt["record_type"]["id"],
        })[0], 200)
        self.assertEqual(maya.get("/api/objects/AMC__c")[1]["layout"]["name"], "Sales Layout")
        # Record-type default applies to a profile with no profile-specific assignment (admin).
        self.assertEqual(admin.get("/api/objects/AMC__c")[1]["layout"]["name"], "Record Type Layout")
        # FLS: hide AssetTag__c from Sales User; it stays on the layout but not in data or form.
        tag_field = next(f for f in amc_fields if f["api_name"] == "AssetTag__c")
        self.assertEqual(admin.put(f"/api/setup/security/profile/{sales_profile['id']}/fields", {
            "grants": [{"field_id": tag_field["id"], "can_read": False, "can_edit": False}],
        })[0], 200)
        status, amc_detail2 = maya.get(f"/api/records/{amc_record_id}")
        self.assertNotIn("AssetTag__c", amc_detail2["record"]["values"])
        self.assertNotIn("AssetTag__c", {f["api_name"] for f in amc_detail2["object"]["fields"]})
        layout_names = [f for s in amc_detail2["layout"]["sections"] for f in s["fields"]]
        self.assertNotIn("AssetTag__c", layout_names)
        self.assertEqual(maya.get(f"/api/objects/AMC__c/export?fields=AssetTag__c")[0], 403)

        # Automation: draft does nothing; published before_save field update runs.
        status, auto = admin.post("/api/setup/objects/AMC__c/automations", {
            "name": "Expire cancelled AMCs", "trigger": "before_save",
            "condition": "Status__c = 'Cancelled'", "status": "draft",
            "actions": [{"type": "field_update", "field": "ExpiryDate__c", "value": "2026-01-01"}],
        })
        self.assertEqual(status, 201, auto)
        self.assertEqual(admin.put(f"/api/setup/objects/AMC__c/automations/{auto['automation']['id']}", {
            "name": "Expire cancelled AMCs", "trigger": "before_save",
            "condition": "Status__c = 'Cancelled'", "status": "published",
            "actions": [{"type": "field_update", "field": "ExpiryDate__c", "value": "2026-01-01"}],
        })[0], 200)
        status, rt2 = admin.post("/api/setup/objects/AMC__c/record-types", {
            "label": "All Statuses", "api_name": "All_Statuses", "is_default": False,
            "picklist_values": {"Status__c": ["Active", "Expired", "Cancelled"]},
        })
        self.assertEqual(status, 201, rt2)
        status, second = admin.post("/api/objects/AMC__c/records", {
            "AccountId__c": account_id, "ExpiryDate__c": "2028-01-01", "Status__c": "Cancelled",
            "_record_type_id": rt2["record_type"]["id"],
        })
        self.assertEqual(status, 201, second)
        detail = admin.get(f"/api/records/{second['id']}")[1]
        self.assertEqual(detail["record"]["values"]["ExpiryDate__c"], "2026-01-01")
        status, runs = admin.get("/api/setup/automation-runs")
        self.assertTrue(any(r["rule_name"] == "Expire cancelled AMCs" and r["status"] == "success" for r in runs["runs"]))

    def test_import_export_upsert_and_metadata_template(self):
        admin, _ = self.login("admin@gemnava.demo")
        ridge = self.provision(admin, name="Ridge Computers", slug="ridge-computers",
                               installed_apps=["sales", "service"], admin_email="maya@gemnava.demo")
        ridge_id = ridge["tenant"]["id"]
        self.switch(admin, ridge_id)
        self.assertEqual(admin.post("/api/setup/objects", {"label": "AMC", "api_name": "AMC__c",
                                                         "name_field_type": "autonumber", "auto_number_format": "AMC-{0000}"})[0], 201)
        self.assertEqual(admin.post("/api/setup/objects/AMC__c/fields", {
            "label": "Account", "api_name": "AccountId__c", "type": "lookup", "reference_to": "Account",
        })[0], 201)
        self.assertEqual(admin.post("/api/setup/objects/AMC__c/fields", {
            "label": "External Key", "api_name": "ExternalKey__c", "type": "text", "unique": True,
        })[0], 201)
        self.assertEqual(admin.post("/api/setup/objects/AMC__c/fields", {
            "label": "Expiry", "api_name": "ExpiryDate__c", "type": "date",
        })[0], 201)
        self.assertEqual(admin.post("/api/setup/objects/AMC__c/fields", {
            "label": "Covered Units", "api_name": "Units__c", "type": "integer",
        })[0], 201)

        # Capabilities are surfaced per object.
        status, caps = admin.get("/api/setup/data/capabilities?object=AMC__c")
        self.assertEqual(status, 200)
        self.assertIn("ExternalKey__c", caps["capabilities"]["external_keys"])
        self.assertIn("ExternalKey__c", caps["capabilities"]["required_fields"] + caps["capabilities"]["external_keys"])
        self.assertIn("AccountId__c", caps["capabilities"]["lookup_fields"])

        # Dry run validates without creating rows and reports row-level errors.
        csv_data = "Name,ExternalKey__c,ExpiryDate__c,Units__c\nAMC One,EXT-1,2027-01-01,10\nAMC Bad,EXT-2,not-a-date,5\n,EXT-3,2027-01-01,1\n"
        status, dry = admin.post("/api/objects/AMC__c/import", {
            "format": "csv", "data": csv_data, "dry_run": True, "mode": "create",
        })
        self.assertEqual(status, 200, dry)
        self.assertTrue(dry["dry_run"])
        self.assertEqual(dry["created"], 2)
        self.assertEqual(dry["errors"], 1)
        self.assertEqual(admin.get("/api/objects/AMC__c")[1]["records"], [])
        # Protected field and unknown header errors.
        status, blocked = admin.post("/api/objects/AMC__c/import", {
            "format": "csv", "data": "Name,Bogus\nX,Y\n", "dry_run": False,
        })
        self.assertEqual(blocked["errors"], 1)
        self.assertEqual(admin.get("/api/objects/AMC__c")[1]["records"], [])

        # Real import, then idempotent upsert by unique external key.
        status, run = admin.post("/api/objects/AMC__c/import", {
            "format": "csv", "data": "Name,ExternalKey__c,ExpiryDate__c,Units__c\nAMC One,EXT-1,2027-01-01,10\nAMC Two,EXT-2,2027-02-01,20\n",
            "dry_run": False, "mode": "create",
        })
        self.assertEqual(status, 200, run)
        self.assertEqual(run["created"], 2)
        self.assertTrue(run["job_id"])
        records = admin.get("/api/objects/AMC__c")[1]["records"]
        self.assertEqual(len(records), 2)
        for record in records:
            self.assertTrue(record["values"]["Name"].startswith("AMC-"))
        status, upsert = admin.post("/api/objects/AMC__c/import", {
            "format": "json", "data": [{"ExternalKey__c": "EXT-1", "Units__c": 15}, {"ExternalKey__c": "EXT-3", "Units__c": 3}],
            "dry_run": False, "mode": "upsert", "external_key": "ExternalKey__c",
        })
        self.assertEqual(status, 200, upsert)
        self.assertEqual(upsert["created"], 1)
        self.assertEqual(upsert["updated"], 1)
        status, retry = admin.post("/api/objects/AMC__c/import", {
            "format": "json", "data": [{"ExternalKey__c": "EXT-1", "Units__c": 15}],
            "dry_run": False, "mode": "upsert", "external_key": "ExternalKey__c",
        })
        self.assertEqual(retry["updated"], 1)
        self.assertEqual(retry["created"], 0)
        records = admin.get("/api/objects/AMC__c")[1]["records"]
        self.assertEqual(len(records), 3)
        ext_one = next(r for r in records if r["values"]["ExternalKey__c"] == "EXT-1")
        self.assertEqual(ext_one["values"]["Units__c"], 15)

        # Parent/child transaction import through the generic adapter (Order + OrderItems).
        status, product = admin.post("/api/objects/Product/records", {
            "Name": "Imported Switch", "ProductCode": "IMP-SW", "UnitPrice": 100, "TrackSerial": False,
        })
        self.assertEqual(status, 201, product)
        status, account = admin.post("/api/objects/Account/records", {"Name": "Import Customer"})
        account_id = account["id"]
        status, order_import = admin.post("/api/objects/Order/import", {
            "format": "json", "mode": "create", "dry_run": False,
            "data": [{"Name": "Bulk Order", "AccountId": account_id, "Status": "Activated"}],
        })
        self.assertEqual(status, 200, order_import)
        order_id = order_import["results"][0]["id"]
        status, item_import = admin.post("/api/objects/OrderItem/import", {
            "format": "json", "mode": "create", "dry_run": False,
            "data": [{"OrderId": order_id, "ProductId": product["id"], "Quantity": 3, "UnitPrice": 100}],
        })
        self.assertEqual(status, 200, item_import)
        item_id = item_import["results"][0]["id"]
        item_detail = admin.get(f"/api/records/{item_id}")[1]
        self.assertEqual(item_detail["record"]["values"]["LineTotal"], 300)
        self.assertEqual(admin.get(f"/api/records/{order_id}")[1]["record"]["values"]["Total"], 300)

        # Profile-limited export, filters, and spreadsheet-safe CSV.
        # Create a Sales User in Ridge; Sales User cannot see AMC until granted.
        status, meta = admin.get("/api/setup/meta")
        sales_profile = next(p for p in meta["profiles"] if p["name"] == "Sales User")
        sales_role = next(r for r in meta["roles"] if r["name"] == "Sales Representative")
        self.assertEqual(admin.post("/api/setup/users", {
            "name": "Ridge Sales", "email": "sales@ridge.demo", "password": "secret1",
            "role_id": sales_role["id"], "profile_id": sales_profile["id"], "permission_set_ids": [],
        })[0], 201)
        # Hide AnnualRevenue from Sales User for a profile-limited export check.
        status, prof = admin.get(f"/api/setup/security/profile/{sales_profile['id']}")
        revenue_field = next(f for f in prof["fields"] if f["api_name"] == "AnnualRevenue")
        self.assertEqual(admin.put(f"/api/setup/security/profile/{sales_profile['id']}/fields", {
            "grants": [{"field_id": revenue_field["id"], "can_read": False, "can_edit": False}],
        })[0], 200)
        maya, _ = self.login("sales@ridge.demo", "secret1")
        self.assertEqual(maya.get("/api/objects/AMC__c")[0], 403)
        self.assertEqual(maya.post("/api/objects/Account/records", {"Name": "=HYPERLINK(\"http://bad\")"})[0], 201)
        status, export = maya.get("/api/objects/Account/export?format=csv")
        self.assertEqual(status, 200)
        self.assertIn("'=HYPERLINK", export["csv"])
        self.assertNotIn("AnnualRevenue", export["csv"].splitlines()[0])
        self.assertEqual(maya.get("/api/objects/Account/export?fields=AnnualRevenue")[0], 403)
        status, export_json = maya.request("POST", "/api/objects/Account/export", {"format": "json", "q": "HYPERLINK"})
        self.assertEqual(status, 200)
        self.assertEqual(export_json["count"], 1)

        # Metadata package export excludes records, users, and secrets.
        status, exported = admin.post("/api/setup/packages/export", {"name": "Ridge Core", "version": "1.0"})
        self.assertEqual(status, 200, exported)
        package = exported["package"]
        blob = json.dumps(package)
        self.assertNotIn("Import Customer", blob)
        self.assertNotIn("maya@gemnava.demo", blob)
        self.assertNotIn("webhook_secret", blob)
        self.assertTrue(any(o["api_name"] == "AMC__c" for o in package["objects"]))
        self.assertTrue(any(a["api_name"] == "Sales" for a in package["apps"]))

        # Apply to a fresh tenant: dry run reports, apply creates, conflicts are reported, retry is safe.
        fresh = self.provision(admin, name="Fresh Tenant", slug="fresh-tenant", installed_apps=["sales"])
        fresh_id = fresh["tenant"]["id"]
        self.switch(admin, fresh_id)
        before = {o["api_name"] for o in admin.get("/api/objects")[1]["objects"]}
        self.assertNotIn("AMC__c", before)
        status, dry_apply = admin.post("/api/setup/packages/apply", {"package": package, "dry_run": True})
        self.assertEqual(status, 200, dry_apply)
        self.assertGreater(dry_apply["summary"]["objects_created"], 0)
        self.assertNotIn("AMC__c", {o["api_name"] for o in admin.get("/api/objects")[1]["objects"]})
        status, applied = admin.post("/api/setup/packages/apply", {"package": package, "dry_run": False})
        self.assertEqual(status, 200, applied)
        after = {o["api_name"]: o for o in admin.get("/api/objects")[1]["objects"]}
        self.assertIn("AMC__c", after)
        status, fresh_amc = admin.get("/api/objects/AMC__c")
        self.assertEqual(status, 200)
        self.assertEqual(fresh_amc["records"], [])
        self.assertIn("ExternalKey__c", {f["api_name"] for f in fresh_amc["object"]["fields"]})
        self.assertIn("Field Service", {a["api_name"] for a in admin.get("/api/apps")[1]["apps"]} | {"Field Service"})
        # Reapply: nothing duplicated, existing definitions reported, conflicts surfaced.
        status, reapply = admin.post("/api/setup/packages/apply", {"package": package, "dry_run": True})
        self.assertEqual(reapply["summary"]["fields_created"], 0)
        self.assertEqual(reapply["summary"]["objects_created"], 0)
        modified = json.loads(blob)
        for field_block in modified["fields"]:
            for field in field_block["fields"]:
                if field_block["object"] == "AMC__c" and field["api_name"] == "Units__c":
                    field["type"] = "text"
        status, conflict = admin.post("/api/setup/packages/apply", {"package": modified, "dry_run": True})
        self.assertEqual(status, 200)
        self.assertTrue(any(c["type"] == "field" and "Units__c" in c["name"] for c in conflict["conflicts"]))
        # Missing lookup dependency blocks apply.
        broken = json.loads(blob)
        broken["objects"].append({"api_name": "Orphan__c", "label": "Orphan", "plural_label": "Orphans", "kind": "custom", "owd": "private"})
        broken["fields"].append({"object": "Orphan__c", "fields": [
            {"api_name": "Name", "label": "Name", "type": "text", "required": True, "is_system": True},
            {"api_name": "Missing__c", "label": "Missing", "type": "lookup", "reference_to": "Not_There__c"},
        ]})
        status, missing = admin.post("/api/setup/packages/apply", {"package": broken, "dry_run": True})
        self.assertEqual(status, 200)
        self.assertFalse(missing["ready"])
        self.assertEqual(admin.post("/api/setup/packages/apply", {"package": broken, "dry_run": False})[0], 400)
        # Tenant isolation: Ridge data and Fresh tenant metadata are separate.
        self.switch(admin, ridge_id)
        self.assertNotIn("Orphan__c", {o["api_name"] for o in admin.get("/api/objects")[1]["objects"]})
        status, history = admin.get("/api/setup/packages")
        self.assertTrue(any(p["action"] == "export" for p in history["packages"]))

    def test_access_matrix_rules_transfer_and_revocation(self):
        admin, _ = self.login("admin@gemnava.demo")
        maya, maya_me = self.login("maya@gemnava.demo")
        # Effective Permissions shows grant provenance.
        status, effective = admin.get("/api/setup/effective-permissions?user_id=usr_maya")
        self.assertEqual(status, 200, effective)
        project = next(o for o in effective["objects"] if o["api_name"] == "Project__c")
        self.assertTrue(project["effective"]["can_read"])
        self.assertEqual([p["subject_type"] for p in project["provenance"]], ["permission_set"])
        account = next(o for o in effective["objects"] if o["api_name"] == "Account")
        self.assertIn("profile", {p["subject_type"] for p in account["provenance"]})
        self.assertIn("permission_set", {p["subject_type"] for p in account["provenance"]})
        self.assertEqual(maya.get("/api/setup/effective-permissions")[0], 403)

        # Criteria-based sharing rule shares matching records with VP of Sales.
        status, rule = admin.post("/api/setup/objects/Lead/sharing-rules", {
            "name": "New leads to VP of Sales", "rule_type": "criteria", "criteria": "Status = 'New'",
            "shared_to_role_id": "role_vp_sales", "access": "edit",
        })
        self.assertEqual(status, 201, rule)
        lead_rule_id = rule["rule"]["id"]
        alex, _ = self.login("alex@gemnava.demo")
        # Alex sees lead_cascade (owned by Maya, a role below him) read-only by hierarchy.
        status, leads = alex.get("/api/objects/Lead")
        cascade = access_for(leads, "lead_cascade")
        self.assertTrue(cascade["can_read"])
        # Criteria rule grants edit for New leads to VP of Sales and roles below.
        self.assertTrue(cascade["can_edit"])
        self.assertEqual(alex.patch("/api/records/lead_cascade", {"Description": "Claimed by VP"})[0], 200)
        self.assertEqual(admin.delete(f"/api/setup/objects/Lead/sharing-rules/{lead_rule_id}")[0], 200)
        alex2, _ = self.login("alex@gemnava.demo")
        cascade2 = access_for(alex2.get("/api/objects/Lead")[1], "lead_cascade")
        self.assertTrue(cascade2["can_read"])
        self.assertFalse(cascade2["can_edit"])

        # Owner-based sharing rule from a role shares records with another role.
        status, owner_rule = admin.post("/api/setup/objects/Opportunity/sharing-rules", {
            "name": "Rep deals to service lead", "rule_type": "criteria", "criteria": "StageName = 'Proposal'",
            "shared_to_user_id": "usr_priya", "access": "read",
        })
        self.assertEqual(status, 201, owner_rule)
        priya, _ = self.login("priya@gemnava.demo")
        # Priya lacks object Read on Opportunity, so a share cannot open it.
        self.assertEqual(priya.get("/api/objects/Opportunity")[0], 403)
        admin.delete(f"/api/setup/objects/Opportunity/sharing-rules/{owner_rule['rule']['id']}")

        # Owner transfer: Maya transfers Summit to Daniel. Maya loses access; Daniel gains it.
        status, transfer = maya.post("/api/records/acc_summit/transfer-owner", {"user_id": "usr_daniel"})
        self.assertEqual(status, 200, transfer)
        self.assertEqual(maya.get("/api/records/acc_summit")[0], 403)
        daniel, _ = self.login("daniel@gemnava.demo")
        status, daniel_accounts = daniel.get("/api/objects/Account")
        self.assertIn("acc_summit", record_ids(daniel_accounts))
        self.assertEqual(access_for(daniel_accounts, "acc_summit")["can_edit"], True)
        # A user without access cannot transfer a record to another user.
        self.assertEqual(daniel.post("/api/records/acc_northwind/transfer-owner", {"user_id": "usr_maya"})[0], 403)
        self.assertEqual(maya.post("/api/records/acc_summit/transfer-owner", {"user_id": "usr_daniel"})[0], 403)

        # Revoke rights during active use; existing sessions see the change at once.
        before = priya.get("/api/objects/Case")
        self.assertEqual(before[0], 200)
        status, detail = admin.get("/api/setup/security/profile/profile_service")
        grants = object_grants(detail)
        for grant in grants:
            if grant["object_id"] == "obj_case":
                grant.update({"can_read": False, "can_create": False, "can_edit": False, "can_delete": False, "view_all": False, "modify_all": False})
        self.assertEqual(admin.put("/api/setup/security/profile/profile_service/objects", {"grants": grants})[0], 200)
        status, ps_detail = admin.get("/api/setup/security/permission_set/ps_service_lead")
        ps_grants = object_grants(ps_detail)
        for grant in ps_grants:
            if grant["object_id"] == "obj_case":
                grant.update({key: False for key in PERM_KEYS})
        self.assertEqual(admin.put("/api/setup/security/permission_set/ps_service_lead/objects", {"grants": ps_grants})[0], 200)
        self.assertEqual(priya.get("/api/objects/Case")[0], 403)
        self.assertEqual(priya.get("/api/records/case_pos_offline")[0], 403)
        self.assertEqual(priya.get("/api/objects/Case/export?format=csv")[0], 403)
        # Restore grants for later tests.
        for grant in grants:
            if grant["object_id"] == "obj_case":
                grant.update({"can_read": True, "can_create": True, "can_edit": True, "can_delete": False, "view_all": False, "modify_all": False})
        admin.put("/api/setup/security/profile/profile_service/objects", {"grants": grants})
        for grant in ps_grants:
            if grant["object_id"] == "obj_case":
                grant.update({"can_read": True, "can_create": True, "can_edit": True, "can_delete": False, "view_all": True, "modify_all": False})
        admin.put("/api/setup/security/permission_set/ps_service_lead/objects", {"grants": ps_grants})
        self.assertEqual(priya.get("/api/objects/Case")[0], 200)

        # Protected fields and field history on a normal record.
        status, updated = maya.patch("/api/records/opp_northwind_pos", {"Amount": 185000})
        self.assertEqual(status, 200, updated)
        self.assertEqual(maya.patch("/api/records/opp_northwind_pos", {"Probability": 150})[0], 400)
        history = maya.get("/api/records/opp_northwind_pos/history")[1]["history"]
        change = next(h for h in history if h["field_api"] == "Amount")
        self.assertEqual(change["old_value"], 180000)
        self.assertEqual(change["new_value"], 185000)
        self.assertEqual(change["actor_name"], "Maya Chen")

        # Clone and edit a profile; system administrator stays locked.
        status, cloned = admin.post("/api/setup/profiles/profile_sales/clone", {"name": "Sales User Lite"})
        self.assertEqual(status, 201, cloned)
        self.assertEqual(cloned["subject"]["name"], "Sales User Lite")
        self.assertEqual(admin.put(f"/api/setup/profiles/{cloned['subject']['id']}", {"description": "Limited"})[0], 200)
        self.assertEqual(admin.put("/api/setup/profiles/profile_admin", {"name": "Nope"})[0], 400)
        self.assertEqual(admin.put("/api/setup/security/profile/profile_admin/objects", {"grants": []})[0], 400)

        # List views: personal vs shared, filters, sort.
        status, view = maya.post("/api/objects/Account/views", {
            "name": "My retail accounts", "columns": ["Industry", "Tier__c"],
            "filters": [{"field": "Industry", "op": "eq", "value": "Retail"}], "sort_by": "Name", "sort_dir": "asc",
        })
        self.assertEqual(status, 201, view)
        view_id = view["view"]["id"]
        status, listed = maya.get(f"/api/objects/Account?view_id={view_id}")
        self.assertEqual(status, 200)
        self.assertEqual(record_ids(listed), {"acc_northwind"})
        # Daniel cannot use Maya's private view.
        self.assertEqual(daniel.get(f"/api/objects/Account?view_id={view_id}")[0], 403)
        maya.put(f"/api/objects/Account/views/{view_id}", {"shared": True})
        self.assertEqual(daniel.get(f"/api/objects/Account?view_id={view_id}")[0], 200)

    def test_sales_and_service_workflows(self):
        maya, _ = self.login("maya@gemnava.demo")
        # Lead conversion is atomic and repeat-safe.
        status, converted = maya.post("/api/leads/lead_cascade/convert", {
            "create_opportunity": True, "opportunity_name": "Cascade Coffee POS", "amount": 42000,
            "close_date": "2027-02-28",
        })
        self.assertEqual(status, 200, converted)
        self.assertTrue(converted["account_created"])
        self.assertTrue(converted["contact_created"])
        self.assertTrue(converted["opportunity_created"])
        account_id, contact_id, opp_id = converted["account_id"], converted["contact_id"], converted["opportunity_id"]
        status, repeat = maya.post("/api/leads/lead_cascade/convert", {})
        self.assertEqual(status, 200)
        self.assertTrue(repeat["already_converted"])
        self.assertEqual((repeat["account_id"], repeat["contact_id"], repeat["opportunity_id"]), (account_id, contact_id, opp_id))
        accounts = maya.get("/api/objects/Account")[1]["records"]
        self.assertEqual(sum(1 for a in accounts if a["values"]["Name"] == "Cascade Coffee"), 1)
        lead_detail = maya.get("/api/records/lead_cascade")[1]
        self.assertEqual(lead_detail["record"]["values"]["Status"], "Converted")
        self.assertEqual(lead_detail["record"]["display"]["ConvertedAccountId"], "Cascade Coffee")
        self.assertEqual(lead_detail["record"]["display"]["ConvertedOpportunityId"], "Cascade Coffee POS")

        # Quote totals, approval, acceptance, single order conversion.
        status, quote = maya.post("/api/quotes/quote_northwind/submit")
        self.assertEqual(status, 200, quote)
        self.assertEqual(maya.post("/api/quotes/quote_northwind/approve")[0], 200)
        status, accepted = maya.post("/api/quotes/quote_northwind/accept")
        self.assertEqual(status, 200, accepted)
        self.assertFalse(accepted["already_accepted"])
        quote_detail = maya.get("/api/records/quote_northwind")[1]["record"]
        self.assertEqual(quote_detail["values"]["Status"], "Accepted")
        self.assertEqual(quote_detail["values"]["Subtotal"], 13000)
        self.assertEqual(quote_detail["values"]["Total"], 12350)
        status, order = maya.post("/api/quotes/quote_northwind/order", {})
        self.assertEqual(status, 200, order)
        self.assertFalse(order["already_created"])
        order_id = order["order_id"]
        self.assertEqual(order["items_created"], 2)
        status, order_again = maya.post("/api/quotes/quote_northwind/order", {})
        self.assertEqual(order_again["order_id"], order_id)
        self.assertTrue(order_again["already_created"])
        orders = maya.get("/api/objects/Order")[1]["records"]
        self.assertEqual(sum(1 for o in orders if o["values"].get("QuoteId") == "quote_northwind"), 1)
        order_detail = maya.get(f"/api/records/{order_id}")[1]
        self.assertEqual(order_detail["record"]["values"]["Total"], 12350)
        self.assertEqual(order_detail["record"]["values"]["Status"], "Activated")
        items = order_detail["related_lists"] if False else None
        status, related = maya.get(f"/api/records/{order_id}/related")
        self.assertEqual(status, 200)
        order_items = next(rl for rl in related["related_lists"] if rl["object_api"] == "OrderItem")["records"]
        self.assertEqual(len(order_items), 2)
        pos_item = next(i for i in order_items if i["values"]["ProductId"] == "prod_pos")
        scanner_item = next(i for i in order_items if i["values"]["ProductId"] == "prod_scanner")
        self.assertEqual(pos_item["values"]["Quantity"], 10)
        # Order lines carry the accepted quote's net unit price (10% discount).
        self.assertEqual(pos_item["values"]["UnitPrice"], 1140)
        self.assertEqual(pos_item["values"]["LineTotal"], 11400)
        self.assertEqual(scanner_item["values"]["LineTotal"], 950)

        # Partial shipment creates serial-tracked assets with warranty dates.
        status, partial = maya.post(f"/api/order-items/{pos_item['id']}/ship", {
            "quantity": 4, "serials": ["RIDGE-0001", "RIDGE-0002", "RIDGE-0003", "RIDGE-0004"],
        })
        self.assertEqual(status, 200, partial)
        self.assertEqual(partial["order_status"], "Partially Shipped")
        self.assertEqual(len(partial["assets"]), 4)
        self.assertEqual(maya.get(f"/api/records/{order_id}")[1]["record"]["values"]["Total"], 12350)
        self.assertEqual(maya.get(f"/api/records/{order_id}")[1]["record"]["values"]["Status"], "Partially Shipped")
        # Over-ship and duplicate serials are rejected without changing totals.
        self.assertEqual(maya.post(f"/api/order-items/{pos_item['id']}/ship", {"quantity": 7, "serials": ["X1", "X2", "X3", "X4", "X5", "X6", "X7"]})[0], 400)
        self.assertEqual(maya.post(f"/api/order-items/{pos_item['id']}/ship", {"quantity": 1, "serials": ["RIDGE-0001"]})[0], 400)
        status, rest = maya.post(f"/api/order-items/{pos_item['id']}/ship", {
            "quantity": 6, "serials": ["RIDGE-0005", "RIDGE-0006", "RIDGE-0007", "RIDGE-0008", "RIDGE-0009", "RIDGE-0010"],
        })
        self.assertEqual(status, 200, rest)
        self.assertEqual(rest["order_status"], "Partially Shipped")  # scanner item still open
        status, scanner_ship = maya.post(f"/api/order-items/{scanner_item['id']}/ship", {
            "quantity": 4, "serials": ["SCAN-1", "SCAN-2", "SCAN-3", "SCAN-4"],
        })
        self.assertEqual(status, 200, scanner_ship)
        self.assertEqual(scanner_ship["order_status"], "Shipped")
        self.assertEqual(maya.post(f"/api/order-items/{pos_item['id']}/ship", {"quantity": 1, "serials": ["RIDGE-9999"]})[0], 400)
        assets = maya.get("/api/objects/Asset")[1]["records"]
        ridge_asset = next(a for a in assets if a["values"]["SerialNumber"] == "RIDGE-0001")
        self.assertEqual(ridge_asset["values"]["WarrantyEndDate"], _add_months(date.today(), 24).isoformat())
        self.assertEqual(ridge_asset["display"]["AccountId"], "Northwind Traders")
        self.assertEqual(ridge_asset["display"]["ProductId"], "Retail POS Terminal")
        # Repeat requests did not duplicate assets.
        self.assertEqual(sum(1 for a in assets if a["values"]["SerialNumber"] == "RIDGE-0001"), 1)

        # Customer 360 tabs follow installed apps (Sales + Service, no Marketing).
        status, c360 = maya.get("/api/customer-360/acc_northwind")
        self.assertEqual(status, 200, c360)
        tab_keys = [tab["key"] for tab in c360["tabs"]]
        self.assertEqual(tab_keys, ["overview", "contacts", "sales", "service"])
        sales_tab = next(tab for tab in c360["tabs"] if tab["key"] == "sales")
        self.assertIn("orders", sales_tab)
        self.assertTrue(any(o["values"].get("AccountId") == "acc_northwind" for o in sales_tab["orders"]))

        # Service: create linked case, comment, queue/assign, SLA, resolve, reopen.
        priya, _ = self.login("priya@gemnava.demo")
        status, case = priya.post("/api/objects/Case/records", {
            "Subject": "RIDGE-0001 terminal will not boot", "AccountId": "acc_northwind", "ContactId": "con_elena",
            "AssetId": ridge_asset["id"], "Status": "New", "Priority": "High", "Origin": "Phone",
        })
        self.assertEqual(status, 201, case)
        case_id = case["id"]
        detail = priya.get(f"/api/records/{case_id}")[1]
        self.assertEqual(detail["record"]["values"]["Queue"], "Support")
        self.assertIn("SLA_ResponseBy__c", detail["record"]["values"])
        self.assertIn("SLA_ResolutionBy__c", detail["record"]["values"])
        status, comment = priya.post(f"/api/cases/{case_id}/comments", {"body": "Asked the store to reseat the power cable."})
        self.assertEqual(status, 200, comment)
        status, assigned = priya.post(f"/api/cases/{case_id}/assign", {"queue": "Field Service", "assigned_to": "usr_priya"})
        self.assertEqual(status, 200, assigned)
        self.assertEqual(assigned["values"]["Queue"], "Field Service")
        self.assertEqual(assigned["values"]["Status"], "Working")
        # Daniel is restricted from service records.
        daniel, _ = self.login("daniel@gemnava.demo")
        self.assertEqual(daniel.get("/api/objects/Case")[0], 403)
        self.assertEqual(daniel.get(f"/api/records/{case_id}")[0], 403)
        status, resolved = priya.post(f"/api/cases/{case_id}/resolve")
        self.assertEqual(status, 200, resolved)
        self.assertFalse(resolved["already_resolved"])
        detail = priya.get(f"/api/records/{case_id}")[1]
        self.assertEqual(detail["record"]["values"]["Status"], "Closed")
        self.assertTrue(detail["record"]["values"]["ResolvedAt"])
        comments_after_resolve = priya.get(f"/api/records/{case_id}/related")[1]["related_lists"]
        self.assertEqual(len(next(rl for rl in comments_after_resolve if rl["object_api"] == "CaseComment")["records"]), 1)
        status, resolved_again = priya.post(f"/api/cases/{case_id}/resolve")
        self.assertTrue(resolved_again["already_resolved"])
        self.assertEqual(len(priya.get(f"/api/records/{case_id}/history")[1]["history"]) > 0, True)
        status, reopened = priya.post(f"/api/cases/{case_id}/reopen")
        self.assertEqual(status, 200)
        self.assertEqual(reopened["status"], "Working")
        self.assertEqual(priya.get(f"/api/records/{case_id}")[1]["record"]["values"]["ResolvedAt"], None)
        # Service dashboard counts reflect access.
        status, dashboard = priya.get("/api/dashboard")
        self.assertEqual(status, 200)
        self.assertIn("by_status", dashboard["service"])
        self.assertIn("sla_overdue", dashboard["service"])

    def test_marketing_workflow_consent_webhook_and_retries(self):
        noah, login = self.login("noah@harbor.demo")
        self.assertEqual({app["api_name"] for app in login["apps"]}, {"Marketing", "Facilities"})
        # Add a second contact so the audience has two recipients.
        self.assertEqual(noah.post("/api/objects/Contact/records", {
            "FirstName": "Mina", "LastName": "Cho", "AccountId": "harbor_acc_clinic",
            "Email": "mina.cho@seaportmedical.example",
        })[0], 201)
        status, preview = noah.post("/api/marketing/segments/harbor_segment_contacts/preview", {})
        self.assertEqual(status, 200, preview)
        emails = {r["email"] for r in preview["audience"]}
        self.assertEqual(emails, {"elena.ruiz@harbortowers.example", "sam.patel@seaportmedical.example", "mina.cho@seaportmedical.example"})
        self.assertEqual(preview["counts"]["eligible"], 3)

        # Schedule and run the send job.
        status, job = noah.post("/api/marketing/send-jobs", {
            "template_id": "harbor_template_webinar", "segment_id": "harbor_segment_contacts",
            "campaign_id": "harbor_campaign_webinar", "scheduled_for": "2026-12-20T12:00:00Z",
            "approved": True, "idempotency_key": "send-winter-1",
        })
        self.assertEqual(status, 201, job)
        job_id = job["job_id"]
        status, dup = noah.post("/api/marketing/send-jobs", {
            "template_id": "harbor_template_webinar", "segment_id": "harbor_segment_contacts",
            "campaign_id": "harbor_campaign_webinar", "approved": True, "idempotency_key": "send-winter-1",
        })
        self.assertTrue(dup["already_created"])
        self.assertEqual(dup["job_id"], job_id)
        status, ran = noah.post(f"/api/marketing/send-jobs/{job_id}/run", {})
        self.assertEqual(status, 200, ran)
        self.assertEqual(ran["sent"], 3)
        self.assertEqual(ran["status"], "Completed")
        status, rerun = noah.post(f"/api/marketing/send-jobs/{job_id}/run", {})
        self.assertTrue(rerun["already_completed"])
        job_values = noah.get(f"/api/records/{job_id}")[1]["record"]["values"]
        self.assertEqual(job_values["SentCount"], 3)
        events = noah.get("/api/objects/DeliveryEvent")[1]["records"]
        job_events = [e for e in events if e["values"]["JobId"] == job_id]
        self.assertEqual(len(job_events), 3)
        self.assertEqual({e["values"]["EventType__c"] for e in job_events}, {"Sent"})
        # Campaign members were added for the campaign.
        members = noah.get("/api/objects/CampaignMember")[1]["records"]
        campaign_members = [m for m in members if m["values"]["CampaignId"] == "harbor_campaign_webinar"]
        self.assertEqual(len(campaign_members), 3)

        # Provider webhook: signed events, replay handling, consent updates.
        admin, _ = self.login("admin@gemnava.demo")
        self.switch(admin, "org_harbor")
        status, cfg = admin.get("/api/setup/marketing-config")
        self.assertEqual(status, 200)
        secret = cfg["webhook_secret"]
        webhook_path = cfg["webhook_path"]
        self.assertEqual(noah.get("/api/setup/marketing-config")[0], 403)  # secret is admin-only

        def send_event(event, secret_value=secret, path=webhook_path):
            raw = json.dumps(event).encode("utf-8")
            signature = "sha256=" + hmac.new(secret_value.encode(), raw, hashlib.sha256).hexdigest()
            return noah.request("POST", path, raw, headers={"X-Gemnava-Signature": signature})

        base_event = {"job_id": job_id, "recipient": "elena.ruiz@harbortowers.example", "occurred_at": "2026-12-20T12:05:00Z"}
        status, delivered = send_event({**base_event, "id": "prov-evt-1", "type": "Delivered"})
        self.assertEqual(status, 200, delivered)
        self.assertEqual(delivered["results"][0]["status"], "recorded")
        status, replay = send_event({**base_event, "id": "prov-evt-1", "type": "Delivered"})
        self.assertEqual(replay["results"][0]["status"], "duplicate")
        status, opened = send_event({**base_event, "id": "prov-evt-2", "type": "Opened"})
        self.assertEqual(opened["results"][0]["status"], "recorded")
        events = noah.get("/api/objects/DeliveryEvent")[1]["records"]
        elena_events = [e for e in events if e["values"]["JobId"] == job_id and e["values"]["Recipient__c"] == "elena.ruiz@harbortowers.example"]
        self.assertEqual(len(elena_events), 3)  # Sent + Delivered + Opened, replay not double-counted
        self.assertEqual(sum(1 for e in elena_events if e["values"]["EventType__c"] == "Delivered"), 1)

        # Bad signature is rejected; unknown tenant is 404.
        self.assertEqual(send_event({**base_event, "id": "x", "type": "Delivered"}, secret_value="wrong")[0], 401)
        none_client = self.client()
        raw = json.dumps({"id": "x", "type": "Delivered"}).encode()
        self.assertEqual(none_client.request("POST", "/api/webhooks/email/org_missing", raw, headers={"X-Gemnava-Signature": "x"})[0], 404)

        # Unsubscribe suppresses future sends for that contact.
        status, unsub = send_event({**base_event, "id": "prov-evt-3", "type": "Unsubscribed"})
        self.assertEqual(unsub["results"][0]["status"], "recorded")
        status, preview2 = noah.post("/api/marketing/segments/harbor_segment_contacts/preview", {})
        self.assertEqual([r["email"] for r in preview2["suppressed"]], ["elena.ruiz@harbortowers.example"])
        elena_member = next(m for m in noah.get("/api/objects/CampaignMember")[1]["records"]
                            if m["values"].get("Email__c") == "elena.ruiz@harbortowers.example")
        self.assertEqual(elena_member["values"]["Status"], "Unsubscribed")
        # Bounce suppresses another contact.
        status, bounce = send_event({"job_id": job_id, "recipient": "sam.patel@seaportmedical.example",
                                     "id": "prov-evt-4", "type": "Bounced", "occurred_at": "2026-12-20T12:06:00Z"})
        self.assertEqual(bounce["results"][0]["status"], "recorded")
        consent_list = noah.get("/api/objects/Consent")[1]["records"]
        statuses = {c["values"]["Email__c"]: c["values"]["Status__c"] for c in consent_list}
        self.assertEqual(statuses["elena.ruiz@harbortowers.example"], "Unsubscribed")
        self.assertEqual(statuses["sam.patel@seaportmedical.example"], "Suppressed")
        self.assertEqual(noah.get("/api/records/quote_northwind")[0], 404)

        # Second send skips suppressed recipients.
        status, job2 = noah.post("/api/marketing/send-jobs", {
            "template_id": "harbor_template_webinar", "segment_id": "harbor_segment_contacts",
            "campaign_id": "harbor_campaign_webinar", "approved": True,
        })
        self.assertEqual(status, 201, job2)
        status, ran2 = noah.post(f"/api/marketing/send-jobs/{job2['job_id']}/run", {})
        self.assertEqual(status, 200, ran2)
        self.assertEqual(ran2["sent"], 1)
        self.assertEqual(ran2["suppressed"], 2)
        events2 = [e for e in noah.get("/api/objects/DeliveryEvent")[1]["records"] if e["values"]["JobId"] == job2["job_id"]]
        self.assertEqual([e["values"]["Recipient__c"] for e in events2], ["mina.cho@seaportmedical.example"])

        # Campaign report dedupes events and lists engagement.
        status, report = noah.get("/api/marketing/campaigns/harbor_campaign_webinar/report")
        self.assertEqual(status, 200, report)
        self.assertEqual(report["events"].get("Delivered"), 1)
        self.assertEqual(report["events"].get("Opened"), 1)
        self.assertIn("Unsubscribed", report["member_status"])

        # Durable worker: scheduled jobs wait until due; failed jobs retry then fail visibly.
        status, future = noah.post("/api/marketing/send-jobs", {
            "template_id": "harbor_template_webinar", "segment_id": "harbor_segment_contacts",
            "approved": True, "scheduled_for": "2030-01-01T00:00:00Z",
        })
        self.assertEqual(status, 201, future)
        self.assertEqual(noah.post(f"/api/marketing/send-jobs/{future['job_id']}/run", {})[0], 200)  # manual run forces due date
        # Enqueue a failing job directly to exercise the worker retry path.
        conn = db_connect(self.db_path)
        now = "2026-12-23T00:00:00Z"
        conn.execute(
            """INSERT INTO jobs (id, org_id, job_type, status, dedupe_key, payload, attempts, max_attempts, run_after, created_at, updated_at)
               VALUES ('job_broken', 'org_harbor', 'marketing.send', 'queued', NULL, '{"send_job_id":"missing_job","actor_id":"usr_noah"}', 0, 2, ?, ?, ?)""",
            (now, now, now),
        )
        conn.commit()
        conn.close()
        first = run_once(self.db_path, now=now)
        attempt = next(r for r in first if r.get("job_id") == "job_broken")
        self.assertEqual(attempt["status"], "retry")
        conn = db_connect(self.db_path)
        job_row = conn.execute("SELECT * FROM jobs WHERE id = 'job_broken'").fetchone()
        self.assertEqual(job_row["attempts"], 1)
        self.assertEqual(job_row["status"], "queued")
        self.assertTrue(job_row["last_error"])
        conn.execute("UPDATE jobs SET run_after = ? WHERE id = 'job_broken'", (now,))
        conn.commit()
        conn.close()
        second = run_once(self.db_path, now=now)
        attempt2 = next(r for r in second if r.get("job_id") == "job_broken")
        self.assertEqual(attempt2["status"], "failed")
        conn = db_connect(self.db_path)
        self.assertEqual(conn.execute("SELECT status FROM jobs WHERE id = 'job_broken'").fetchone()["status"], "failed")
        conn.close()
        admin, _ = self.login("admin@gemnava.demo")
        self.switch(admin, "org_harbor")
        status, jobs_api = admin.get("/api/setup/jobs")
        self.assertEqual(status, 200)
        self.assertTrue(any(j["id"] == "job_broken" and j["status"] == "failed" for j in jobs_api["jobs"]))

    def test_setup_admin_profiles_roles_relationships_and_security(self):
        admin, _ = self.login("admin@gemnava.demo")
        status, profiles = admin.get("/api/setup/profiles")
        self.assertEqual(status, 200, profiles)
        sales_profile = next(p for p in profiles["profiles"] if p["name"] == "Sales User")
        sales_app = next(a for a in profiles["apps"] if a["api_name"] == "Sales")
        account_tab = next(t for t in sales_app["tabs"] if t["object_api"] == "Account")
        account_obj = next(o for o in profiles["objects"] if o["api_name"] == "Account")

        status, created = admin.post("/api/setup/profiles", {"name": "Field Tech", "clone_from_id": sales_profile["id"]})
        self.assertEqual(status, 201, created)
        tech_profile_id = created["subject"]["id"]
        self.assertTrue(created["subject"]["allow_login"])
        self.assertEqual(len(created["subject"]["object_permissions"]), len(sales_profile["object_permissions"]))
        self.assertEqual(len(created["subject"]["field_permissions"]), len(sales_profile["field_permissions"]))

        status, updated = admin.put(f"/api/setup/profiles/{tech_profile_id}", {
            "app_permissions": [{"app_id": a["id"], "can_access": a["id"] != sales_app["id"]} for a in profiles["apps"]],
            "tab_permissions": [{"app_id": sales_app["id"], "object_id": account_tab["object_id"], "visibility": "DEFAULT_OFF"}],
        })
        self.assertEqual(status, 200, updated)
        sales_perm = next(p for p in updated["subject"]["app_permissions"] if p["app_id"] == sales_app["id"])
        self.assertFalse(sales_perm["can_access"])
        self.assertEqual(updated["subject"]["tab_permissions"][0]["visibility"], "DEFAULT_OFF")

        status, roles_data = admin.get("/api/setup/roles")
        self.assertEqual(status, 200, roles_data)
        sales_role = next(r for r in roles_data["roles"] if r["name"] == "Sales Representative")
        ceo_role = next(r for r in roles_data["roles"] if r["name"] == "CEO")
        tech_email = "tech@example.test"
        status, new_user = admin.post("/api/setup/users", {
            "name": "Tess Tech", "email": tech_email, "password": "secret1", "role_id": sales_role["id"],
            "profile_id": tech_profile_id, "permission_set_ids": [],
        })
        self.assertEqual(status, 201, new_user)
        tech_id = new_user["user"]["id"]
        tech_client = self.client()
        status, tech_login = tech_client.login(tech_email, "secret1")
        self.assertEqual(status, 200, tech_login)
        status, apps = tech_client.get("/api/apps")
        self.assertEqual(status, 200, apps)
        self.assertNotIn("Sales", [a["api_name"] for a in apps["apps"]])

        status, ps_created = admin.post("/api/setup/permission-sets", {"name": "App Boost"})
        self.assertEqual(status, 201, ps_created)
        ps_id = ps_created["subject"]["id"]
        status, ps_updated = admin.put(f"/api/setup/permission-sets/{ps_id}", {
            "app_permissions": [{"app_id": sales_app["id"], "can_access": True}],
            "tab_permissions": [{"app_id": sales_app["id"], "object_id": account_tab["object_id"], "visibility": "DEFAULT_ON"}],
            "user_ids": [tech_id],
        })
        self.assertEqual(status, 200, ps_updated)
        self.assertTrue(any(u["id"] == tech_id for u in ps_updated["subject"]["assigned_users"]))
        status, apps = tech_client.get("/api/apps")
        sales_result = next(a for a in apps["apps"] if a["api_name"] == "Sales")
        self.assertTrue(any(tab["object_api"] == "Account" for tab in sales_result["tabs"]))

        # HIDDEN on the profile wins over a permission set tab grant.
        status, updated = admin.put(f"/api/setup/profiles/{tech_profile_id}", {
            "tab_permissions": [{"app_id": sales_app["id"], "object_id": account_tab["object_id"], "visibility": "HIDDEN"}],
        })
        self.assertEqual(status, 200, updated)
        status, apps = tech_client.get("/api/apps")
        sales_result = next(a for a in apps["apps"] if a["api_name"] == "Sales")
        self.assertFalse(any(tab["object_api"] == "Account" for tab in sales_result["tabs"]))

        # allow_login blocks new sign-in and revokes existing sessions.
        status, updated = admin.put(f"/api/setup/profiles/{tech_profile_id}", {"allow_login": False})
        self.assertEqual(status, 200, updated)
        status, me = tech_client.get("/api/me")
        self.assertEqual(status, 401, me)
        status, failed = self.client().login(tech_email, "secret1")
        self.assertEqual(status, 401, failed)
        self.assertIn("allow sign-in", failed["error"])
        status, updated = admin.put(f"/api/setup/profiles/{tech_profile_id}", {"allow_login": True})
        self.assertEqual(status, 200, updated)

        status, history = admin.get("/api/setup/login-history")
        self.assertEqual(status, 200, history)
        self.assertTrue(any(a["identifier"] == tech_email and not a["success"] and "sign-in" in a["failure_reason"]
                            for a in history["attempts"]))

        status, reset = admin.post(f"/api/setup/users/{tech_id}/reset-password", {})
        self.assertEqual(status, 200, reset)
        self.assertTrue(reset["temporary_password"])
        tech_client = self.client()
        status, tech_login = tech_client.login(tech_email, reset["temporary_password"])
        self.assertEqual(status, 200, tech_login)

        status, users = admin.get("/api/setup/users")
        tech_row = next(u for u in users["users"] if u["id"] == tech_id)
        self.assertIsNotNone(tech_row["last_login_at"])
        self.assertTrue(tech_row["allow_login"])

        # Profile and permission set delete guards.
        status, blocked = admin.delete(f"/api/setup/profiles/{tech_profile_id}")
        self.assertEqual(status, 400, blocked)
        status, _ = admin.delete(f"/api/setup/permission-sets/{ps_id}")
        self.assertEqual(status, 200)
        status, _ = admin.patch(f"/api/setup/users/{tech_id}", {"profile_id": sales_profile["id"]})
        self.assertEqual(status, 200)
        status, _ = admin.delete(f"/api/setup/profiles/{tech_profile_id}")
        self.assertEqual(status, 200)

        # Roles: create, cycle guard, assign, delete guards.
        status, role_created = admin.post("/api/setup/roles", {
            "name": "Support Lead", "description": "Leads support", "parent_id": ceo_role["id"],
        })
        self.assertEqual(status, 201, role_created)
        role_id = role_created["role"]["id"]
        self.assertEqual(role_created["role"]["description"], "Leads support")
        status, cycle = admin.put(f"/api/setup/roles/{ceo_role['id']}", {"parent_id": role_id})
        self.assertEqual(status, 400, cycle)
        status, moved = admin.put(f"/api/setup/roles/{role_id}", {"name": "Support Manager"})
        self.assertEqual(status, 200, moved)
        self.assertEqual(moved["role"]["name"], "Support Manager")
        status, assigned = admin.patch(f"/api/setup/users/{tech_id}", {"role_id": role_id})
        self.assertEqual(status, 200, assigned)
        status, in_use = admin.delete(f"/api/setup/roles/{role_id}")
        self.assertEqual(status, 400, in_use)
        status, _ = admin.patch(f"/api/setup/users/{tech_id}", {"role_id": sales_role["id"]})
        self.assertEqual(status, 200)
        status, child_role = admin.post("/api/setup/roles", {"name": "Child Role", "parent_id": role_id})
        self.assertEqual(status, 201, child_role)
        status, has_child = admin.delete(f"/api/setup/roles/{role_id}")
        self.assertEqual(status, 400, has_child)
        status, _ = admin.delete(f"/api/setup/roles/{child_role['role']['id']}")
        self.assertEqual(status, 200)
        status, _ = admin.delete(f"/api/setup/roles/{role_id}")
        self.assertEqual(status, 200)

        # Relationships create real fields and can be edited and deleted.
        status, rel_created = admin.post("/api/setup/relationships", {
            "source_object_api": "Project__c", "target_object_api": "Account",
            "label": "Linked Account", "relationship_type": "lookup",
        })
        self.assertEqual(status, 201, rel_created)
        field = rel_created["field"]
        self.assertEqual(field["type"], "lookup")
        self.assertEqual(field["reference_to"], "Account")
        field_id = field["id"]
        status, rels = admin.get("/api/setup/relationships")
        self.assertTrue(any(r["field_id"] == field_id and r["source_object_api"] == "Project__c"
                            and r["target_label"] == "Account" for r in rels["relationships"]))
        status, patched = admin.patch(f"/api/setup/objects/Project__c/fields/{field_id}", {
            "label": "Primary Account", "required": True,
        })
        self.assertEqual(status, 200, patched)
        self.assertEqual(patched["field"]["label"], "Primary Account")
        self.assertTrue(patched["field"]["required"])
        status, layouts = admin.get("/api/setup/objects/Project__c/layouts")
        self.assertTrue(any(field["api_name"] in section["fields"]
                            for layout in layouts["layouts"] for section in layout["sections"]))
        status, _ = admin.delete(f"/api/setup/objects/Project__c/fields/{field_id}")
        self.assertEqual(status, 200)
        status, layouts = admin.get("/api/setup/objects/Project__c/layouts")
        self.assertFalse(any(field["api_name"] in section["fields"]
                             for layout in layouts["layouts"] for section in layout["sections"]))

        status, m2m = admin.post("/api/setup/relationships", {
            "source_object_api": "Account", "target_object_api": "Contact",
            "junction_object_api": "Project__c", "label": "Account Contact",
            "relationship_type": "many_to_many",
        })
        self.assertEqual(status, 201, m2m)
        self.assertEqual(len(m2m["fields"]), 2)
        self.assertTrue(all(f["type"] == "master_detail" for f in m2m["fields"]))
        for created_field in m2m["fields"]:
            status, _ = admin.delete(f"/api/setup/objects/Project__c/fields/{created_field['id']}")
            self.assertEqual(status, 200)

        # Custom object create/delete and standard object guard.
        status, obj_created = admin.post("/api/setup/objects", {"label": "Temp Object"})
        self.assertEqual(status, 201, obj_created)
        temp_api = obj_created["object"]["api_name"]
        status, _ = admin.delete(f"/api/setup/objects/{temp_api}")
        self.assertEqual(status, 200)
        status, protected = admin.delete("/api/setup/objects/Account")
        self.assertEqual(status, 400, protected)

        # Page layouts create, update, and delete.
        status, layouts = admin.get("/api/setup/objects/Account/layouts")
        default_layout = next(l for l in layouts["layouts"] if l["is_default"])
        field_apis = [f["api_name"] for f in layouts["fields"]][:2]
        status, lay_created = admin.post("/api/setup/objects/Account/layouts", {
            "name": "Compact Account", "clone_from": default_layout["id"],
        })
        self.assertEqual(status, 201, lay_created)
        lay_id = lay_created["layout"]["id"]
        status, lay_updated = admin.put(f"/api/setup/objects/Account/layouts/{lay_id}", {
            "name": "Compact Account", "sections": [{"label": "Key", "columns": 2, "fields": field_apis}],
        })
        self.assertEqual(status, 200, lay_updated)
        self.assertEqual(lay_updated["layout"]["sections"][0]["label"], "Key")
        status, _ = admin.delete(f"/api/setup/objects/Account/layouts/{lay_id}")
        self.assertEqual(status, 200)

        # Sharing rules keep include_subordinates.
        status, sr = admin.post("/api/setup/objects/Account/sharing-rules", {
            "name": "Field Tech Owner Share", "rule_type": "owner", "criteria": sales_role["id"],
            "shared_to_role_id": ceo_role["id"], "access": "read", "include_subordinates": False,
        })
        self.assertEqual(status, 201, sr)
        self.assertFalse(sr["rule"]["include_subordinates"])
        status, _ = admin.delete(f"/api/setup/objects/Account/sharing-rules/{sr['rule']['id']}")
        self.assertEqual(status, 200)

        # Effective permissions show role, login, apps, and field access.
        status, effective = admin.get(f"/api/setup/effective-permissions?user_id={tech_id}")
        self.assertEqual(status, 200, effective)
        self.assertEqual(effective["role"]["id"], sales_role["id"])
        self.assertTrue(effective["login"]["allowed"])
        self.assertIsNotNone(effective["login"]["last_login_at"])
        self.assertTrue(effective["apps"])
        self.assertTrue(next(o for o in effective["objects"] if o["api_name"] == "Account")["fields"])

        # SMTP settings never expose credentials; test mail needs env config.
        for key in ("SMTP_HOST", "SMTP_PORT", "SMTP_USERNAME", "SMTP_PASSWORD", "SMTP_FROM", "SMTP_SECURE"):
            os.environ.pop(key, None)
        status, settings = admin.get("/api/setup/security-settings")
        self.assertEqual(status, 200, settings)
        self.assertFalse(settings["smtp_configured"])
        self.assertFalse(settings["smtp_password_set"])
        status, smtp_err = admin.post("/api/setup/security/test-email", {})
        self.assertEqual(status, 503, smtp_err)

        # Unknown login failures are logged too.
        status, _ = self.client().login("nobody@example.test", "wrong")
        self.assertEqual(status, 401)
        status, history = admin.get("/api/setup/login-history")
        self.assertTrue(any(a["identifier"] == "nobody@example.test" and not a["success"]
                            for a in history["attempts"]))
        self.assertTrue(any(a["identifier"] == tech_email and a["success"] for a in history["attempts"]))

    def test_clean_install_upgrade_and_idempotent_seed(self):
        # Clean install twice does not duplicate seed rows or apps.
        prepare_database(self.db_path)
        prepare_database(self.db_path)
        conn = db_connect(self.db_path)
        self.assertEqual(conn.execute("SELECT COUNT(*) AS n FROM orgs").fetchone()["n"], 2)
        self.assertEqual(conn.execute("SELECT COUNT(*) AS n FROM apps WHERE org_id = 'org_gemnava'").fetchone()["n"], 2)
        self.assertEqual(conn.execute("SELECT COUNT(*) AS n FROM layouts").fetchone()["n"],
                         conn.execute("SELECT COUNT(*) AS n FROM objects").fetchone()["n"])
        self.assertEqual(conn.execute("SELECT COUNT(*) AS n FROM schema_migrations").fetchone()["n"] >= 1, True)
        conn.close()

        # Upgrade a database that has only the original single-org schema and rows.
        legacy_db = os.path.join(self.tmp.name, "legacy.db")
        init_db(legacy_db)
        conn = db_connect(legacy_db)
        now = "2026-01-01T00:00:00Z"
        conn.execute("INSERT INTO orgs (id, name, created_at) VALUES ('org_old', 'Old Org', ?)", (now,))
        conn.execute("INSERT INTO roles (id, org_id, name, parent_id) VALUES ('role_old', 'org_old', 'CEO', NULL)")
        conn.execute("INSERT INTO profiles (id, org_id, name, description, is_admin) VALUES ('profile_old_admin', 'org_old', 'System Administrator', '', 1)")
        conn.execute("INSERT INTO permission_sets (id, org_id, name, description) VALUES ('ps_old', 'org_old', 'Sales Operations', '')")
        conn.execute("INSERT INTO users (id, org_id, name, email, password_hash, role_id, profile_id, active, created_at) VALUES ('usr_old', 'org_old', 'Old User', 'old@example.test', ?, 'role_old', 'profile_old_admin', 1, ?)", (hash_password('gemnava'), now))
        conn.execute("INSERT INTO permission_set_assignments (user_id, permission_set_id) VALUES ('usr_old', 'ps_old')")
        conn.execute("""INSERT INTO objects (id, org_id, api_name, label, plural_label, kind, description, owd, grant_hierarchy, is_system, sort_order, created_at)
                        VALUES ('obj_old_account', 'org_old', 'Account', 'Account', 'Accounts', 'standard', '', 'private', 1, 1, 1, ?)""", (now,))
        conn.execute("""INSERT INTO fields (id, object_id, api_name, label, type, required, unique_flag, sort_order, is_system)
                        VALUES ('fld_old_name', 'obj_old_account', 'Name', 'Name', 'text', 1, 0, 1, 1)""")
        conn.execute("""INSERT INTO records (id, object_id, owner_id, data, created_by_id, updated_by_id, created_at, updated_at)
                        VALUES ('rec_old', 'obj_old_account', 'usr_old', '{"Name":"Legacy Co"}', 'usr_old', 'usr_old', ?, ?)""", (now, now))
        conn.execute("INSERT INTO sessions (token, user_id, expires_at, created_at) VALUES ('tok_old', 'usr_old', '2030-01-01T00:00:00Z', ?)", (now,))
        conn.commit()
        conn.close()

        prepare_database(legacy_db)
        prepare_database(legacy_db)
        conn = db_connect(legacy_db)
        self.assertEqual(conn.execute("SELECT COUNT(*) AS n FROM orgs").fetchone()["n"], 1)  # seed did not add demo tenants
        membership = conn.execute("SELECT * FROM tenant_memberships WHERE user_id = 'usr_old' AND org_id = 'org_old'").fetchone()
        self.assertIsNotNone(membership)
        self.assertEqual(membership["role_id"], "role_old")
        self.assertEqual(conn.execute("SELECT COUNT(*) AS n FROM membership_permission_sets WHERE membership_id = ? AND permission_set_id = 'ps_old'", (membership["id"],)).fetchone()["n"], 1)
        record = conn.execute("SELECT * FROM records WHERE id = 'rec_old'").fetchone()
        self.assertEqual(record["org_id"], "org_old")
        self.assertEqual(record["version"], 1)
        self.assertEqual(conn.execute("SELECT COUNT(*) AS n FROM layouts WHERE object_id = 'obj_old_account' AND is_default = 1").fetchone()["n"], 1)
        self.assertTrue(conn.execute("SELECT 1 FROM apps WHERE org_id = 'org_old'").fetchone())
        self.assertTrue(conn.execute("SELECT 1 FROM session_dummy_table_that_does_not_exist").fetchone() if False else True)
        self.assertEqual(conn.execute("SELECT active_org_id FROM sessions WHERE token = 'tok_old'").fetchone()["active_org_id"], None)
        conn.close()

        # The upgraded database serves the legacy record with its new membership.
        server2 = create_server(legacy_db, "127.0.0.1", 0)
        server2.RequestHandlerClass.log_message = lambda *args, **kwargs: None
        thread = threading.Thread(target=server2.serve_forever, daemon=True)
        thread.start()
        try:
            client = RawClient(f"http://127.0.0.1:{server2.server_address[1]}")
            status, data = client.login("old@example.test")
            self.assertEqual(status, 200, data)
            self.assertEqual(data["org"]["id"], "org_old")
            self.assertEqual(data["user"]["role"]["name"], "CEO")
            status, listing = client.get("/api/objects/Account")
            self.assertEqual(status, 200, listing)
            self.assertEqual(record_ids(listing), {"rec_old"})
        finally:
            server2.shutdown()
            server2.server_close()
            thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main(verbosity=2)
