# Module 01: Organization, identity and authorization

The executable teaching slice is `platform_modules.identity_policy.demo()`. All identities and rows are synthetic; each call creates fresh in-memory state. No external services, persistent identity records or real authentication are involved.

| ID | Capability | Status | What is demonstrated / not yet integrated |
|---|---|---|---|
| 001 | Multi-tenancy | Partial | Organization-keyed membership and record decision scope; no database isolation or independent runtime infrastructure. |
| 002 | Identity federation | Planned | OIDC/OAuth and SAML are not implemented; use real organizational IdP integration later. |
| 003 | RBAC | Partial | Admin-assigned organization roles and per-action allow rules with immutable admin assignment in demo; no authenticated admin UI. |
| 004 | ABAC and ReBAC | Partial | Same-department and owner-only conditions; no relationship graph or arbitrary rule language. |
| 005 | Granular data authorization | Partial | Collection, record and field projections on synthetic records; arbitrary DB/document access and gateway integration not implemented. |
| 006 | Dynamic data masking | Partial | Fixed replacement marker for allowed masked fields, omission of non-allowed fields; no partial reveal. |
| 007 | Policy engine | Partial | Typed declarative rules with deny-first and default deny; no persisted policy versioning or external enforcement. |
| 008 | Permission simulation | Partial | JSON decision metadata without field values; no identity impersonation, policy diff or production simulator. |

A reader can read a course's title and a masked feedback field but cannot use it in a model. A synthetic administrator assigns a reviewer role, then a separate use rule allows just the title when the reviewer owns the course. A permission simulation returns field names, matching rule IDs and the decision, never actual row values. The projected example in the demo contains only synthetic values.

Run `python -m unittest -v test_identity_policy` from the package directory. The demo is a teaching component; it does not enforce actual gateway identity, tenant isolation, authentication, or authorization.
