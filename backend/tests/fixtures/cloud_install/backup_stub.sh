#!/usr/bin/env bash
# Test double of deploy/cloud/backup.sh for backend/tests/test_install_cloud_demo.py.
# install_cloud_demo.sh --upgrade runs it in test mode (AEGIS_TEST_BACKUP_SCRIPT) in place of the real script,
# which needs a real PostgreSQL. It mimics what the installer relies on: a backup directory under
# $AEGIS_BACKUP_ROOT and the line "backup: OK <directory>". FAKE_FAIL=backup makes it fail.
set -Eeuo pipefail
echo "backup-stub project=${AEGIS_PROJECT_DIR:-} state=${AEGIS_STATE_DIR:-}" >> "$FAKE_STATE/calls.log"
case ",${FAKE_FAIL:-}," in *",backup,"*) echo "backup: ERROR: simulated failure" >&2; exit 1 ;; esac
root="${AEGIS_BACKUP_ROOT:?AEGIS_BACKUP_ROOT is required}"
name="aegis_cloud_stub_$(date -u +%Y%m%dT%H%M%S)_$$"
install -d -m 0700 "$root" "$root/$name"
echo "backup: dump sha256 stub"
echo "backup: OK $root/$name"
