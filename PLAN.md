# Gemnava CRM — Build Plan

> **Status (2026-12-23):** Phases 1–6 are implemented on the repository's verified stack (Python standard library + SQLite) with the deviations and gaps listed in [BASELINE.md](BASELINE.md). The stack differs from the Next.js/TypeScript/PostgreSQL/Prisma/Better Auth target in the supplied prompt; no PostgreSQL persistence is claimed. Operations, rollback, backups, handoff, and the permission matrix are in [docs/OPERATIONS.md](docs/OPERATIONS.md). The sections below retain the original plan context.

Gemnava CRM is a Salesforce-style CRM for sales and service. The goal is a metadata-driven platform: objects, fields, users, and access rules are data in the database, not hard-coded screens. This plan separates the working starter in this repository from the work needed for a production service.

The starter in this repository is **Phase 1**. It is a runnable reference implementation of the core ideas: standard objects, custom objects, custom fields, a user model, profiles, permission sets, field-level security, record ownership, org-wide defaults, role hierarchy, and manual sharing.

---

## 1. Salesforce concepts mapped to Gemnava

| Concept | Salesforce | Gemnava starter | Later phase |
| --- | --- | --- | --- |
| Tenant | Org | One seeded org: Gemnava Inc. (`org_id` is on users, roles, objects) | Full multi-tenant isolation and sign-up |
| Object | Standard / custom object | `objects` table. Standard: Account, Contact, Opportunity, Case. Custom: Project__c. | More standard objects, record types |
| Field | Standard / custom field | `fields` table. Types: text, textarea, email, phone, URL, number, currency, percent, date, checkbox, picklist, lookup. Custom names end with `__c`. | Formulas, roll-ups, rich text, files |
| Record | Row with owner | `records` table with a JSON `data` payload and an `owner_id` | JSONB indexes / read models at scale |
| User | User | `users` table with one role and one profile | SSO, invitations, password reset, MFA |
| Role | Role hierarchy | `roles` table with `parent_id` (CEO → VP → rep / agent) | Forecasting, territories, more hierarchy controls |
| Profile | Profile | One per user. Holds base object and field permissions. | Permission set groups, delegated admin |
| Permission set | Permission set | Extra object and field grants assigned to a user, combined with the profile | Permission set licenses, muting |
| Object permissions | CRUD + View All / Modify All | Create, Read, Edit, Delete, View All, Modify All per profile or permission set | More record-level and system permissions |
| Field-level security | Field permissions | Read and Edit per field per profile or permission set | Dynamic forms, field history |
| Record access | Org-wide default + owner + sharing + hierarchy | `owd` per object: private, read, edit. Manual shares (`read` / `edit`). Hierarchy access. | Sharing rules, teams, Territories, guest access |
| Setup | Setup / Object Manager | Setup pages for Object Manager, Users, and Security & Permissions | Full Setup search, schema deployment, audit setup |

---

## 2. Reference architecture

### Starter (this repository)

```
Browser (single-page app, no build step)
        │  JSON over HTTP, HttpOnly session cookie
        ▼
Python HTTP server (server.py, standard library)
        │
        ▼
API layer (crm/api.py) ──► Metadata + validation (crm/metadata.py)
        │                         │
        │                         ▼
        │                 Security engine (crm/security.py)
        │                         │
        ▼                         ▼
SQLite (crm/database.py): objects, fields, records (JSON), permissions, shares
```

Why this shape:
- The security engine is one module. Every read, write, share, list, and UI action goes through it.
- Objects and fields are rows in tables. The UI renders screens from metadata.
- Record data is JSON so custom fields do not need a table change. This is easy to start with, but it limits large-scale search and reporting. Phase 2 moves to PostgreSQL and adds indexes or read models.

### Production target

```
Browser / mobile / partner apps
        │  HTTPS, OIDC / OAuth 2.0, rate limits, CSRF protection
        ▼
API gateway ──► Application services (metadata, records, access, automation, search)
        │
        ├──► PostgreSQL (org-scoped tables, JSONB records, row-level security)
        ├──► Redis (sessions, cache, rate limits, queues)
        ├──► Search index (records and knowledge articles)
        ├──► Object storage (files, attachments, exports)
        └──► Worker queue (automation, email, imports, webhooks)
```

Keep the first production version a modular monolith. Add separate services only when a measured limit requires it.

---

## 3. Access rules in the starter

These rules are implemented and tested. Read them together with the "Simplifications" section.

1. **System Administrator bypass.** A user with the `System Administrator` profile can read, create, edit, and delete every object and field. The profile is locked in the UI.
2. **Effective object permission.** For every other user, the engine combines (OR) the profile grants and all assigned permission-set grants.
3. **Implication rules.** Any of Create, Edit, Delete, View All, or Modify All implies Read. Modify All implies View All.
4. **Field-level security.** A field is readable only if the user has object Read and field Read or field Edit. A field is editable only if the user has object Edit and field Edit. Field Edit implies field Read.
5. **Record read access.** A user can read a record when the user has object Read and at least one of these is true:
   - View All or Modify All on the object
   - the org-wide default is Public Read Only or Public Read/Write
   - the user owns the record
   - a manual share exists for the user
   - the object grants access using hierarchies and the record owner is below the user in the role tree
6. **Record edit access.** A user can edit a record when the user has object Edit and at least one of these is true:
   - Modify All
   - the org-wide default is Public Read/Write
   - the user owns the record
   - the user has a manual share with `edit` access
   - hierarchy applies and the org-wide default is Public Read/Write
7. **Record delete access.** A user can delete a record when the user has object Delete and the same record-level condition for edit holds.
8. **Sharing.** The record owner (with object Edit) or a user with Modify All can add or remove manual shares. Shared users still need object and field permissions. A share cannot help a user who lacks object Read.
9. **New metadata defaults.** A new custom object or custom field is visible to System Administrators immediately. Other profiles and permission sets start with no access. An administrator grants access in Security & Permissions.

### Simplifications in the starter

These are intentional. Do not assume full Salesforce parity.

- One organization per database. Tenant isolation is not enforced across organizations yet.
- Record JSON is stored in one table. Search and list filtering run in Python.
- Hierarchy access on a private object is read-only. On Public Read/Write it also grants edit and delete.
- Manual `edit` shares can delete when the object Delete right is present.
- No sharing rules based on criteria, public groups, queues, teams, or territories.
- No validation rules, formulas, record types, page layouts, or automation.
- Login uses local passwords. No SSO, MFA, password reset, or CSRF token.
- No audit trail, field history, recycle bin, or restore.
- `PUT` on object permissions replaces the full grant set for that profile or permission set. Send all objects every time. `PUT` on field permissions updates only the fields in the request.
- The API is not compatible with the Salesforce REST API.

Treat these limits as Phase 2–3 work, not hidden behavior.

---

## 4. Phased plan of action

Time boxes below assume a small team (about 5–8 people). Adjust them after Phase 0.

| Phase | Focus | Time box | Exit criteria |
| --- | --- | --- | --- |
| 0 | Scope, data dictionary, decisions | 1 week | Signed-off MVP scope and permission model |
| 1 | Foundation starter (this repo) | 2–3 weeks | Standard + custom objects, security engine, demo UI, tests pass |
| 2 | Production hardening | 3–4 weeks | PostgreSQL, multi-tenant isolation, SSO, audit, deployment pipeline |
| 3 | Metadata and automation | 4–6 weeks | Validation rules, formulas, record types, layouts, flows |
| 4 | Sales Cloud features | 6–8 weeks | Leads, campaigns, products, quotes, forecasting, reports |
| 5 | Service Cloud features | 6–8 weeks | Queues, SLAs, entitlements, knowledge, email-to-case, portal |
| 6 | Platform and integrations | 6–8 weeks | REST/Bulk/GraphQL APIs, webhooks, imports, OAuth apps |
| 7 | Launch and operations | 3–4 weeks, then ongoing | Migration, UAT, training, monitoring, support, compliance |

### Roles for the first release

- 1 product owner who owns scope and acceptance.
- 1 technical lead or architect who owns the metadata model and security review.
- 2 backend engineers.
- 1–2 frontend engineers.
- 1 QA engineer who writes permission decision tests and regression tests.
- Part-time designer and DevOps/SRE support.
- Security and compliance review before any external customer data.

### Phase 0 — Scope and decisions (week 1)

Decisions to lock before more code:
1. Which standard objects are in release 1? Start with Account, Contact, Lead, Opportunity, Case, User, and maybe Product.
2. Who are the first user types (admin, sales rep, sales manager, service agent, service lead, read-only)?
3. What is the record visibility default for each object: private, public read, or public edit?
4. Which sales and service workflows must work end to end for the pilot?
5. Hosting region, data retention, audit needs, and identity provider.
6. Which Salesforce habits do you keep, and which do you reject? Do not copy features your users do not need.

Deliverables: one-page scope, object and field dictionary, role and permission matrix, list of out-of-scope items, and a pilot success metric.

### Phase 1 — Foundation starter (delivered here)

Included in this repository:
- Metadata tables and UI for objects and fields.
- Standard objects: Account, Contact, Opportunity, Case.
- Custom object: Project__c, plus custom picklist field Tier__c on Account.
- Role tree, profiles, permission sets, and users.
- Object permissions and field-level security editor.
- Record access through owner, org-wide default, hierarchy, and manual shares.
- Record create, read, update, delete, plus lists, search, and lookup validation.
- A polished demo UI with mobile navigation.
- Eight end-to-end API tests for security, metadata, validation, and users.

Immediate next tasks after Phase 1:
1. Run the starter and walk through the demo users.
2. Confirm that the access rules in section 3 match your product rules.
3. Add missing field types and lead conversion only after the rules are agreed.
4. Choose the production database and identity provider.

### Phase 2 — Production hardening (3–4 weeks)

Workstreams:
- **Database.** Move to PostgreSQL. Keep `org_id` on every tenant table. Add indexes for ownership and JSONB fields. Add row-level security as a second line of defense. Add migrations.
- **Identity.** Replace local passwords with OIDC or SAML single sign-on. Add email invitations, password reset, MFA support, and session revocation. Use secure, HttpOnly cookies or short-lived bearer tokens.
- **Tenant isolation.** Add organization sign-up and switching, enforce org scope in every query, and write cross-tenant access tests.
- **Audit.** Append-only audit log for login, setup changes, permission changes, shares, record changes, and exports. Record who changed what and when.
- **Reliability.** Database backups with restore tests, request IDs, structured logs, metrics, error tracking, and health checks.
- **Security.** CSRF protection, rate limits, input size limits, dependency scans, secret management, and a third-party penetration test before customer data.
- **Delivery.** CI pipeline with lint, tests, migration check, and staging deploy. Infrastructure as code. Rollback plan.

Exit criteria: no cross-tenant leaks in tests or review, SSO login works, audit covers all sensitive actions, restore drill passes, staging matches production, and pen-test blockers are closed.

### Phase 3 — Metadata and automation (4–6 weeks)

- Validation rules: formula condition plus error message, per object, evaluated on create and edit.
- Formula fields: number, text, date, and percent formulas with a safe expression parser. Never `eval`.
- Record types and page layouts: choose different fields and picklists per user or process.
- Automation: flows or triggers with conditions, field updates, tasks, and outbound messages. Start with a small, testable set.
- Approval processes or a lightweight approval feature for quotes and discounts.
- Metadata deployment: export and import object definitions between sandboxes and production. Add a schema version.
- Permission set groups if role combinations become hard to manage.

Exit criteria: a business admin can add a validation rule or field without a code release, and automated tests cover rule order and permission checks.

### Phase 4 — Sales Cloud features (6–8 weeks)

- Leads: capture, assignment, qualification, conversion to Account, Contact, and Opportunity.
- Campaigns and campaign members with attribution.
- Products, price books, quotes, and quote line items.
- Forecasting by role hierarchy and forecast category.
- Pipeline views, activity timeline, tasks, events, and email logging.
- Reports and dashboards on top of a reporting read model.
- Duplicate rules and merge for Accounts and Contacts.
- Document generation for quotes and proposals in a later step.

Exit criteria: a rep can work a lead from capture to a closed-won deal and a manager can forecast the quarter.

### Phase 5 — Service Cloud features (6–8 weeks)

- Case assignment: queues, round-robin or load-balanced assignment, and escalation rules.
- Entitlements, service contracts, milestones, and SLA timers on a worker queue.
- Knowledge base articles and article linking to cases.
- Email-to-case, web-to-case, and a customer portal or self-service site.
- Agent workspace: case feed, related records, quick actions, macros.
- CSAT surveys and service reports.

Exit criteria: a case from email or web reaches the right queue, meets its SLA, and can be resolved with a linked article.

### Phase 6 — Platform and integrations (6–8 weeks, then continuous)

- Public REST API with OAuth 2.0 apps, scopes, rate limits, and versioning.
- Bulk import and export with background jobs and clear error files.
- Webhooks and an outbound event log with retries.
- GraphQL or a second API only if a real consumer needs it.
- Connectors: email, calendar, telephony, invoicing, ERP, data warehouse.
- A package model for installing objects, fields, and flows into another org.
- Localization: translated labels, currencies, time zones, and locale formats.

Exit criteria: external systems can read and write records safely without direct database access, and imports are repeatable and observable.

### Phase 7 — Launch and operations (3–4 weeks)

- Data migration with a dry run, reconciliation counts, and a rollback plan.
- UAT scripts per role, plus permission tests with real users.
- Admin and end-user training, in-app help, and a known-limits page.
- Pilot with one team, then phased rollout.
- Service levels, on-call, incident process, status page, and cost monitoring.
- Compliance work as needed: SOC 2 controls, GDPR data subject requests, retention and deletion.

---

## 5. Data model for production

Keep two layers apart:

1. **Metadata layer:** org, user, role, profile, permission_set, object, field, layout, validation_rule, automation.
2. **Data layer:** records, field values or JSONB, shares, audit events, files, activities.

Recommended tables for the next version:
- `orgs`, `users`, `roles`, `profiles`, `permission_sets`, `permission_set_assignments`
- `objects`, `fields`, `validation_rules`, `layouts`
- `object_permissions`, `field_permissions`
- `records (id, org_id, object_id, owner_id, data JSONB, created_at, updated_at, version)`
- `record_shares (record_id, user_id, access, created_by)`
- `sharing_rules` for criteria-based or owner-based sharing (Phase 3+)
- `audit_events (org_id, actor_id, action, entity_type, entity_id, before, after, at)`
- `sessions` or an external session store

For scale:
- Add GIN indexes on JSONB for common fields, or a projection table for hot fields.
- Add a search projection or an external search index for text search.
- Use optimistic locking with a `version` column so two edits cannot silently overwrite each other.
- Keep audit writes in the same transaction as the change.

---

## 6. API and scripts delivered

Entry point: `python3 server.py` (or `python3 server.py --port 3000 --db data/gemnava.db`). Python 3.9+ is required. No third-party packages are needed.

Key files:
- `server.py` — HTTP server, static files, JSON API dispatch.
- `crm/database.py` — SQLite schema.
- `crm/seed.py` — demo roles, profiles, permission sets, objects, fields, records, and one share.
- `crm/security.py` — effective permissions and record access.
- `crm/metadata.py` — object serialization, validation, lookups, unique checks.
- `crm/api.py` — JSON API handlers.
- `web/js/*.js` — single-page interface.
- `tests/test_crm.py` — end-to-end API tests.

API surface:

| Area | Endpoints |
| --- | --- |
| Auth | `POST /api/login`, `POST /api/logout`, `GET /api/me` |
| Workspace | `GET /api/home`, `GET /api/objects` |
| Records | `GET /api/objects/{api}`, `POST /api/objects/{api}/records`, `GET/PATCH/DELETE /api/records/{id}` |
| Sharing | `POST /api/records/{id}/share`, `DELETE /api/records/{id}/share/{user_id}` |
| Setup | `GET /api/setup/overview`, `GET/POST /api/setup/objects`, `POST /api/setup/objects/{api}/fields`, `GET/POST /api/setup/users`, `PUT /api/setup/users/{id}/permission-sets`, `GET /api/setup/meta` |
| Security setup | `GET /api/setup/security`, `GET /api/setup/security/{profile|permission_set}/{id}`, `PUT .../objects`, `PUT .../fields` |

Run tests:

```bash
python3 -m unittest discover -s tests -v
```

---

## 7. Testing strategy

- **Permission decision tables.** For each combination of profile, permission set, ownership, org-wide default, hierarchy, and share, assert read, edit, delete, and share results. The starter tests cover the main paths. Expand these before Phase 2.
- **API contract tests.** Validate status codes, validation messages, and response shapes.
- **Cross-tenant tests.** Add these with multi-tenancy in Phase 2.
- **UI smoke tests.** Login, list, detail, create, edit, share, setup, and permission save. Use Playwright or Cypress in CI.
- **Migration tests.** Apply migrations to a copy of production-like data before every release.
- **Load tests.** Measure list views, record writes, and sharing checks at target scale before promising service levels.

---

## 8. Main risks and mitigations

| Risk | Mitigation |
| --- | --- |
| Scope grows toward full Salesforce parity | Lock the pilot scope in Phase 0. Ship one workflow per role. Reject features without a named user. |
| Permission bugs leak records | Keep one security engine. Test every rule. Log permission changes. Pen-test before launch. |
| Multi-tenant data leak | Enforce `org_id` in code and database. Add cross-tenant tests in CI. |
| JSON records get slow | Measure early. Add indexes, projections, or object-specific tables where needed. Keep metadata stable. |
| Schema changes break customers | Version metadata and the API. Use expand-and-contract migrations. |
| Automation causes loops | Limits, depth guards, dry-run mode, and per-org usage quotas. |
| Demo security is mistaken for production | Keep the "Simplifications" list visible. Replace local auth and SQLite before real customer data. |

---

## 9. First 10 working days

1. Run the starter and test each demo user.
2. Write down the access matrix for Gemnava's real roles.
3. Pick the first pilot team and two end-to-end workflows.
4. Move the schema to PostgreSQL and add org-scoped queries and tests.
5. Replace the demo login with your identity provider.
6. Add the audit table and log permission and share changes.
7. Turn the starter tests into CI and add UI smoke tests.
8. Schedule the Phase 0 scope review.
