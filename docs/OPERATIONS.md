# GemNava CRM Operations Guide

## 1. Architecture and data ownership

- **Runtime:** Python 3 standard library. `server.py` serves `web/` and JSON at `/api/*`. `worker.py` runs queued jobs.
- **Store:** SQLite at `data/gemnava.db` (override with `--db`). The prompt asked for PostgreSQL. This environment has no PostgreSQL service, so SQLite is the delivered store. Do not describe the data as PostgreSQL.
- **Tenant boundary:** every business is a row in `orgs`. Business rows carry `org_id`: objects, fields, records, profiles, permission sets, roles, apps, layouts, rules, views, jobs, imports, packages, audit events, and memberships. Every service query filters on the active tenant. `security.load_user` resolves the active tenant from the session and verifies an active membership.
- **One active business per request.** Users may belong to several businesses. `tenant_memberships` stores the profile, hierarchy role, active flag, and `membership_permission_sets` for each business. `sessions.active_org_id` holds the active business. Switching is `POST /api/session/tenant`.
- **Identity:** `users` holds global identity and password hash. The starter's legacy `org_id`, `profile_id`, and `role_id` columns stay for compatibility and are backfilled into memberships.
- **Platform administration:** `users.is_platform_admin` is separate from tenant administration. It permits business provisioning. Tenant records still require a membership.
- **Support access:** there is no time-bounded support impersonation flow yet. Support users must be added as members, which is audited.
- **Record store:** `records.data` is JSON. Native validations and business rules run in domain services in `crm/records.py` and `crm/business.py`. `crm/exchange.py` handles data exchange. Metadata packages live in `metadata_packages`. Secrets (`webhook_secret`) live in `orgs.settings` and are excluded from packages and audit summaries.
- **Jobs:** `jobs` is the durable queue. Business actions can enqueue jobs in the same transaction as the record change. `worker.py --once` processes due jobs. Set `GEMNAVA_WORKER=1` to run an in-process worker thread. Local/test uses the fake email provider; sends are recorded as delivery events.

## 2. Local run and checks

```bash
python3 server.py                      # http://localhost:3000, fresh seed if DB is missing
GEMNAVA_SEED_DEMO=0 python3 server.py  # starter business only, no Harbor demo tenant
python3 worker.py --once               # process due jobs once
python3 -m unittest discover -s tests -v
```

There is no npm build. Client syntax check: `for f in web/js/*.js; do node --check "$f"; done`.

Local acceptance test: sign in as `admin@gemnava.demo` / `gemnava`, switch between Gemnava Inc. and Harbor Facilities Co., open Setup pages, and run the tests above. All 16 tests pass on 2026-12-24.

## 3. Environment and configuration

| Setting | Where | Notes |
| --- | --- | --- |
| `GEMNAVA_DB` | Environment | Optional path override for the database. |
| `GEMNAVA_SEED_DEMO` | Environment | `0` skips demo tenants beyond the starter business. |
| `GEMNAVA_WORKER` | Environment | `1` starts the background worker thread in `server.py`. |
| `--host`, `--port`, `--db` | `server.py` flags | Bind to `0.0.0.0` behind a reverse proxy for shared use. |
| Tenant branding, timezone, locale, currency | `orgs` / Setup | Used by UI and business date math. |
| Email provider | `orgs.settings.email_provider` | `fake` in local/test. Real adapters are not wired. |
| SMTP test mail | `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_SECURE` environment variables | Used by Setup → Security Settings → Send test email. The password never leaves the server or appears in API responses. Restart the server after a change. |
| Login history | `login_history` table | Stores successful and failed sign-in attempts with identifier, reason, IP address, and user agent. |
| Profile sign-in | `profiles.allow_login` | Turning sign-in off revokes sessions for that profile and blocks new sign-ins. |
| Webhook secret | `orgs.settings.webhook_secret` | Generated per tenant. Shown only in Setup → Jobs to admins. |
| App/webhook config | Convex/other hosts | Not used. |

Never place provider keys or secrets in metadata packages, exports, logs, or source files.

## 4. Deployment and rollback

1. **Back up** `data/gemnava.db` with SQLite online backup before an upgrade: `sqlite3 data/gemnava.db ".backup 'backup-$(date +%F).db'"` or stop the server and copy the file.
2. Replace application files with the new release. Start `python3 server.py`. `prepare_database` runs additive migrations, seed, and `upgrade_existing_tenants` idempotently.
3. Verify: `curl http://127.0.0.1:3000/api/public/health`; run the test suite on a copy; sign in and check `/api/me` tenants and apps.
4. **Rollback:** stop the server, restore the backup database file, and deploy the previous source release. Migrations are additive, so a previous release can read older columns. Never copy a database between businesses; export a metadata package instead.
5. **Restore check:** restore the backup to a test path, start `server.py --db /tmp/restore-check.db`, and verify login plus a record list before replacing production data.
6. **Production cutover:** set a non-demo database, remove demo tenants (start with `GEMNAVA_SEED_DEMO=0` on a fresh database and provision clients from Setup/tenant API), enable HTTPS at the proxy, and run `worker.py` under a supervisor.

## 5. Client onboarding and handoff

1. As a platform admin, provision each business with the provisioning API: name, slug, branding, timezone, locale, currency, installed apps, and first admin email. The operation uses an `idempotency_key` and is repeat-safe. It returns the tenant, membership, app setup, and invitation details.
2. Configure apps in Setup → Apps. Each app has tabs in order, a landing object, color, icon, and draft/published state. Publishing makes tabs visible without a code deploy.
3. Customize objects in Setup → Objects & Fields and Setup → Relationships. Build Page Layouts with sections, columns, and fields, then assign them to profiles or record types. Add validation rules and automations from the object tools.
4. Configure users: one profile, optional permission sets, and a role. Deactivate users instead of deleting them.
5. Move configuration between businesses or environments with Setup → Templates (metadata packages). Packages exclude records, users, passwords, and secrets. Dry run reports conflicts and missing dependencies. Existing tenant overrides are preserved on apply.
6. Hand the client: business URL, tenant slug, admin account, app list, permission summary, webhook URL and secret (if Marketing), backup location, and the rollback contact.

**Admin handoff checklist:** users active and profiles set; app tabs published and landing page correct; object layouts contain new fields once; validation rules tested; automation runs checked; sharing rules reviewed; import dry run passed and real import checked; package exported and archived; audit log reviewed; worker running.

**Client handoff checklist:** sign-in checked; tenant branding correct; apps visible as agreed; staff can create and edit records; sensitive fields hidden where agreed; exports checked; marketing consent and unsubscribe path demonstrated or marked out of scope.

## 6. Permission and object matrix

| Layer | Where enforced | Notes |
| --- | --- | --- |
| Tenant membership | `security.load_user`, every service query by `user["org_id"]` | Non-members get 403/404; cross-tenant record IDs fail. |
| Object CRUD, View All, Modify All | `security.effective_object_permission` union of profile and permission sets | Admin profile is full and locked. |
| Field read/edit | `security.effective_field_permissions` | Edit implies Read. Formula, auto-number, and protected system fields are read-only. Field history only logs visible fields. |
| Record access | `security.record_access` | Owner, OWD (private/read/edit), manual shares, role hierarchy when enabled, opt-in sharing rules. |
| Controlled by parent | `security` for master-detail children | Child access follows parent when controlled. |
| App visibility | `platform.app_visible_to`, `platform.app_tabs_for_user`, `security.effective_tab_visible` | Profiles can deny an app; permission sets add access. Tab visibility: DEFAULT_ON, DEFAULT_OFF, or HIDDEN. HIDDEN always hides the tab. |
| Import/export | `exchange.object_capabilities`, per-row services | Protected/read-only columns are skipped on import; denied export fields return 403. |
| Files | Not implemented | No file store exists. |
| Search, dashboards, related lists, C360 | shared services filter by object/field/record access | Unreadable rows and fields are omitted. |

| Object area | Standard objects | Custom example |
| --- | --- | --- |
| Sales | Lead, Account, Contact, Opportunity, Product, PricebookEntry, Quote, QuoteLineItem, Order, OrderItem, Asset | `Work_Order__c` in Harbor; `AMC__c` in tests |
| Service | Case, CaseComment, KnowledgeArticle, Asset | Customer Work Orders |
| Marketing | Campaign, CampaignMember, Segment, Consent, MessageTemplate, SendJob, DeliveryEvent | — |
| Platform | App, tabs, layouts, record types, rules, views, jobs, packages | Any `*__c` object created in Setup |

## 7. Backups and data safety

- Back up the SQLite file on a schedule and before every upgrade. Keep backups outside the release directory and restrict access.
- Never include `data/*.db` in git. `.gitignore` excludes database files.
- Do not purge business data. Deactivate users and archive objects instead.
- Imports run in savepoints with a dry-run mode. Failed rows do not change existing records. Auto-number counters and history from dry runs are rolled back.

## 8. Known limits

- SQLite only; no PostgreSQL path, row-level security in the database, or concurrent multi-process write scaling.
- Fake email provider only. Real provider, SMS, and WhatsApp delivery are not verified. The exact external check left is a real provider send, signed webhook delivery, bounce/unsubscribe processing, and a send-job retry in staging.
- No SSO, MFA, password reset, or email delivery of invitations.
- No file store or file permission model.
- No time-bounded support impersonation.
- UI is verified on the main flows in a browser; not every dialog and error state has a browser regression test.
