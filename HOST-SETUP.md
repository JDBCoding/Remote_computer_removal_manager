# Removal Manager — Windows host test guide

This is a development test package, not an approved production release.

1. Extract the complete package into a local folder. Keep the executable and its accompanying _internal folder together.
2. Use a separate local data folder for the test. Do not point the development package at a populated shop database.
3. Open PowerShell and set:
   ```powershell
   $env:RM_DATA_DIR = "$env:LOCALAPPDATA\RemovalManager-Test"
   $env:RM_BIND = "127.0.0.1"
   $env:RM_ALLOWED_HOSTS = "127.0.0.1,localhost"
   .\RemovalManager.exe
   ```
4. Create the administrator account when prompted. Mechanics do not need accounts. Open the displayed local browser address.
5. For approved LAN testing only, stop the server, set RM_BIND to 0.0.0.0 and RM_ALLOWED_HOSTS to localhost,127.0.0.1 and the approved host name/IP. Use a restricted firewall rule and approved network configuration. Do not expose the service to the internet. Admin credentials require approved HTTPS protection on shared networks.
6. Keep the data folder on the host's local disk, not a network share or synchronized folder. Verified daily backups run while the server is running, including the development runserver. Set RM_BACKUP_DIR in .env to an approved absolute backup directory separate from the active database (default: data folder/backups). Keep the active database on a local disk. Retain an independently protected copy as required by local policy.
7. Stop the host before maintenance. Do not overwrite an existing database or replace a running executable. Use a separate test data directory when evaluating a new build.

Email and update checks are optional and require approved configuration. No real email or internal network validation is included in CI. Automatic update installation and rollback are not yet implemented.

## Contact Me and feedback inbox
The Contact Me link accepts software bug reports, feature ideas and general feedback. Every valid
submission is saved to the shop database, even when email is not configured or cannot be delivered.
An active superuser can open Admin > Feedback inbox (or the Feedback Inbox button on the Contact Me page)
to review messages, filter by category or delivery status, add notes and track New, Under review,
In progress and Resolved feedback. Original submissions are read-only in the inbox.
Optional email notifications use the same approved TLS SMTP relay configuration as deletion-review mail,
but a separate recipient. There is no default recipient and no email is sent unless explicitly configured.

For authorized on-site testing, set these environment variables before launching the host:
```powershell
$env:RM_SMTP_HOST = "<approved SMTP relay>"
$env:RM_SMTP_PORT = "587"
$env:RM_SMTP_FROM = "<approved sender address>"
$env:RM_FEEDBACK_EMAIL = "<your approved recipient address>"
# If the approved relay requires authentication, configure RM_SMTP_USER and RM_SMTP_PASSWORD securely.
```
Use only approved internal routing and synthetic feedback during testing. Do not put credentials,
aircraft data, part or drawing identifiers, or other restricted information into feedback.
The form sends plain-text feedback to the fixed configured recipient; it cannot send attachments
or change the recipient. The inbox records whether the email was sent, failed, or was not configured.
Pending indicates that delivery was in progress or its final outcome could not be recorded. Email failures
are not automatically retried; the feedback remains available in the inbox. Real delivery requires authorized
on-site validation. Migration 0005 adds a feedback table; the launcher backs up a compatible existing database
before applying it. Test using isolated synthetic data before deployment.

## Removal Packages
This build adds three package tables through migration 0004. The launcher creates a
pre-migration SQLite backup before applying it to an existing compatible database.
Evaluate only against a new or isolated synthetic database. Do not overwrite a populated database.

Packages reference existing part records rather than copying them. The same part may
belong to multiple packages. Every package edit is saved as a membership/notes revision.
Linked parts are protected against hard deletion while they belong to a package.
Remove the membership first if a part must be removed following the authorized review process.

A package is a user-curated historical reference, not an approved instruction or removal
sequence. Mechanics must review every prefilled planning entry and supply operation numbers
themselves, using approved source documents to verify applicability.


### Trusted XML location imports

The original XML export is trusted for source geometry. Removal Manager keeps
source identity and XYZ bounds in internal metadata, converts to boom coordinates
and calculates relative names from all locations for a part. New location notes
remain blank; re-uploading the original export repairs matching legacy records
without discarding mechanic notes. Unclear names need review. The provisional
naming tolerance is 0.100 coordinate units, not a manufacturing tolerance.

Before enabling automatic converted-location verification, compare the existing
boom conversion against independent known reference locations, including signed
BL, forward/aft STA and upper/lower WL, and verify units and applicability.
Naming assumes increasing STA is aft, increasing signed BL is right, and
increasing WL is upper. After the local administrator validates the transform
and directions, set `RM_BOOM_CONVERSION_VALIDATED=1` in the host's local .env
and restart. This removes the per-import conversion acknowledgement. Otherwise
the source is marked verified but the conversion remains provisional. This is
not an inspection, an installation authorization, or a QA buyoff.

## BAC specification hyperlinks

Set `RM_BAC_URL_TEMPLATE` in the host's ignored local `.env` file to the approved
internal specification lookup URL, replacing the specification number with the
literal `{spec}` placeholder. Alternatively set the environment variable before
starting the host. Restart to apply the configuration. An empty value disables
links. Do not commit internal URLs or local configuration to the repository.
The renderer recognizes BAC plus four digits, optionally followed by a hyphen
and one or two digits, preserves saved notes, and opens links in a new tab.
Validate the actual destination on the authorized internal network.

## Database protection

- Stop the server and other database writers before upgrading. Create an independent verified backup before pulling or migrating.
- Run `python manage.py backup_database` or `python run_removal_manager.py --backup` to make a manual snapshot. Both use SQLite's online backup API and an integrity check, not a raw copy of the live file.
- The admin DATABASE BACKUPS page shows the configured destination, last successful snapshot, failures and recent files. The button is restricted to active superusers.
- `python manage.py migrate` creates a verified pre-migration snapshot of an existing SQLite database and blocks the migration if backup fails.
- Automatic snapshots run once per UTC day while the server runs; failures retry hourly. Daily snapshots are retained for 30 days. Manual, pre-migration and legacy snapshots are not automatically removed. Monitor available storage.
- Backups contain all database records, including account data. Restrict folder permissions and use approved storage. Do not commit snapshots or status files to GitHub. The backup does not include .env, application code or external files.
- UNC filesystem paths no longer use SQLite file URIs. This does not make a live SQLite database on a network share safe, particularly in WAL mode. Keep the working database local and validate backup destination permissions.
- Restore only with all server processes stopped, preserve the current database first, and verify a snapshot on an isolated copy before replacing anything. No one-click restore is exposed.
