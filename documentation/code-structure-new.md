# Proposed SummIT code structure

This document describes the target structure for issue #2 and tracks the
phased implementation. Phases 0–8 and the authorization policy follow-up are
complete.

The guiding rule is to separate HTTP handling, use-case rules, SQL, and browser
behavior without adding layers that do not solve an existing problem.

## Baseline observations

- The original `project/main.py` combined route handlers, form validation,
  authorization decisions, Gamma lookups, upload processing, and ZIP
  generation.
- The original `project/data_handler.py` combined document and meeting data
  types, SQL, filesystem storage, and some upload rules.
- Several routes independently select meetings and build meeting context.
- Templates contain inline JavaScript and inline event handlers. That makes
  markup, translations, route URLs, and behavior change together.
- The database access layer is direct PostgreSQL through `psycopg2`; there is
  no ORM or migration tool.

There is already useful functionality to retain. The restructure should move
it behind clearer boundaries rather than rewrite it all.

## Repository layout

```text
project/
├── __init__.py                 # App factory; config and extension registration
├── auth.py                     # OAuth, session setup, login/admin guards
├── main.py                     # Public home, language, and profile routes
├── public.py                   # Public meeting overview and document downloads
├── documents.py                # Signed-in document routes
├── meeting_admin.py            # Meeting administration routes
├── liberation_admin.py         # Liberation administration routes
├── mail.py                     # Admin-triggered mail routes
├── database.py                 # PostgreSQL connection-pool lifecycle
├── error.py                    # HTTP and application error handlers
├── i18n.py                     # English/Swedish translations
├── domain/
│   ├── documents.py            # Document enums, owners, and shared value types
│   └── meetings.py             # Meeting and study-period value types
├── services/
│   ├── meetings.py             # Meeting selection and meeting use cases
│   ├── documents.py            # Upload, replacement, access, and publication rules
│   ├── groups.py               # Active groups, membership, and alumni access
│   └── mail.py                 # Mail use cases shared by routes and scheduled tasks
├── repositories/
│   ├── meetings.py             # Meeting and study-period SQL
│   ├── documents.py            # Document metadata and document query SQL
│   ├── requirements.py         # Meeting and liberation requirement SQL
│   └── mail.py                 # Sent-mail idempotency SQL
├── gamma/                      # Existing Gamma client and response types
├── mail_config/                # Existing mail templates and static variables
├── templates/
│   ├── components/             # Reusable Jinja partials/macros
│   └── ...                     # Page templates, no JavaScript or event handlers
└── static/
    ├── css/
    │   └── style.css
    └── js/
        ├── meeting-select.js
        ├── upload-form.js
        ├── meeting-admin.js
        ├── meeting-create.js
        └── liberation-admin.js

summit_database/
├── schema.sql                  # Empty-database schema and initial lookup data
└── Dockerfile

tests/
├── unit/                       # Domain and service rule tests
├── routes/                     # Flask request/authorization behavior
└── repositories/               # SQL-backed tests where worthwhile
```

Routes are separate blueprint modules at the package root to keep imports and
URL registration straightforward. Add more layers only when shared behavior
needs a clear owner.

## Responsibilities and reuse

| Concern | Existing functionality to reuse | Target home |
| --- | --- | --- |
| Meeting list and latest-first ordering | `fetch_meetings()` | `repositories/meetings.py` |
| Default/selected meeting and display label | Repeated selection in `/documents`, upload, and admin routes; `_meeting_label()` | `services/meetings.py`; shared meeting selector partial |
| Study-period inference | `infer_study_period_from_date()` | `domain/meetings.py` or `services/meetings.py`, covered by existing tests |
| Active and fallback committee groups | `get_groups()` and `get_group_id_to_name_map()` | `services/groups.py` |
| Gamma identity, groups, and alumni data | OAuth callback and existing Gamma client | `auth.py` plus `services/groups.py` for application-level group rules |
| Meeting document requirements | `get_document_requires()`, `set_document_require()`, `remove_document_require()` | `repositories/requirements.py`; called from meeting services |
| Liberation requirements | Existing get/set/remove and missing-document functions | `repositories/requirements.py`; called from liberation/mail services |
| Owner access and upload rules | `_document_access()`, `_authorized_liberation_requirement()`, upload route checks | `services/documents.py` |
| PDF, duplicate, size, and upload-count checks | Existing route checks, `DuplicateDocumentError`, and `UploadLimitError` | `services/documents.py`; retain validation at the server boundary |
| Document persistence and scoped queries | `upload_document()`, `fetch_documents_for_meeting()`, `fetch_document_by_id()` | `repositories/documents.py` |
| ZIP export | Existing ZIP creation and filename rules | `services/documents.py` or a small export helper, called by meeting-admin route |
| Mail rendering and delivery | `send_mail_config()` and mail templates | `services/mail.py`; route and scheduled task call the same use cases |
| Repeated page UI | Navigation, meeting selector, deadline, notices, document list | `templates/components/` |
| Browser interactions | Current inline scripts in templates | External files in `static/js/`, loaded with `defer` |

The former `data_handler.py` has been removed. SQL now lives in repositories;
shared domain values live in `domain/`. Keep one implementation of each
operation and update callers when moving it.

## Current progress

- Phase 1 characterization tests cover meeting selection, upload ownership,
  deadlines, duplicate/replacement handling, login, and download scoping.
- Domain types and study-period inference are in `domain/`.
- Phase 3 routes are split into concern-specific blueprints. Meeting, document,
  mail, and requirement SQL is in repositories; Gamma group lookup is in
  `services/groups.py`.
- Phase 4 browser behavior is in `static/js/`; templates only reference
  external scripts, and a test rejects inline scripts and event handlers.
- Phase 5 reuses the navigation already shared by `base.html`, adds shared
  meeting, deadline, and document-list components, and defaults selectors to
  the latest meeting without treating an invalid explicit ID as a default.
- Phase 6 adds a public meeting overview backed by a dedicated repository
  query for meeting and study-period division documents. They become public
  one day after the required deadline. `motespresidit`, `styrit`, and
  `revisit` can view them earlier and upload minutes.
- Phase 7 makes the home page a task hub, sends sign-ins back to that hub, and
  separates meeting, section, and liberation uploads into focused workflows.
  Section uploads show required and completed documents for the selected
  group and meeting; successful uploads return to that progress view.
- Phase 8 completed a maintainability review of routes, services, repositories,
  capability policy, and tests. No code changes were warranted: SQL remains in
  repositories, shared meeting selection and capabilities have single owners,
  and public document listing and download use the same release-policy query.
  The document route and repository remain cohesive around document workflows;
  splitting them by line count alone would add indirection without clarifying
  responsibilities. Authorization policy refinement remains a separate,
  in-progress follow-up.

## Request and data flow

```text
Browser
  ├── HTML form / link ──> blueprint route
  └── external JS ───────> existing route or small JSON endpoint
                               │
                         service/use case
                          ├── repository ──> PostgreSQL
                          ├── groups ───────> Gamma
                          └── mail ─────────> Gotify
```

- A blueprint translates HTTP input into a use-case call and translates its
  result into a response, flash message, redirect, or template.
- A service owns application rules that must behave consistently across
  multiple routes, such as selecting a meeting or authorizing an upload.
- A repository owns SQL and returns domain values or plain data structures. It
  does not decide which user is allowed to perform an operation.
- Templates render data and standard HTML. They do not contain scripts or
  inline event attributes.
- External JavaScript handles progressive enhancement only. Server-side
  validation remains authoritative.

## Authentication and document visibility

| Surface | Access |
| --- | --- |
| Public meeting overview | Anonymous and signed-in users |
| Login and language selection | Public |
| Personal document list, upload, download, and delete | Signed-in users |
| Meeting and liberation administration | Authorized admins |
| Mail actions | Authorized admins |

The public overview uses a dedicated repository query restricted to meeting
documents and division documents tied to the selected meeting's study period.
It does not reuse the personal-document query or admin ZIP-export query, and it
never includes liberation documents. Files become public one day after the
meeting deadline. Early access belongs to `motespresidit`, `styrit`, and
`revisit`; meetings require a deadline.

## Database and fresh-launch assumption

For the current WIP, it is acceptable to wipe the database and build the
initial schema for the target application. Therefore:

- No migration of existing WIP records is required for this restructure.
- Schema changes needed for visibility, minutes, or document lifecycle can be
  designed directly into `seed.sql`.
- The existing seed SQL should become a clean empty-database bootstrap, with
  only required lookup/reference data included.
- Test setup should create a fresh database/schema and be repeatable.
- Before real users or important data exist, decide how future upgrades are
  applied. A fresh-install schema is not a long-term upgrade strategy.

Keep direct SQL and `psycopg2` initially. A repository boundary makes SQL
testable and replaceable without requiring an ORM. Do not add an ORM or a
migration framework solely to support this restructure.

## External JavaScript rules

1. Templates contain no `<script>` blocks and no `on*` event attributes.
2. Load page behavior from external files under `project/static/js/` using
   `defer`.
3. Use stable IDs and `data-*` attributes to connect a page to its behavior.
   Render translated text and endpoint URLs as escaped attribute values, not
   executable code.
4. Prefer ordinary links and form submissions. Use JSON endpoints only for
   interactions that benefit from asynchronous behavior.
5. Keep all validation and authorization on the server. JavaScript controls
   visibility and user feedback; it is not a trust boundary.
6. If JavaScript fails, essential navigation and form submission should still
   work where practical.

## Incremental implementation plan

### Phase 0: Agree on the boundaries

- Confirm this target layout and keep the current site behavior unchanged
  during the first extraction.
- Publication policy is now set: all meeting and study-period division
  documents are public one day after the required deadline; the three admin
  groups can view them earlier and upload minutes.

### Phase 1: Add characterization tests

- Cover current meeting selection, upload owner checks, deadline rules,
  duplicate/replacement behavior, and document access.
- These tests describe behavior to preserve; they are not an excuse to retain
  undesirable UX or unsafe access.

### Phase 2: Extract shared domain and service logic

- Move meeting and document types out of the large data handler.
- Centralize meeting context, group context, and document upload/access rules.
- Keep the existing routes calling the new services until behavior is
  verified; avoid a simultaneous UI redesign.

### Phase 3: Split route blueprints and repositories

- Move routes by user-facing concern.
- Move SQL by entity/query responsibility.
- Register each blueprint through the existing application factory.
- Remove obsolete functions from `main.py` after callers are updated.

### Phase 4: Remove inline JavaScript

- Move upload, meeting-admin, meeting-create, and liberation-admin behavior to
  external static modules.
- Replace inline event attributes with listeners bound by those modules.
- Add a test or static check that fails if templates add inline scripts or
  event-handler attributes.

### Phase 5: Shared page components and meeting navigation

- Add shared navigation, meeting selector, deadline/notice, and document-list
  components.
- Select the latest meeting by default and allow users to change it.
- Test no meetings, invalid IDs, and a valid explicit selection.

### Phase 6: Public overview and issue #2 features

- Add the public route and public-only document query. **Complete:** the
  overview lists meeting and division documents; downloads recheck the same
  release policy.
- Implement publication and meeting lifecycle rules before rendering files.
  **Complete:** publication is one day after the required deadline; admins
  bypass it.
- Include agenda, nominations, reports, motions, minutes, and other meeting
  documents. Minutes uploads are restricted to the three admin groups.

### Phase 7: Redesign user workflows

**Complete:** the current workflows were not treated as the baseline to polish.
The main page is now organized around user tasks, while public document access
remains available without requiring login:

| User/task | Target workflow |
| --- | --- |
| Public reader | Main page → view meeting documents → latest meeting by default → change meeting to browse older documents → open released documents grouped by relevance. |
| Section representative | Login → choose "Submit documents" → choose section documents → latest meeting by default, with an obvious way to change it → choose a group → see that group's required documents → upload and get a clear result/remaining-work state. |
| Liberation document submitter | Login → choose "Submit documents" → choose the distinct liberation-document task → choose the eligible committee-year and document type → upload. Keep this out of the ordinary section-document flow. |
| Meeting admins (`motespresidit` and `styrit`) | Login → choose Admin pages from the header or home page → open the meeting admin workspace → manage its deadline and requirements, review/download submissions, and send announcements. Keep these tasks together in the meeting context. |

- Make the home page a task chooser rather than a welcome-only page. Signed-out
  users can view meeting documents; protected tasks lead through login. Show a
  single upload entry that leads to the upload-task chooser.
- Split the current all-purpose upload form into task-specific entry points.
  Keep the existing document rules and server-side authorization; don't make
  users understand internal document categories when a task can provide the
  right context.
- Provide one Admin pages hub linking to meeting and liberation administration.
- Keep “submit a motion” explicitly low priority and outside this phase's
  implementation; do not present an unfinished workflow as a working option.
- At Phase 7 completion, the shared admin rule included all three groups.
  Authorization was later split into explicit capabilities; see the follow-up
  below.
- Home, public-document browsing, section uploads, liberation uploads, and
  meeting-admin entry points are covered by focused route/template tests.
- Keep CSS minimal, but allow structural and visual changes that are needed to
  make the new workflows clear and accessible.

### Authorization policy follow-up (complete)

Group capabilities are configured in `project/permissions.py`. Keep admin-page
access (`motespresidit`, `styrit`), early document access (all three current
admin groups), and deadline overrides (`motespresidit`, `styrit`) separate.
Apply upload rules one type at a time, enforcing each rule on the server and
using the same policy to shape the form:

| Document type | Uploader and owner rule |
| --- | --- |
| Motion, interpellation, other | Any authenticated user; self or a group they belong to. |
| Proposition | `styrit` or `motespresidit`; owned by `styrit`. |
| Agenda and minutes | `motespresidit`; owned by `motespresidit`. |
| Nominations | `motespresidit` or `valleb`; owned by the matching role group. |
| Division documents | Required groups that Gamma identifies as committees; members upload for their own groups, while `motespresidit` may choose any eligible committee. |
| Liberation documents | A matching alumni group and configured requirement; `motespresidit` may choose any configured requirement group. |

Implemented policy slices cover all listed meeting, division, and liberation
upload rules. The form reflects the allowed types and owners, while the routes
enforce capabilities, role-matched ownership, committee requirements, and the
motespresidit liberation override server-side.

### Phase 8: Final maintainability pass

- Review the resulting code across all phases for duplicated rules, unclear
  responsibilities, unnecessary abstractions, and modules that remain too
  large.
- Simplify or consolidate only where it improves clarity without weakening
  boundaries, tests, or authorization.
- Keep this review focused on maintainability; do not use it to expand the
  feature scope or introduce a visual redesign.

Also do a small maintainability check at the end of each implementation phase:
remove obsolete code, check that shared rules have one owner, and ensure the
new boundary is covered by focused tests before continuing.

## Implementation status

Implementation proceeds one phase at a time, with a separate commit per phase.
The public overview and workflow redesign are complete in Phases 6 and 7.
The Phase 8 maintainability pass and authorization refinement are complete.

## Acceptance checks for the restructure

- Route modules do not contain SQL or duplicate domain authorization rules.
- Repository functions do not depend on Flask request/session globals.
- Public queries cannot return personal/private documents.
- Browser behavior is in static files; templates have no inline JavaScript or
  event-handler attributes.
- Existing upload, deadline, and access behavior remains covered by tests.
- A fresh database can be initialized repeatably from the new schema.
- Each phase is independently reviewable and does not require the entire
  restructure to land as one change.
- A final maintainability pass has checked for duplication, unclear
  responsibilities, and avoidable complexity.

## Not included in this proposal

- Building the full motion-review workflow from issue #20.
- Introducing an ORM, frontend framework, or elaborate generic service layer.
