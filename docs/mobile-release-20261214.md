# Mobile release 2026-12-14

Production custom app base fcb70dc759 plus 85 source and test changes captured in 8eb53ae1e8.
No production Git checkout, cleanup or core changes. Pre-release backups under
private/backups/20261214_183354-erp_solua_one-*.
Release 1274e15403ba changes only api/mobile.py, api/sales.py, www/mobile/index.py,
www/mobile/index.html on the server. Other changes are local release tooling or tests.
No bundled assets. Draft v1 keys have no owner and are left intact but never restored.

From this worktree run python scripts/mobile_regression.py for 13 isolated checks.
python scripts/mobile_release_guard.py verify compares the deployed files with Git
and the snapshot manifest in private/deployment_snapshots/20261214-mobile-1274e15403ba.
For an authorized rollback of this release only, run python scripts/mobile_release_guard.py rollback
after backup. The guard rejects intervening source changes. Clear site and website caches,
restart frappe-bench-web:frappe-bench-frappe-web and verify the live page and API again.
The guard's install mode is specific to the original one-time backup and snapshot.
The read-only production fixture tests/mobile_live_readback.py assumes the catalogue on release day.
Run it via the Bench environment Python from sites with the test piped on stdin.

## Grid follow-up

7feb803783 merges both customization histories using production as the runtime baseline.
6aeccca060 adds three and four columns to inventory and sales. Only www/mobile/index.html
changed on production. Backup 20261214_200602, snapshot 20261214-mobile-6aeccca06005.
Run python scripts/mobile_regression.py for 18 checks. Use python scripts/mobile_release_guard.py verify grid
for this version and rollback grid to restore the previous page after a fresh backup.
Use the cache and web reload steps above. The older four-file verification applies only after
rolling back the grid update.
