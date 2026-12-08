# SummIT code structure

This page describes the current application structure. It is intended to be a
maintenance and review guide, not an exhaustive API reference.

## Repository layout

```text
.
├── project/
│   ├── __init__.py              Flask application factory and configuration
│   ├── auth.py                  OAuth login, session setup, and access guards
│   ├── main.py                  Task-oriented home, language, and profile routes
│   ├── public.py                Public meeting overview and document downloads
│   ├── documents.py             Signed-in document listing and task-specific uploads
│   ├── meeting_admin.py         Meeting administration routes
│   ├── liberation_admin.py      Liberation administration routes
│   ├── mail.py                  Admin-triggered mail routes
│   ├── mail_handler.py          Gotify client and mail-template rendering
│   ├── tasks.py                 Scheduled deadline and reminder mail command
│   ├── database.py              PostgreSQL connection-pool integration
│   ├── error.py                 HTTP, upload-size, and unexpected-error handlers
│   ├── i18n.py                  English/Swedish translations
│   ├── domain/                  Meeting and document types and value objects
│   ├── repositories/            Meeting, document, mail, and requirement SQL
│   ├── services/                Shared group lookup and meeting selection
│   ├── gamma/                   Gamma API client and response types
│   ├── mail_config/             Jinja mail templates and static mail variables
│   ├── templates/               Flask/Jinja HTML templates
│   └── static/                  Browser stylesheets and JavaScript modules
├── summit_database/
│   ├── seed.sql                 PostgreSQL schema and seed data
│   └── Dockerfile               Database image definition
├── documentation/
│   ├── code-structure.md        This document
│   ├── issue-status.md          Issue verification
│   └── er.puml                  PlantUML database relationship diagram
├── tests/                       Automated tests
├── wsgi.py                      WSGI entry point
├── Dockerfile                   Web application image
├── docker-compose.yml            Local web, mailer, database, and Gotify services
└── docker-compose-prod.yml       Portainer deployment using published images
```

## Application startup

`wsgi.py` exposes the Flask application. The application factory in
`project/__init__.py` loads environment variables, configures logging and the
upload-size limit, initializes the database and OAuth client, registers the
blueprints, installs error handlers, and registers the `send-due-mails` CLI
command.

The application has seven blueprints:

| Blueprint | Responsibility | Main surfaces |
| --- | --- | --- |
| `auth` | Login, logout, and user/session setup | OAuth callbacks and access decorators |
| `main` | Home, admin-page hub, language, and profile pages | `/`, `/admin/pages`, `/lang/...`, `/profile` |
| `public` | Public meeting overview and released documents | `/meetings/...` |
| `documents` | Signed-in document listing, upload, download, and deletion | `/documents/...` |
| `meeting_admin` | Meeting administration and exports | `/admin`, `/admin/...` |
| `liberation_admin` | Liberation requirements administration | `/admin/liberation/...` |
| `mail` | Admin-triggered announcements and liberation mail | `/admin/mail/...` |

## Request and data flow

1. A request enters through the WSGI application and the registered
   `before_request` hook restores the authenticated user from the session.
2. Authentication decorators in `auth.py` protect user and admin routes.
3. Route handlers in their concern-specific modules validate request input and
   permissions, then call repository functions.
4. Repositories perform PostgreSQL queries through `database.py`; document
   persistence also stores uploaded files under `/data/uploads`.
5. Routes render a template, redirect with a translated flash message, or
   return a file/JSON response.
6. Unexpected HTTP and application errors are rendered by `error.py`.

Templates contain HTML and load browser behavior from external modules in
`static/js/`; inline scripts and event-handler attributes are prohibited.

The public meeting overview uses a dedicated repository query for meeting
documents and division documents tied to the meeting's study period. Public
access begins one day after the upload deadline; `motespresidit`, `styrit`, and
`revisit` can access them earlier. Liberation documents are not part of this
overview.

The home page is a task hub. Anonymous users can open public meeting documents;
signed-in users get one link to `/documents/upload`, a task chooser for meeting,
section, and eligible liberation uploads. Separate upload routes show only the
fields for the selected task. Division uploads show requirement and submission
progress for the selected group and meeting. Admin-page users can open
`/admin/pages` from the header or home page to choose meeting or liberation
administration.
Division owners must be both configured for that meeting and identified by
Gamma as committees; societies are excluded.
Server-side checks in `documents.py` remain authoritative for owner
membership, document type/subtype, PDF signature, duplicate content, meeting
existence, and deadlines. A confirmed replacement updates the existing
document slot without changing its category metadata. Capability assignments
are centralized in `project/permissions.py`; admin-page access, early document
access, deadline overrides, and document-type permissions are separate
capabilities. Division upload owners are restricted to committees configured
for the selected meeting; the form shows submission progress and warns when a
selected document type is not required.

## Persistence model

The database schema is defined in `summit_database/seed.sql`; the corresponding
relationships are sketched in [`er.puml`](./er.puml). The central `Documents`
record stores common metadata and a filesystem path. A document is classified
through one of `MeetingDocuments`, `DivisionDocuments`, or
`LiberationDocuments`, with a type table for each classification.

Meetings refer to a `StudyPeriods` row and must have a deadline. Requirement
tables connect meetings or liberation group instances to required document
types. `SentMails` records successful scheduled-mail sends so later runs can skip
them.

OAuth callback URLs are generated from the request during local development.
The production Compose file sets `PUBLIC_URL=https://summit.chalmers.it`, so
the Gamma callback is explicitly generated as
`https://summit.chalmers.it/api/auth/callbacks/gamma`.

When `DEV_ENV` is enabled, the profile page exposes a development-only test
mail button. It calls `mail_example.py` through the application rather than
running a separate process.

## Background mail processing

The `summit_mailer` service runs the Flask `send-due-mails` command
periodically. `tasks.py` finds meetings with deadlines, sends reminder and
deadline-reached messages, and records successful sends in `SentMails`.
`mail_handler.py` renders templates from `project/mail_config/` with strict
variable checking before sending through Gotify.

## Deployment components

`docker-compose.yml` runs:

- `summit_web`: the Gunicorn-hosted Flask application;
- `summit_mailer`: the periodic mail command;
- `summit_db`: PostgreSQL with persistent database storage; and
- `gotify`: the mail delivery service.

`docker-compose-prod.yml` uses the published GHCR images
`ghcr.io/cthit/summit:dev` and `ghcr.io/cthit/summit-db:dev`. Its web service
is attached to the external `traefik` network and is routed to
`summit.chalmers.it` with TLS. The web and mailer services use the generic
external `gotify-mock` network for the current Portainer demo; the mock service
is maintained as a separate stack and can be shared by other services.

The Docker workflow in `.github/workflows/docker.yml` builds and publishes the
application and seeded database images to GHCR on pushes to `dev` and `main`.
Environment-specific credentials, OAuth settings, database settings, and
upload limits are supplied through `.env` or Portainer stack variables;
`.env-example` documents the expected variables.

## Verification scope

This page describes the current application structure; it does not claim that
all backlog issues are closed. See [`issue-status.md`](./issue-status.md) for
the issue-by-issue implementation evidence.
