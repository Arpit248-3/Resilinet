# Security and humanitarian data handling

## Trust boundary

A citizen needs only an active disaster ID and a valid SOS. Never require an account, OTP, phone number or document. Guests cannot browse operational records. An emergency remains eligible for intelligence and review regardless of source or guest status. Rate limits do not change priority, confidence or the original event.

A signed account credential identifies one global user. The backend looks up current active membership and permissions in the selected disaster on each protected operation. Reads use one SQLite snapshot. Privileged writes check authorization under the writer lock and commit their changes and audit entry together. Knowing an identifier, having a role elsewhere, or including a role in the request grants no authority.

| Actor | Permitted operations | Restrictions |
| --- | --- | --- |
| Public | Health, coarse dashboard, SOS intake | No individual status by ID alone |
| Guest with report secret | Same report status and identical replay within 30 days | One disaster and event. No account access |
| Citizen | Submit SOS and see own private status | No other citizen's status or operational records |
| Volunteer | Common account actions, own active or completed assignments, associated route metadata and own related delivery and receipt metadata | No other volunteer's tasks. Active dispatched ownership required for normal field submission |
| Coordinator | Review incidents, hazards, warehouse and stock metadata, plans, assignments and evidence. Correct groups, approve current plans, reassign and assist recovery | No raw citizen data, user management, automatic stock issue or self-review |
| Coordinator with inventory_write | Coordinator actions plus receipt of positive stock against an exact version | No implicit permission from holding another role |
| Administrator | Provision scoped accounts, list members, change another member's role, permission or active state and read scoped audit records | Cannot self-grant or bypass task, stock, incident, report or evidence controls |

All active account roles may submit and check their own reports. Static 0001 token hashes have no authority. Existing operator and reporter memberships map to coordinator and citizen when no explicit grant exists. Existing non-demo identities without password credentials require supervised provisioning. No account is created for a guest. The persistence layer uses one inactive marker per operation to satisfy the original author foreign key. It has no credential and never appears in the account directory.

The same query builder authorizes list, detail and bulk reads. Volunteers see only tasks assigned to them in that operation. Prior upload and current task ownership are both required to see a delivery or receipt. Missing and inaccessible owned objects yield 404. Wrong roles or operations yield 403. Bulk assignment lookups return no results if any requested object is unavailable. No raw export, text search, arbitrary filter, cross-disaster dashboard or audit editing endpoint exists.

## Credentials

- Passwords use argon2-cffi Argon2id with per-password salt, 32 MiB, three passes and one lane. Four concurrent hashing slots bound memory. Unknown usernames take a dummy verification path. Password setup and replacement require 15–256 characters. Use unique, randomly generated setup passwords and rotate them after secure handover. See [OWASP password storage guidance](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html).
- Login issues HS256 JWTs with fixed issuer resilinet-api, audience resilinet-operations, user sub, random 256-bit jti and required iat, nbf and exp. Only HS256 is accepted. Session lifetime defaults to 900 seconds, configurable from 60 to 1800. Only SHA-256 of jti is stored with the user, expiry and revocation time. No password, permission claim, contact information or refresh token is embedded. Logout revokes one session. Password and grant changes revoke all sessions of the affected user. Reauthenticate after expiry. A disabled account, revoked session, inactive membership or closed disaster cannot execute privileged actions.
- Guest secrets are independent of JWTs. Generate 32 random bytes per event with the platform CSPRNG. The server stores only a SHA-256 hash, scope, event ID and expiry. The client must protect the secret. No token lookup or redisplay is available. Treat possession of the secret as permission to read only minimal status. See [OWASP session identifier guidance](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html).
- All credential transport is explicit header or login-body based. The API sets no authentication cookies. Keep access tokens in memory and exclude them from URL parameters, analytics, console logs, queued events and service-worker caches. Keep each guest secret separately in protected device storage where available. Browser storage is readable by compromised same-origin code. If persistent protected storage is unavailable, explain the loss of private tracking after reload without blocking an emergency. Enforce CSP, sanitize untrusted rendering, use text nodes, avoid unsafe HTML and clear account-specific caches on logout. See [OWASP HTML5 guidance](https://cheatsheetseries.owasp.org/cheatsheets/HTML5_Security_Cheat_Sheet.html).

## Production requirements

Set RESILINET_ENVIRONMENT=production, inject RESILINET_JWT_KEY as 32 cryptographically random bytes encoded in 64 lowercase hex characters and configure explicit HTTPS origins through RESILINET_CORS_ORIGINS. Keep the key in a secret manager separate from the DB, backups and Ed25519 keys. Rotate it on compromise or snapshot cutover to invalidate previous signatures. Use the same independent signing key for workers serving one environment. Keep keys distinct across environments. Production configuration fails closed on a missing key or insecure origins. Demo seeding and demo authentication are blocked in production. Development generates a temporary signing key per Settings instance unless explicitly configured. Restarting with a new key invalidates old tokens.

Use a TLS-terminating service or trusted reverse proxy, restrict direct access to the API port and accept forwarded scheme headers only from known proxies. Production rejects non-HTTPS API requests and sends HSTS over HTTPS. An application-side rejection cannot protect plaintext already sent. Terminate insecure transport at ingress before credentials are submitted. Local HTTP and test-client scheme checks provide no deployed TLS assurance. See [OWASP API transport guidance](https://cheatsheetseries.owasp.org/cheatsheets/REST_Security_Cheat_Sheet.html).

The single-process limiter uses a bounded in-memory map and 60-second windows. Defaults are 1800 requests globally, 600 SOS per disaster, 180 per authenticated account, 15 guest submissions per disaster and client signal, 8 logins per username and 120 logins globally. Authenticated password changes have their own account quota. X-Client-Id is a random installation UUID. Without it, the guest key falls back to a digest of a supplied capability or the event UUID. Signals are untrusted and replaceable. The global and operation limits remain active. No IP-only bans. Liveness is exempt. Reject oversized or stalled requests, enforce limits at the proxy too, and deploy shared quotas before scaling across processes. Restart resets process-local counters.

## Data minimization and retention

| Material | Access and lifetime |
| --- | --- |
| Guest access and session digests | Expire after 30 days and at JWT expiry respectively. Run the local prune-access command daily to remove expired rows. Revoked sessions are denied immediately |
| SOS and delivery observations | Restrict to the trusted persistence and processing boundary. Keep identifiable originals only for an approved operational purpose and retention period. Never put names, diagnoses or contacts in receipt payloads. Only redacted item, time and assignment fields are available for evidence review |
| Public dashboard | One coarse count band. Suppress counts below ten, including zero. Publish no coordinates, identity, text, inventory, routes or staffing |
| Audit and commands | Keep scoped actor, action, entity, server time, request correlation and necessary version or deduplication references. No raw medical reports, passwords, access tokens or private keys. Public guests and automated jobs have no authenticated actor |
| Logs and snapshots | Allowlisted application log fields only. Disable sensitive proxy and Uvicorn access logs. Store local files outside sync folders and source control. Use owner-only ACLs, encrypted disks and separately encrypted, access-controlled backups |

Before field use, assign a data steward to document purpose, jurisdiction, retention deadlines, incident closure, holds and backup expiry. Review access on reassignment and closure. The MVP does not automate erasure of protected history. For a required deletion or anonymization, use a reviewed migration or separated encrypted personal-data store that preserves opaque references, required aggregates, provenance and mandated audit records. Include backup expiry and prevent reintroducing removed data on restore. Do not disable history triggers ad hoc. Append-only application controls cannot protect against a malicious database administrator.

External SOS text and engine responses are data. A trusted local adapter receives immutable input and no session, signing key argument or privileged command handle. Invalid structured output goes to review. Imported Python is trusted executable code, with no OS sandbox. Isolate an untrusted engine in a restricted service before deployment, and never grant model tools permission to change roles, stock, allocations or assignments. No real LLM or routing engine was available during verification.
