# Gemnava CRM

A runnable starter for a Salesforce-style CRM for sales and service. Gemnava is metadata-driven: objects, fields, users, and access rules are stored as data. The UI renders itself from that metadata.

The project uses only the Python standard library. There is no build step and no package install.

For the full roadmap, architecture, and phased plan, read [PLAN.md](PLAN.md).

## Run it

```bash
python3 server.py
```

Open <http://localhost:3000>.

Optional flags: `--port 3000 --host 0.0.0.0 --db data/gemnava.db`. The database is created and seeded on first start.

## Demo users

Every demo user has the password `gemnava`.

| User | Role | Profile | Permission set | Try this |
| --- | --- | --- | --- | --- |
| Jordan Lee | CEO | System Administrator | — | Full setup: Object Manager, Users, Security & Permissions |
| Alex Morgan | VP of Sales | Sales User | Sales Operations | Sees team records read-only through hierarchy; owns Lakeside Health and can edit it |
| Maya Chen | Sales Representative | Sales User | Sales Operations | Owns Northwind and Summit; can open the Project custom object through her permission set |
| Daniel Ortiz | Sales Representative | Sales User | — | Sees Northwind Traders through a manual share; cannot open Projects |
| Priya Nair | Service Agent | Service Agent | Service Team Lead | Sees all cases through View All; Annual Revenue is hidden by field-level security |

## What works

- **Objects and fields.** Standard objects Account, Contact, Opportunity, and Case. A custom object Project__c and a custom field Tier__c on Account. Create new custom objects and add custom fields (including picklist and lookup fields) in Setup → Object Manager.
- **Users.** Create users, assign one role, one profile, and any number of permission sets. Edit permission set assignments later.
- **Profiles and permission sets.** Edit object permissions (Read, Create, Edit, Delete, View All, Modify All) and field-level security (Read, Edit) for every profile and permission set. System Administrator is full access and locked.
- **Record access.** Org-wide defaults per object, ownership, role hierarchy, and manual shares with `read` or `edit` access. Owners and administrators can share a record from its detail page.
- **Records.** List views with search, detail pages, create, edit, and delete. Forms and badges follow field metadata. Lookup fields list only records the user can open. Required, type, picklist, lookup, percent range, date format, and uniqueness checks run on the server.
- **Interface.** Responsive single-page app with mobile navigation, role-aware navigation, and clear read-only states.

## Access rules in one minute

1. A user's effective rights are the union of their profile and all assigned permission sets.
2. Any other object right implies Read. Modify All implies View All.
3. Field Edit implies field Read. Both still require the matching object right.
4. Records are visible through View All / Modify All, a public org-wide default, ownership, a manual share, or the role hierarchy when enabled.
5. On a private object, a manager gets read-only access to records owned by roles below them. Editing team records requires a public read/write default, a share, or Modify All.
6. New custom objects and custom fields are visible to System Administrators immediately. Grant other profiles or permission sets access in Security & Permissions.

`PLAN.md` lists the intentional simplifications, including single-org scope, simplified sharing rules, and demo-only local login.

## Quick walkthrough

1. Sign in as **Jordan Lee** (`admin@gemnava.demo`).
2. Open **Setup → Object Manager** to inspect fields, add a field to Project, or create a new object.
3. Open **Setup → Security & Permissions**, choose **Service Agent**, and look at **Field-level security → Account**. Annual Revenue is off. Turn it on, save, then sign in as Priya to see the field.
4. Sign in as **Daniel Ortiz**. Accounts shows only his own records plus Northwind Traders, which Maya shared with him. Projects does not appear.
5. Sign in as **Priya Nair**. Open Accounts: Annual Revenue is absent. Open Cases: she can view all five cases and create new ones.
6. Sign in as **Jordan Lee** and open **Northwind Traders**. Under **Shared with**, add or remove a share.

To reset the demo, stop the server, delete `data/gemnava.db`, and start it again.

## Project layout

```
.
├── server.py                  HTTP server and static file handler
├── PLAN.md                    Phased build plan and production notes
├── README.md                  This file
├── crm/
│   ├── api.py                 JSON API handlers
│   ├── auth.py                Password hashing
│   ├── database.py            SQLite schema and connection helpers
│   ├── errors.py              API error type
│   ├── metadata.py            Objects, fields, validation, serialization
│   ├── security.py            Object, field, and record access engine
│   └── seed.py                Demo organization and sample data
├── web/
│   ├── index.html
│   ├── styles.css
│   └── js/                    Core, auth, shell, records, setup, modals, main
└── tests/
    └── test_crm.py            End-to-end API tests
```

## API overview

All routes except login and logout need the session cookie set by `POST /api/login`.

| Area | Routes |
| --- | --- |
| Auth | `POST /api/login`, `POST /api/logout`, `GET /api/me` |
| Workspace | `GET /api/home`, `GET /api/objects` |
| Records | `GET /api/objects/{api_name}`, `POST /api/objects/{api_name}/records`, `GET /api/records/{id}`, `PATCH /api/records/{id}`, `DELETE /api/records/{id}` |
| Sharing | `POST /api/records/{id}/share`, `DELETE /api/records/{id}/share/{user_id}` |
| Setup — objects | `GET/POST /api/setup/objects`, `POST /api/setup/objects/{api_name}/fields` |
| Setup — users | `GET/POST /api/setup/users`, `PUT /api/setup/users/{id}/permission-sets`, `GET /api/setup/meta` |
| Setup — security | `GET /api/setup/security`, `GET /api/setup/security/{profile|permission_set}/{id}`, `PUT /api/setup/security/{type}/{id}/objects`, `PUT /api/setup/security/{type}/{id}/fields` |
| Setup — overview | `GET /api/setup/overview` |

Notes for API callers:
- `PUT .../objects` replaces the complete object-permission set for that profile or permission set. Fetch the current detail first, change the grants you need, and send the full list back.
- `PUT .../fields` updates only the fields included in `grants`.
- Request and response bodies are JSON. Errors look like `{"error": "..."}` and may include a `fields` map.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

The suite starts a real server against a temporary database for each test. It covers login and auth guards, manual sharing, role hierarchy, field-level security, permission sets, custom objects and fields, validation and uniqueness, user management, and setup guards.

## Before real customer data

This is a starter, not a production service. Before using real data:
- Move from SQLite to PostgreSQL with organization-scoped tables and row-level security.
- Replace local passwords with SSO (OIDC or SAML), invitations, password reset, and MFA.
- Add an audit log, field history, backups with restore tests, rate limits, and monitoring.
- Add multi-tenant tests, a CSRF strategy, and a security review.
- Add the validation rules, formulas, reports, automation, and service features your users need.

Use [PLAN.md](PLAN.md) to sequence that work.
