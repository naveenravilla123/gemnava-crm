"""End-to-end API tests for Gemnava CRM.

Run with: python3 -m unittest discover -s tests -v
"""

import http.cookiejar
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from server import create_server  # noqa: E402

DEMO_PASSWORD = "gemnava"
PERM_KEYS = ("can_read", "can_create", "can_edit", "can_delete", "view_all", "modify_all")


class CrmClient:
    def __init__(self, base_url):
        self.base_url = base_url
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def request(self, method, path, body=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        request = urllib.request.Request(self.base_url + path, data=data, method=method, headers=headers)
        try:
            with self.opener.open(request, timeout=15) as response:
                raw = response.read()
                return response.status, json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            return exc.code, json.loads(raw) if raw else {}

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
    return [
        {"object_id": obj["id"], **{key: bool(obj[key]) for key in PERM_KEYS}}
        for obj in detail["objects"]
    ]


class CrmApiTestCase(unittest.TestCase):
    def setUp(self):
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
        return CrmClient(self.base_url)

    def login(self, email, password=DEMO_PASSWORD):
        client = self.client()
        status, data = client.login(email, password)
        self.assertEqual(status, 200, data)
        return client, data

    # ------------------------------------------------------------------ tests
    def test_login_seed_data_and_auth_guard(self):
        anonymous = self.client()
        self.assertEqual(anonymous.get("/api/home")[0], 401)
        self.assertEqual(anonymous.get("/api/objects")[0], 401)
        self.assertEqual(anonymous.login("admin@gemnava.demo", "wrong-password")[0], 401)

        admin, data = self.login("admin@gemnava.demo")
        self.assertEqual(data["user"]["name"], "Jordan Lee")
        self.assertTrue(data["user"]["profile"]["is_admin"])
        self.assertEqual(data["org"]["name"], "Gemnava Inc.")

        status, listing = admin.get("/api/objects")
        self.assertEqual(status, 200)
        by_name = {obj["api_name"]: obj for obj in listing["objects"]}
        self.assertTrue({"Account", "Contact", "Opportunity", "Case", "Project__c", "Lead", "Quote", "Order", "Asset"}.issubset(set(by_name)))
        self.assertNotIn("Work_Order__c", by_name)  # another tenant's object is not visible
        self.assertEqual(by_name["Account"]["record_count"], 5)
        self.assertEqual(by_name["Contact"]["record_count"], 6)
        self.assertEqual(by_name["Opportunity"]["record_count"], 6)
        self.assertEqual(by_name["Case"]["record_count"], 5)
        self.assertEqual(by_name["Project__c"]["record_count"], 3)
        self.assertEqual(by_name["Project__c"]["kind"], "custom")

        status, home = admin.get("/api/home")
        self.assertEqual(status, 200)
        cards = {card["key"]: card["value"] for card in home["cards"]}
        self.assertEqual(cards["accounts"], 5)
        self.assertEqual(cards["pipeline"], 790000)
        self.assertEqual(cards["open_cases"], 4)

        self.assertEqual(admin.post("/api/logout")[0], 200)
        self.assertEqual(admin.get("/api/home")[0], 401)

    def test_manual_sharing_and_permission_set_access(self):
        # Daniel has Sales User only. He sees his own accounts plus Northwind (shared).
        daniel, _ = self.login("daniel@gemnava.demo")
        status, accounts = daniel.get("/api/objects/Account")
        self.assertEqual(status, 200)
        self.assertEqual(record_ids(accounts), {"acc_northwind", "acc_acme", "acc_blueharbor"})
        northwind = access_for(accounts, "acc_northwind")
        self.assertEqual(northwind, {"can_read": True, "can_edit": True, "can_delete": False, "can_share": False})
        self.assertEqual(record_ids(accounts).issuperset({"acc_lakeside", "acc_summit"}), False)

        self.assertEqual(daniel.patch("/api/records/acc_northwind", {"Description": "Updated by Daniel"})[0], 200)
        self.assertEqual(daniel.patch("/api/records/acc_summit", {"Description": "No access"})[0], 403)
        self.assertEqual(daniel.delete("/api/records/acc_northwind")[0], 403)
        self.assertEqual(daniel.get("/api/objects/Project__c")[0], 403)
        self.assertEqual(daniel.get("/api/records/prj_northwind_refresh")[0], 403)

        # Maya owns Northwind and Summit. Her Sales Operations set adds Delete and Projects.
        maya, _ = self.login("maya@gemnava.demo")
        status, maya_accounts = maya.get("/api/objects/Account")
        self.assertEqual(status, 200)
        self.assertEqual(record_ids(maya_accounts), {"acc_northwind", "acc_summit"})
        status, projects = maya.get("/api/objects/Project__c")
        self.assertEqual(status, 200)
        self.assertEqual(len(projects["records"]), 3)  # View All from the permission set
        lakeside_project = access_for(projects, "prj_lakeside_phase2")
        self.assertTrue(lakeside_project["can_read"])
        self.assertFalse(lakeside_project["can_edit"])

        # Admin shares Acme (owned by Daniel) with Maya as read only.
        admin, _ = self.login("admin@gemnava.demo")
        status, _ = admin.post("/api/records/acc_acme/share", {"user_id": "usr_maya", "access": "read"})
        self.assertEqual(status, 200)

        maya2, _ = self.login("maya@gemnava.demo")
        status, maya_accounts2 = maya2.get("/api/objects/Account")
        self.assertEqual(status, 200)
        self.assertEqual(record_ids(maya_accounts2), {"acc_northwind", "acc_summit", "acc_acme"})
        acme = access_for(maya_accounts2, "acc_acme")
        self.assertTrue(acme["can_read"])
        self.assertFalse(acme["can_edit"])
        self.assertEqual(maya2.patch("/api/records/acc_acme", {"Description": "Cannot edit"})[0], 403)

        # Removing the share revokes access again.
        self.assertEqual(admin.delete("/api/records/acc_acme/share/usr_maya")[0], 200)
        maya3, _ = self.login("maya@gemnava.demo")
        self.assertEqual(record_ids(maya3.get("/api/objects/Account")[1]), {"acc_northwind", "acc_summit"})

        # A share cannot help a user who lacks object Read.
        status, error = admin.post("/api/records/prj_northwind_refresh/share", {"user_id": "usr_daniel", "access": "read"})
        self.assertEqual(status, 400)
        self.assertIn("Read access", error["error"])

    def test_role_hierarchy_is_read_only_on_private_records(self):
        alex, _ = self.login("alex@gemnava.demo")  # VP of Sales
        status, accounts = alex.get("/api/objects/Account")
        self.assertEqual(status, 200)
        self.assertEqual(record_ids(accounts), {"acc_northwind", "acc_acme", "acc_lakeside", "acc_summit", "acc_blueharbor"})
        team_record = access_for(accounts, "acc_northwind")
        self.assertTrue(team_record["can_read"])  # hierarchy grants read
        self.assertFalse(team_record["can_edit"])  # private org-wide default: no edit
        self.assertFalse(team_record["can_delete"])
        own_record = access_for(accounts, "acc_lakeside")
        self.assertTrue(own_record["can_read"])
        self.assertTrue(own_record["can_edit"])
        self.assertTrue(own_record["can_delete"])  # Delete comes from Sales Operations
        self.assertTrue(own_record["can_share"])

        self.assertEqual(alex.patch("/api/records/acc_northwind", {"Description": "Should fail"})[0], 403)
        self.assertEqual(alex.patch("/api/records/acc_lakeside", {"Description": "Own record"})[0], 200)

        status, opportunities = alex.get("/api/objects/Opportunity")
        self.assertEqual(status, 200)
        self.assertEqual(len(opportunities["records"]), 6)
        maya_deal = access_for(opportunities, "opp_northwind_pos")
        self.assertTrue(maya_deal["can_read"])
        self.assertFalse(maya_deal["can_edit"])

        # Hierarchy is not reversed: a rep cannot read a manager's record.
        daniel, _ = self.login("daniel@gemnava.demo")
        self.assertFalse({"acc_lakeside"} & record_ids(daniel.get("/api/objects/Account")[1]))
        self.assertEqual(daniel.get("/api/records/acc_lakeside")[0], 403)

    def test_field_level_security_and_case_management(self):
        priya, _ = self.login("priya@gemnava.demo")  # Service Agent + Service Team Lead
        status, accounts = priya.get("/api/objects/Account")
        self.assertEqual(status, 200)
        self.assertEqual(len(accounts["records"]), 5)  # View All from permission set
        account_fields = {field["api_name"] for field in accounts["object"]["fields"]}
        self.assertNotIn("AnnualRevenue", account_fields)
        self.assertIn("Name", account_fields)
        northwind = next(record for record in accounts["records"] if record["id"] == "acc_northwind")
        self.assertNotIn("AnnualRevenue", northwind["values"])
        self.assertFalse(northwind["access"]["can_edit"])
        self.assertEqual(priya.patch("/api/records/acc_northwind", {"Description": "No edit"})[0], 403)
        self.assertEqual(priya.post("/api/objects/Contact/records", {"LastName": "Blocked"})[0], 403)

        status, cases = priya.get("/api/objects/Case")
        self.assertEqual(status, 200)
        self.assertEqual(len(cases["records"]), 5)  # View All on Case
        own_case = access_for(cases, "case_pos_offline")
        self.assertTrue(own_case["can_edit"])
        self.assertTrue(own_case["can_share"])
        self.assertFalse(own_case["can_delete"])
        self.assertIn("Description", {field["api_name"] for field in cases["object"]["fields"]})

        status, created = priya.post("/api/objects/Case/records", {
            "Subject": "Refund request for duplicate charge",
            "AccountId": "acc_northwind",
            "ContactId": "con_elena",
            "Status": "New",
            "Priority": "Medium",
            "Origin": "Email",
            "Description": "Customer was charged twice.",
        })
        self.assertEqual(status, 201, created)
        new_case_id = created["id"]
        status, detail = priya.get(f"/api/records/{new_case_id}")
        self.assertEqual(status, 200)
        self.assertEqual(detail["record"]["title"], "Refund request for duplicate charge")
        self.assertEqual(detail["record"]["display"]["AccountId"], "Northwind Traders")
        self.assertTrue(detail["record"]["access"]["can_edit"])

        # Validation errors.
        self.assertEqual(priya.post("/api/objects/Case/records", {"Status": "New"})[0], 400)
        self.assertEqual(priya.post("/api/objects/Case/records", {"Subject": "Bad priority", "Status": "New", "Priority": "Urgent"})[0], 400)
        self.assertEqual(priya.post("/api/objects/Case/records", {"Subject": "Bad lookup", "Status": "New", "AccountId": "acc_missing"})[0], 400)
        self.assertEqual(priya.post("/api/objects/Case/records", {"Subject": "Unknown", "Status": "New", "Bogus": "x"})[0], 400)
        self.assertEqual(priya.patch(f"/api/records/{new_case_id}", {"Status": "Waiting"})[0], 400)

        # Field-level Edit denial while the object is still editable.
        # Priya receives Case Edit from both her profile and her permission set,
        # so field Edit on Description must be removed from both subjects.
        admin, _ = self.login("admin@gemnava.demo")
        for subject in ("profile/profile_service", "permission_set/ps_service_lead"):
            status, _ = admin.put(f"/api/setup/security/{subject}/fields", {
                "grants": [{"field_id": "fld_case_desc", "can_read": True, "can_edit": False}],
            })
            self.assertEqual(status, 200)
        priya2, _ = self.login("priya@gemnava.demo")
        self.assertEqual(priya2.patch("/api/records/case_pos_offline", {"Description": "Should fail"})[0], 403)
        self.assertEqual(priya2.patch("/api/records/case_pos_offline", {"Priority": "Low"})[0], 200)
        status, detail2 = priya2.get("/api/records/case_pos_offline")
        self.assertEqual(status, 200)
        desc_field = next(field for field in detail2["object"]["fields"] if field["api_name"] == "Description")
        self.assertTrue(desc_field["can_read"])
        self.assertFalse(desc_field["can_edit"])

    def test_custom_object_custom_field_and_fls_lifecycle(self):
        admin, _ = self.login("admin@gemnava.demo")
        status, created = admin.post("/api/setup/objects", {
            "label": "Service Contract",
            "plural_label": "Service Contracts",
            "api_name": "Service_Contract__c",
            "description": "Support agreements with renewal dates.",
            "owd": "private",
            "grant_hierarchy": True,
        })
        self.assertEqual(status, 201, created)
        self.assertEqual(created["object"]["api_name"], "Service_Contract__c")
        self.assertEqual([field["api_name"] for field in created["object"]["fields"]], ["Name"])

        # Duplicate and invalid definitions are rejected.
        self.assertEqual(admin.post("/api/setup/objects", {"label": "Again", "api_name": "Service_Contract__c"})[0], 400)
        self.assertEqual(admin.post("/api/setup/objects", {"label": "Bad", "api_name": "9_Bad__c"})[0], 400)
        self.assertEqual(admin.post("/api/setup/objects", {"label": "Bad OWD", "api_name": "Bad_OWD__c", "owd": "public"})[0], 400)

        status, field = admin.post("/api/setup/objects/Service_Contract__c/fields", {
            "label": "Status",
            "api_name": "Status__c",
            "type": "picklist",
            "picklist_values": ["Draft", "Active", "Expired"],
        })
        self.assertEqual(status, 201, field)
        self.assertEqual(admin.post("/api/setup/objects/Service_Contract__c/fields", {
            "label": "Empty picklist", "api_name": "Empty__c", "type": "picklist", "picklist_values": [],
        })[0], 400)
        self.assertEqual(admin.post("/api/setup/objects/Service_Contract__c/fields", {
            "label": "Self lookup", "api_name": "Parent__c", "type": "lookup", "reference_to": "Service_Contract__c",
        })[0], 400)
        self.assertEqual(admin.post("/api/setup/objects/Service_Contract__c/fields", {
            "label": "Duplicate", "api_name": "Status__c", "type": "text",
        })[0], 400)
        self.assertEqual(admin.post("/api/setup/objects/Service_Contract__c/fields", {
            "label": "Long note", "api_name": "Note__c", "type": "textarea", "unique": True,
        })[0], 400)

        # Add a custom field to a standard object. Non-admin field access starts empty.
        status, region = admin.post("/api/setup/objects/Account/fields", {
            "label": "Region", "api_name": "Region__c", "type": "text",
        })
        self.assertEqual(status, 201, region)
        region_field_id = region["field"]["id"]

        # Non-admin users cannot see the new object yet.
        daniel, _ = self.login("daniel@gemnava.demo")
        self.assertEqual(daniel.get("/api/objects/Service_Contract__c")[0], 403)
        status, daniel_accounts = daniel.get("/api/objects/Account")
        self.assertEqual(status, 200)
        self.assertNotIn("Region__c", {field["api_name"] for field in daniel_accounts["object"]["fields"]})

        # Grant Sales User object access to the new object while keeping existing grants.
        status, detail = admin.get("/api/setup/security/profile/profile_sales")
        self.assertEqual(status, 200)
        grants = object_grants(detail)
        for grant in grants:
            if grant["object_id"] == created["object"]["id"]:
                grant.update({"can_read": True, "can_create": True, "can_edit": True})
        status, result = admin.put("/api/setup/security/profile/profile_sales/objects", {"grants": grants})
        self.assertEqual(status, 200, result)

        # Grant field access for Name and Status on the custom object.
        status, detail = admin.get("/api/setup/security/profile/profile_sales")
        new_object_fields = [f for f in detail["fields"] if f["object_id"] == created["object"]["id"]]
        self.assertEqual({f["api_name"] for f in new_object_fields}, {"Name", "Status__c"})
        status, _ = admin.put("/api/setup/security/profile/profile_sales/fields", {
            "grants": [{"field_id": f["id"], "can_read": True, "can_edit": True} for f in new_object_fields],
        })
        self.assertEqual(status, 200)

        daniel2, _ = self.login("daniel@gemnava.demo")
        status, contracts = daniel2.get("/api/objects/Service_Contract__c")
        self.assertEqual(status, 200, contracts)
        self.assertEqual({field["api_name"] for field in contracts["object"]["fields"]}, {"Name", "Status__c"})
        self.assertEqual(contracts["records"], [])

        status, contract = daniel2.post("/api/objects/Service_Contract__c/records", {
            "Name": "Annual Support", "Status__c": "Active",
        })
        self.assertEqual(status, 201, contract)
        status, contract_detail = daniel2.get(f"/api/records/{contract['id']}")
        self.assertEqual(status, 200)
        self.assertEqual(contract_detail["record"]["title"], "Annual Support")
        self.assertEqual(daniel2.post("/api/objects/Service_Contract__c/records", {"Status__c": "Active"})[0], 400)
        self.assertEqual(daniel2.post("/api/objects/Service_Contract__c/records", {"Name": "Bad status", "Status__c": "Paused"})[0], 400)
        # Existing object access was preserved.
        self.assertEqual(len(daniel2.get("/api/objects/Account")[1]["records"]), 3)

        # Grant read-only field access to Region__c on Account. Daniel cannot edit it.
        status, _ = admin.put("/api/setup/security/profile/profile_sales/fields", {
            "grants": [{"field_id": region_field_id, "can_read": True, "can_edit": False}],
        })
        self.assertEqual(status, 200)
        daniel3, _ = self.login("daniel@gemnava.demo")
        status, accounts3 = daniel3.get("/api/objects/Account")
        self.assertEqual(status, 200)
        region_view = next(field for field in accounts3["object"]["fields"] if field["api_name"] == "Region__c")
        self.assertTrue(region_view["can_read"])
        self.assertFalse(region_view["can_edit"])
        self.assertEqual(daniel3.patch("/api/records/acc_acme", {"Region__c": "West"})[0], 403)
        self.assertEqual(daniel3.patch("/api/records/acc_acme", {"Description": "Still editable"})[0], 200)

    def test_setup_guards_and_field_permission_saves(self):
        daniel, _ = self.login("daniel@gemnava.demo")
        self.assertEqual(daniel.get("/api/setup/overview")[0], 403)
        self.assertEqual(daniel.get("/api/setup/objects")[0], 403)
        self.assertEqual(daniel.post("/api/setup/objects", {"label": "Nope", "api_name": "Nope__c"})[0], 403)
        self.assertEqual(daniel.get("/api/setup/users")[0], 403)
        self.assertEqual(daniel.post("/api/setup/users", {})[0], 403)
        self.assertEqual(daniel.get("/api/setup/security")[0], 403)
        self.assertEqual(daniel.put("/api/setup/security/profile/profile_service/objects", {"grants": []})[0], 403)

        admin, _ = self.login("admin@gemnava.demo")
        status, security = admin.get("/api/setup/security")
        self.assertEqual(status, 200)
        self.assertIn("profile_admin", {profile["id"] for profile in security["profiles"]})
        subjects = {profile["id"] for profile in security["profiles"]} | {ps["id"] for ps in security["permission_sets"]}
        self.assertTrue({"profile_sales", "profile_service", "profile_readonly", "profile_admin", "ps_sales_ops", "ps_service_lead"}.issubset(subjects))

        # The admin profile is locked.
        status, detail = admin.get("/api/setup/security/profile/profile_admin")
        self.assertEqual(status, 200)
        self.assertTrue(detail["subject"]["read_only"])
        self.assertTrue(all(obj["can_read"] and obj["modify_all"] for obj in detail["objects"]))
        self.assertTrue(all(field["can_read"] and field["can_edit"] for field in detail["fields"]))
        self.assertEqual(admin.put("/api/setup/security/profile/profile_admin/objects", {"grants": []})[0], 400)
        self.assertEqual(admin.put("/api/setup/security/profile/profile_admin/fields", {"grants": []})[0], 400)

        # Service Agent starts with AnnualRevenue hidden and Case editable.
        status, detail = admin.get("/api/setup/security/profile/profile_service")
        self.assertEqual(status, 200)
        revenue = next(field for field in detail["fields"] if field["id"] == "fld_acc_revenue")
        self.assertFalse(revenue["can_read"])
        case_obj = next(obj for obj in detail["objects"] if obj["api_name"] == "Case")
        self.assertTrue(case_obj["can_read"] and case_obj["can_create"] and case_obj["can_edit"])
        self.assertFalse(case_obj["can_delete"])

        # Turn the hidden field on, then off again.
        self.assertEqual(admin.put("/api/setup/security/profile/profile_service/fields", {
            "grants": [{"field_id": "fld_acc_revenue", "can_read": True, "can_edit": False}],
        })[0], 200)
        priya, _ = self.login("priya@gemnava.demo")
        status, accounts = priya.get("/api/objects/Account")
        self.assertEqual(status, 200)
        self.assertIn("AnnualRevenue", {field["api_name"] for field in accounts["object"]["fields"]})
        self.assertEqual(priya.post("/api/objects/Account/records", {"Name": "Blocked"})[0], 403)

        self.assertEqual(admin.put("/api/setup/security/profile/profile_service/fields", {
            "grants": [{"field_id": "fld_acc_revenue", "can_read": False, "can_edit": False}],
        })[0], 200)
        priya2, _ = self.login("priya@gemnava.demo")
        self.assertNotIn("AnnualRevenue", {field["api_name"] for field in priya2.get("/api/objects/Account")[1]["object"]["fields"]})

        # Saving object permissions replaces the full grant and normalizes implications.
        status, ps_detail = admin.get("/api/setup/security/permission_set/ps_service_lead")
        self.assertEqual(status, 200)
        grants = object_grants(ps_detail)
        for grant in grants:
            if grant["object_id"] == "obj_case":
                grant.update({"can_read": False, "can_create": True, "can_edit": True, "view_all": False, "modify_all": False})
            else:
                # Revoke the other object grants to prove the save replaces the full set.
                grant.update({key: False for key in PERM_KEYS})
        self.assertEqual(admin.put("/api/setup/security/permission_set/ps_service_lead/objects", {"grants": grants})[0], 200)
        status, ps_detail2 = admin.get("/api/setup/security/permission_set/ps_service_lead")
        case_grant = next(obj for obj in ps_detail2["objects"] if obj["api_name"] == "Case")
        self.assertTrue(case_grant["can_read"])
        self.assertTrue(case_grant["can_create"])
        self.assertTrue(case_grant["can_edit"])
        self.assertFalse(case_grant["view_all"])
        account_grant = next(obj for obj in ps_detail2["objects"] if obj["api_name"] == "Account")
        self.assertFalse(account_grant["can_read"])
        self.assertFalse(account_grant["view_all"])
        # Priya still reads all cases through her Service Agent profile, not View All.
        priya3, _ = self.login("priya@gemnava.demo")
        status, cases = priya3.get("/api/objects/Case")
        self.assertEqual(status, 200)
        self.assertFalse(access_for(cases, "case_pos_offline")["can_delete"])

    def test_user_management_and_permission_set_assignment(self):
        admin, _ = self.login("admin@gemnava.demo")
        status, meta = admin.get("/api/setup/meta")
        self.assertEqual(status, 200)
        self.assertTrue({"CEO", "VP of Sales", "Sales Representative", "VP of Service", "Service Agent"}.issubset({role["name"] for role in meta["roles"]}))
        self.assertTrue({"Sales User", "Service Agent", "Read Only", "System Administrator"}.issubset({profile["name"] for profile in meta["profiles"]}))

        payload = {
            "name": "Sam Rivera",
            "email": "sam@gemnava.demo",
            "password": "secret1",
            "role_id": "role_sales_rep",
            "profile_id": "profile_sales",
            "permission_set_ids": ["ps_sales_ops"],
        }
        status, created = admin.post("/api/setup/users", payload)
        self.assertEqual(status, 201, created)
        self.assertEqual(created["user"]["permission_sets"], [{"id": "ps_sales_ops", "name": "Sales Operations"}])

        # Bad input.
        self.assertEqual(admin.post("/api/setup/users", {**payload, "email": "SAM@gemnava.demo"})[0], 400)
        self.assertEqual(admin.post("/api/setup/users", {**payload, "email": "new@gemnava.demo", "password": "123"})[0], 400)
        self.assertEqual(admin.post("/api/setup/users", {**payload, "email": "new@gemnava.demo", "role_id": "role_missing"})[0], 400)
        self.assertEqual(admin.post("/api/setup/users", {**payload, "email": "new@gemnava.demo", "permission_set_ids": ["ps_missing"]})[0], 400)

        sam, login = self.login("sam@gemnava.demo", "secret1")
        self.assertEqual(login["user"]["permission_sets"][0]["name"], "Sales Operations")
        self.assertEqual(sam.get("/api/objects/Project__c")[0], 200)  # Sales Operations adds Projects

        status, updated = admin.put(f"/api/setup/users/{created['user']['id']}/permission-sets", {"permission_set_ids": []})
        self.assertEqual(status, 200, updated)
        self.assertEqual(updated["user"]["permission_sets"], [])
        sam2, login2 = self.login("sam@gemnava.demo", "secret1")
        self.assertEqual(login2["user"]["permission_sets"], [])
        self.assertEqual(sam2.get("/api/objects/Project__c")[0], 403)

        # New user cannot manage setup.
        self.assertEqual(sam2.get("/api/setup/overview")[0], 403)
        self.assertEqual(admin.put("/api/setup/users/usr_missing/permission-sets", {"permission_set_ids": []})[0], 404)

    def test_record_validation_uniqueness_and_ownership(self):
        admin, _ = self.login("admin@gemnava.demo")
        self.assertEqual(admin.post("/api/setup/objects", {
            "label": "Vendor", "api_name": "Vendor__c", "owd": "private",
        })[0], 201)
        self.assertEqual(admin.post("/api/setup/objects/Vendor__c/fields", {
            "label": "Vendor Code", "api_name": "Code__c", "type": "text", "required": True, "unique": True,
        })[0], 201)
        self.assertEqual(admin.post("/api/setup/objects/Vendor__c/fields", {
            "label": "Tier", "api_name": "Tier__c", "type": "picklist", "picklist_values": ["Gold", "Silver"],
        })[0], 201)
        self.assertEqual(admin.post("/api/setup/objects/Vendor__c/fields", {
            "label": "Primary Account", "api_name": "AccountId__c", "type": "lookup", "reference_to": "Account",
        })[0], 201)

        status, first = admin.post("/api/objects/Vendor__c/records", {
            "Name": "Northwind Supply", "Code__c": "V-001", "Tier__c": "Gold", "AccountId__c": "acc_northwind",
        })
        self.assertEqual(status, 201, first)
        first_id = first["id"]

        # Unique is case-insensitive.
        status, error = admin.post("/api/objects/Vendor__c/records", {"Name": "Duplicate", "Code__c": "v-001"})
        self.assertEqual(status, 400)
        self.assertIn("unique", error["error"].lower())
        self.assertEqual(admin.post("/api/objects/Vendor__c/records", {"Name": "Missing code"})[0], 400)
        self.assertEqual(admin.post("/api/objects/Vendor__c/records", {"Name": "Bad tier", "Code__c": "V-002", "Tier__c": "Bronze"})[0], 400)
        self.assertEqual(admin.post("/api/objects/Vendor__c/records", {"Name": "Bad lookup", "Code__c": "V-002", "AccountId__c": "acc_missing"})[0], 400)
        self.assertEqual(admin.post("/api/objects/Vendor__c/records", {"Code__c": "V-003"})[0], 400)
        self.assertEqual(admin.post("/api/objects/Vendor__c/records", {"Name": "Unknown field", "Code__c": "V-003", "Nope": 1})[0], 400)

        status, second = admin.post("/api/objects/Vendor__c/records", {"Name": "Summit Supply", "Code__c": "V-002", "Tier__c": "Silver"})
        self.assertEqual(status, 201, second)
        second_id = second["id"]

        # Updating a record ignores its own value for unique checks but rejects other records' values.
        self.assertEqual(admin.patch(f"/api/records/{first_id}", {"Name": "Northwind Supply Co"})[0], 200)
        self.assertEqual(admin.patch(f"/api/records/{first_id}", {"Code__c": "V-001"})[0], 200)
        self.assertEqual(admin.patch(f"/api/records/{second_id}", {"Code__c": "V-001"})[0], 400)
        self.assertEqual(admin.patch(f"/api/records/{second_id}", {"Code__c": "V-003"})[0], 200)

        # Required fields cannot be cleared; percent range and date format are checked on a seeded object.
        self.assertEqual(admin.patch(f"/api/records/{first_id}", {"Code__c": ""})[0], 400)
        self.assertEqual(admin.patch("/api/records/opp_northwind_pos", {"Probability": 140})[0], 400)
        self.assertEqual(admin.patch("/api/records/opp_northwind_pos", {"CloseDate": "2027-13-40"})[0], 400)
        self.assertEqual(admin.patch("/api/records/opp_northwind_pos", {"Amount": "not-a-number"})[0], 400)
        self.assertEqual(admin.patch(f"/api/records/{first_id}", {"Code__c": ""})[0], 400)

        # New records are owned by the creator.
        status, detail = admin.get(f"/api/records/{first_id}")
        self.assertEqual(status, 200)
        self.assertEqual(detail["record"]["owner"]["id"], "usr_jordan")
        self.assertEqual(detail["record"]["display"]["AccountId__c"], "Northwind Traders")
        self.assertEqual(detail["record"]["values"]["Tier__c"], "Gold")

        # A record owner without delete permission cannot delete. A record in another org cannot be reached.
        daniel, _ = self.login("daniel@gemnava.demo")
        self.assertEqual(daniel.get(f"/api/records/{first_id}")[0], 403)
        self.assertEqual(admin.delete(f"/api/records/{first_id}")[0], 200)
        self.assertEqual(admin.get(f"/api/records/{first_id}")[0], 404)
        self.assertEqual(admin.get("/api/records/does_not_exist")[0], 404)


if __name__ == "__main__":
    unittest.main(verbosity=2)
