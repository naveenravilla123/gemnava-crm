# GemNava CRM Baseline and Gap Record

Date: 2026-12-23. This file records what the repository held before the platform work, what was added, and what remains absent. It uses paths as evidence.

## Starting point (verified before changes)

| Area | State | Evidence |
| --- | --- | --- |
| Runtime | Python 3 standard library HTTP server, SQLite file at `data/gemnava.db`. No Node app, no `package.json`, no Next.js, no Prisma, no PostgreSQL. | `server.py`, `crm/database.py`, `.gitignore` |
| UI | One-page vanilla JS app in `web/` with sign-in, home, object list, record detail, Object Manager, Users, Security. | `web/index.html`, `web/js/*.js` |
| Persistence | One seeded org (`org_gemnava`) in `orgs`; users carried `org_id`, `profile_id`, `role_id`. Records in `records` with JSON `data`. | `crm/seed.py`, `crm/database.py` |
| Metadata | Objects, fields, profiles, permission sets, roles, object/field permissions, manual shares. | `crm/metadata.py`, `crm/security.py` |
| Tests | 8 tests in `tests/test_crm.py` for starter behavior. They passed. | `python3 -m unittest discover -s tests` |
| Not present | Tenants and membership switching, invitations, app builder, record types, layouts, validation rules, automations, list views, sharing rules, audit log, field history, CSV/JSON import-export, metadata packages, sales quotes/orders/shipping, service SLA/knowledge, marketing campaigns/segments/consent/send jobs/webhooks, background worker, Customer 360. | Repository tree |

## Documented deviations from the supplied prompt

1. **Stack.** The prompt asks for Next.js, TypeScript, PostgreSQL, Prisma, Better Auth and npm. The repository is Python stdlib plus SQLite. The environment has no PostgreSQL server and the repository has no Node build. Work continued on the verified stack and is documented here. There is no PostgreSQL persistence claim.
2. **Demo data.** The demo password `gemnava` and demo seed data remain for local use. `GEMNAVA_SEED_DEMO=0` keeps the starter business only. This is a local demo, not a production rollout.

## Delivered after this baseline

| Phase | Delivered | Main paths |
| --- | --- | --- |
| 1. Baseline | This record. Two seeded tenants: Gemnava Inc. (Sales + Service) and Harbor Facilities Co. (Marketing + Facilities Operations) with `Work_Order__c`. Role and profile fixtures for both. | `BASELINE.md`, `crm/seed.py`, `crm/catalog.py` |
| 2. Tenant platform | `tenant_memberships`, per-membership permission sets, session tenant switch, tenant provisioning with idempotency key, platform admin flag, last-admin guard, tenant-scoped queries, audit events, additive migrations with backfill. | `crm/migrations.py`, `crm/tenants.py`, `crm/audit.py`, `crm/security.py` |
| 3. Metadata and apps | New field types (integer, decimal, datetime, multipicklist, master-detail, one-to-one, formula, auto-number), system fields, default layout auto-create and field add-on-create, record types, layout assignments with precedence, validation rules, automations, sharing rules, list views, app CRUD/publish/archive/clone, app grants, CSV/JSON import with dry run and upsert, safe CSV export, metadata package export/apply with conflict and dependency report. | `crm/metadata.py`, `crm/formulas.py`, `crm/platform.py`, `crm/records.py`, `crm/exchange.py` |
| 4. Sales and Service | Lead conversion (atomic, repeat-safe), quote submit/approve/accept and single order conversion, order totals from accepted quote, partial shipments with serial assets and calendar warranty, case intake/comment/assign/resolve/reopen with SLA using tenant business hours, Customer 360 tabs by installed app, dashboards. | `crm/business.py`, `crm/api.py` |
| 5. Marketing and workflows | Campaign membership, segment preview, consent and suppression, send jobs with dedupe and idempotency, fake email provider, signed webhook with replay protection, delivery events, campaign report, durable `jobs` table, worker process, opt-in worker thread, SMS/WhatsApp adapter stubs. | `crm/business.py`, `worker.py`, `server.py` |
| 6. Client delivery | UI for tenant switcher, app launcher, setup pages for Apps, Data, Templates, Audit, Jobs, layout-driven detail, related lists, field history, record actions, Customer 360, import/export, package tools. Operations guide with rollout, backup, rollback, permissions matrix, and handoff lists. | `web/js/platform.js`, `web/js/shell.js`, `web/js/records.js`, `web/js/setup.js`, `docs/OPERATIONS.md` |

## Remaining gaps and external checks

- **PostgreSQL path:** not implemented. SQLite is the only store. A PostgreSQL/Prisma/Next.js port remains open.
- **Real email, SMS, and WhatsApp providers:** only the fake provider and adapter stubs exist. A real provider needs credentials, a provider adapter, and an end-to-end delivery check in staging. Webhook signing is implemented and tested with the shared tenant secret.
- **SSO, MFA, password reset, email invitations:** absent. Invitations create the membership and return a temporary password in the API response.
- **Field-level security on shared records and dashboard counters:** enforced in APIs and UI via shared services; no independent security review was done.
- **Scale:** JSON record storage with in-process filtering. No indexed JSON columns, read models, or paginated bulk queues. Import batches are bounded and synchronous.
- **Browser coverage:** browser checks covered login, tenant switch, app view, list, detail, related lists, history, Customer 360, import dialog, and setup pages. Not every form or edge state was clicked through.
