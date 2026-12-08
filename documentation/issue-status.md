# Issue verification

**Branch reviewed:** `issue_2`
**Compared with:** `origin/main`
**Review date:** 2026-12-08

| Issue | Status | Implementation status | Evidence and conclusion |
| --- | --- | --- | --- |
| [#29](https://github.com/cthit/SummIT/issues/29) Add section meeting protocol | Open | Not implemented | No section-meeting minutes subtype or post-meeting protocol workflow is present; the meeting document type enum has no protocol type. |
| [#28](https://github.com/cthit/SummIT/issues/28) Option to upload nominations and agenda | Open | Implemented in code | `NOMINERINGAR` and `DAGORDNING` are valid meeting-document subtypes and are rendered in the upload form. |
| [#26](https://github.com/cthit/SummIT/issues/26) Cannot upload liberation documents without a meeting | Open | Implemented in code | Liberation uploads do not require a selected meeting and are stored without a meeting ID. |
| [#24](https://github.com/cthit/SummIT/issues/24) Plan workflow for database migrations | Open | Not implemented | The project uses direct SQL against the seed schema and has no migration tool or documented migration workflow. |
| [#18](https://github.com/cthit/SummIT/issues/18) Control who can upload what from admin GUI | Open | Partial | Admins can configure division-document requirements in the meeting administration UI, and the upload UI restricts personal uploads. The UI still allows a group to select non-required division types, so the complete “depending on group and requirements” behavior is not demonstrated. |
| [#22](https://github.com/cthit/SummIT/issues/22) Auto select latest meeting | Open | Implemented in code | Document and upload pages select the latest meeting by default when no `meeting_id` is supplied; tests cover both defaults. |
| [#21](https://github.com/cthit/SummIT/issues/21) Meeting announcement should go to all committees | Open | Partial | The announcement route sends only to groups returned by `get_document_requires(meeting_id)`, so whitelisted groups without requirements are still excluded. |
| [#20](https://github.com/cthit/SummIT/issues/20) Motion handling | Open | Partial | Motion is supported as an upload subtype and the database has motion document support, but the requested review workflow, visibility rules, mail notification, and deadline lock are not implemented. |
| [#19](https://github.com/cthit/SummIT/issues/19) Limit upload amounts for certain documents | **Closed** | Implemented in code | Budget and verksamhetsplan are limited to one per committee/year; quarterly reports to one per committee/LP; liberation documents to one per committee-year/type with exact alumni-group authorization. |
| [#17](https://github.com/cthit/SummIT/issues/17) Weird error when uploading a file too large | **Closed** | Implemented in code | Oversized files are rejected in the browser before submission, while the translated `RequestEntityTooLarge` handler remains as the server-side fallback. |
| [#16](https://github.com/cthit/SummIT/issues/16) Overwrite duplicate files | Open | Implemented in code | When a document already occupies the same owner/meeting/type slot, the upload flow asks for confirmation and replaces its file while preserving its category metadata. |
| [#15](https://github.com/cthit/SummIT/issues/15) Download only relevant liberation documents | Open | Not resolved | The admin download query selects liberation documents for all whitelisted groups, rather than filtering them by the configured yearly liberation requirements. |
| [#14](https://github.com/cthit/SummIT/issues/14) Edit mail configs from admin view | Open | Not implemented | Mail templates are loaded from `project/mail_config/`; no admin route or editor for changing them is present. |
| [#13](https://github.com/cthit/SummIT/issues/13) Limit file type for uploads | **Closed** | Implemented in code | Uploads require a `.pdf` extension and `%PDF-` signature in the server-side route; the form also advertises PDF-only input. |
| [#12](https://github.com/cthit/SummIT/issues/12) Add error handling | Open | Partial | Dedicated handlers cover 413, HTTP exceptions, and unexpected exceptions, with logging for unexpected failures, but the issue remains open because error handling is not completely resolved. |
| [#11](https://github.com/cthit/SummIT/issues/11) Better error messages for end users | Open | Partial | Upload failures use translated flash messages and a translated error template, but the issue remains open because the complete user-facing error behavior is not resolved. |
| [#10](https://github.com/cthit/SummIT/issues/10) Limit file size for uploads | **Closed** | Implemented in code | `APP_MAX_CONTENT_LENGTH` limits uploads server-side and the upload form uses the same configured limit to prevent oversized files from being submitted. |
| [#9](https://github.com/cthit/SummIT/issues/9) Limit upload options by group and requirements | Open | Partial | Owner membership and personal-upload restrictions are enforced server-side, and requirements are displayed/annotated. Non-required group document types are warned about rather than blocked. |
| [#8](https://github.com/cthit/SummIT/issues/8) Mail meeting admins after deadline | **Closed** | Implemented in code | The scheduled mail command sends a deadline-reached message after the configured deadline and records it in `SentMails`. |
| [#7](https://github.com/cthit/SummIT/issues/7) Infer LP from date | **Closed** | Implemented in code | `infer_study_period_from_date` maps dates to LP values and is exposed through the admin preview endpoint. |
| [#6](https://github.com/cthit/SummIT/issues/6) Infer year from date | **Closed** | Implemented in code | The same date inference returns the study year, including the January-to-previous-year LP2 boundary. |
| [#5](https://github.com/cthit/SummIT/issues/5) Send duty liberation mail | **Closed** | Implemented in code | Admins can trigger liberation mail for groups with missing required documents; sends are deduplicated by year. |
| [#4](https://github.com/cthit/SummIT/issues/4) Send mail when deadline approaches | **Closed** | Implemented in code | The scheduled mail command sends per-group reminders within the configured number of days before a deadline. |
| [#3](https://github.com/cthit/SummIT/issues/3) Add deadline to meeting creation | **Closed** | Implemented in code | Meeting creation and editing expose a deadline, store it, and normalize it to 23:59 on the selected date. |
| [#2](https://github.com/cthit/SummIT/issues/2) Make prettier | Open | Not started | An attempt has been made, it was not pretty |
