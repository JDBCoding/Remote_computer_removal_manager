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
6. Keep the data folder on the host's local disk, not a network share or synchronized folder. Startup and hourly backups are stored in its backups subfolder; retain an independently protected copy as required by local policy.
7. Stop the host before maintenance. Do not overwrite an existing database or replace a running executable. Use a separate test data directory when evaluating a new build.

Email and update checks are optional and require approved configuration. No real email or internal network validation is included in CI. Automatic update installation and rollback are not yet implemented.
