# Release and update process (foundation)

Development version: 0.1.0. This is not a production release.

The host checks the latest stable GitHub release in a background thread when RM_UPDATE_CHECK=1 is configured in the host environment or .env. The default is off until network approval. No database contents, part identifiers, or credentials are sent. A failed check never blocks startup. The administrator can view release notes through Software Updates.

For a private repository, unauthenticated GitHub API requests may fail. Use an approved internal distribution endpoint or authentication design before enabling production checks. Do not embed tokens in the executable.

## Release gates
- Run tests on synthetic data and build/test the Windows package.
- Publish an approved, signed Windows package and independently verified digest with a stable version tag matching the embedded VERSION.
- Keep application binaries separate from persistent data using RM_DATA_DIR and preserve the host configuration.
- Stop the host server, make and validate a database backup, and retain the previous executable distribution before installing.
- Test migration and startup on a copy before opening access to mechanics.
- If startup fails, stop the new version and restore the previous distribution and matching pre-upgrade database before resuming access. Never overwrite post-upgrade work without reconciliation.

Automatic download, signature verification, installation and rollback are not implemented by this foundation. They require an approved distribution channel, signing process, and Windows validation. Never execute an unverified release or bypass corporate controls.
