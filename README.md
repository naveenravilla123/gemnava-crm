# Gemnava CRM

A self-hostable, multi-tenant, metadata-driven CRM. One installation supports several client businesses. Each business configures its own branding, users, profiles, permission sets, objects, fields, layouts, rules, apps, and data. Sales, Service, Marketing, and custom apps share one platform.

The project uses only the Python standard library and SQLite. There is no build step and no package install. The supplied prompt asked for Next.js, TypeScript, PostgreSQL, Prisma, and Better Auth. This environment has no PostgreSQL service and the repository has no Node app, so the delivered store is SQLite. Do not claim PostgreSQL persistence.

Read [BASELINE.md](BASELINE.md) for the verified starting point and gaps, [docs/OPERATIONS.md](docs/OPERATIONS.md) for architecture, deployment, rollback, backups, handoff, and the permission matrix, and [PLAN.md](PLAN.md) for the roadmap.

## Run it

```bash
python3 server.py
```

Open <http://localhost:3000>.

Optional flags: `--port 3000 --host 0.0.0.0 --db data/gemnava.db`. The database is created, migrated, and seeded on first start. `GEMNAVA_SEED_DEMO=0` skips the Harbor demo business. Run the worker with `python3 worker.py --once`, or set `GEMNAVA_WORKER=1` to start an in-process worker thread.

Tests: `python3 -m unittest discover -s tests -v`.

## Two demo businesses

| Business | Slug | Apps | Users |
| --- | --- | --- | --- |
| Gemnava Inc. | `gemnava-inc` | Sales, Service | Jordan (admin), Alex, Maya, Daniel, Priya |
| Harbor Facilities Co. | `harbor-facilities` | Marketing, Facilities Operations | Jordan (admin in both businesses), Noah (`noah@harbor.demo`) |

Jordan can switch businesses with the **Business** selector in the sidebar. Business switching is separate from **App** switching and from the app launcher on Home.

## Demo users

Every demo user has the password `gemnava`.

| User | Role | Profile | Permission set | Try this |
| --- | --- | --- | --- | --- |
| Jordan Lee | CEO | System Administrator | — | Full setup: Object Manager, Users, Security & Permissions |
| Alex Morgan | VP of Sales | Sales User | Sales Operations | Sees team records read-only through hierarchy; owns Lakeside Health and can edit it |
| Maya Chen | Sales Representative | Sales User | Sales Operations | Owns Northwind and Summit; can open the Project custom object through her permission set |
| Daniel Ortiz | Sales Representative | Sales User | — | Sees Northwind Traders through a manual share; cannot open Projects |
| Priya Nair | Service Agent | Service Agent | Service Team Lead | Sees all cases through View All; Annual Revenue is hidden by field-level security |
| Noah Williams | Marketing Manager | Marketing User (Harbor) | Marketing Manager | Owns Harbor marketing records and the Facilities Operations work orders |

## What works

- **Tenants.** Provision a business with name, slug, branding, timezone, locale, currency, installed apps, and first admin. Provisioning is transactional, resumable with an idempotency key, and audited. Users can belong to several businesses. Business data, users, jobs, imports, exports, packages, and audit logs are scoped by business. Platform admin is separate from tenant admin.
- **Apps.** Create, edit, clone, publish, and archive apps with tabs, landing page, icon, color, and visibility grants. A permission-aware app launcher and sidebar show tabs that are open to the user.
- **Objects and fields.** Standard objects for Sales, Service, Marketing, and custom objects (for example `Project__c` and Harbor `Work_Order__c`). Field types: text, long text, email, phone, URL, integer, decimal, currency, percent, date, datetime, checkbox, picklist, multi-select picklist, lookup, master-detail, one-to-one, formula, auto-number. System fields: Id, CreatedDate, CreatedById, LastModifiedDate, LastModifiedById, OwnerId, SystemModstamp, Version. Auto-number names and server-side formulas are read-only.
- **Object Manager.** Details, fields, record types, page layouts and assignments, validation rules, automations, sharing rules, field history, archive, restore, and permanent delete for custom objects. Edit custom fields, filter the field list, delete non-system fields, and remove fields from layouts. A default layout is created with each object; a new field is added once to the default layout in the same transaction.
- **Relationships.** List every lookup, master-detail, and one-to-one field. Add lookup, master-detail, one-to-one, or many-to-many relationships. Many-to-many creates two master-detail fields on a junction object.
- **Page Layouts.** Pick an object, create or edit layouts, add and remove sections, choose columns and fields, delete non-last layouts, and assign layouts to profiles or record types.
- **Roles and sharing.** Create, rename, re-parent, and delete roles with cycle and delete guards. Build owner-based or criteria-based sharing rules, choose a role or user target, set read or edit access, and choose whether descendants get the share. Org-wide defaults and hierarchy access are editable on the same page.
- **Record pages.** Layout-driven detail and entry forms, related lists, field history, resolved system-field names, manual shares, owner transfer, saved personal/shared list views, search, and business actions (Convert lead, quote actions, ship quantity, case actions, segment preview, send now, campaign report, Customer 360).
- **Customer 360.** Tabbed account page with Overview, Contacts, Sales, Service, and Marketing tabs, filtered by installed apps and record access.
- **Data.** CSV/JSON import with mapped headers, typed validation, dry run, row-level results, and upsert by unique external key. Filtered CSV/JSON export with spreadsheet-safe cells. Per-object capabilities. Protected fields are skipped on import and forbidden on export.
- **Templates.** Versioned metadata packages for apps, objects, fields, layouts, record types, list views, rules, and grants. Dry run, dependency and conflict report, ordered apply, and history. Records, users, and secrets are excluded.
- **Business flows.** Lead conversion, quote approval and acceptance, one-time accepted-quote-to-order conversion with net pricing, partial shipments with serial assets and calendar warranty dates, case SLA using business hours, case comments/assignment/resolve/reopen, campaign membership, segment preview, consent and suppression, send jobs, signed webhook with replay protection, delivery events, campaign report, and a durable jobs worker. Local sends use a fake provider.
- **Users.** Create users, assign one role, one profile, and any number of permission sets. Edit name, title, role, profile, active status, and permission sets. Reset a password with a generated or supplied temporary password; reset revokes active sessions. User rows show last login and profile sign-in status.
- **Profiles and permission sets.** Edit object permissions (Read, Create, Edit, Delete, View All, Modify All) and field-level security (Read, Edit) for every profile and permission set. System Administrator is full access and locked. Manage profile login policy, app access, tab visibility (default on, default off, hidden), clone, delete, and user assignments. Permission sets add app and tab grants and assign users directly.
- **Security insights.** Login History records successful and failed sign-in attempts with reason, IP address, and user agent. Effective Permissions shows one user's profile, role, permission sets, sign-in status, apps, tabs, objects, and fields. Security Settings shows SMTP status without credentials and sends a test email using server environment variables.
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

Email test delivery needs `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM`, and optional `SMTP_SECURE` server environment variables. Without them, Security Settings reports SMTP as not configured.

`BASELINE.md` and `docs/OPERATIONS.md` list the remaining gaps, including SQLite instead of PostgreSQL, no bundled SMS/WhatsApp provider, no SSO or self-service password reset, and no file store.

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
