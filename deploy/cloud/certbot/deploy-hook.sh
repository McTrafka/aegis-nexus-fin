#!/usr/bin/env bash
# AEGIS NEXUS cloud edge — certbot deploy hook (runs as root after every issue or renewal):
#   certbot ... --deploy-hook /opt/aegis-nexus/deploy/cloud/certbot/deploy-hook.sh
#
# Why a copy: certbot keeps the private key root-only (/etc/letsencrypt/archive is 0700), while
# the edge proxy runs as the unprivileged nginx user (uid/gid 101) with a read-only root FS.
# The edge never mounts /etc/letsencrypt; it reads a versioned copy:
#
#   $AEGIS_EDGE_TLS_DIR                 (default /var/lib/aegis-nexus/edge-tls)  0700 101:101
#   ├── versions/<utc>-<fp12>/            one certificate + key pair            0700 101:101
#   │   ├── fullchain.pem                                                       0444 101:101
#   │   └── privkey.pem                                                         0400 101:101
#   ├── current  -> versions/<id>         the active pair (nginx reads current/*)
#   └── previous -> versions/<id>         the last pair that worked (kept for rollback)
#
# Transaction:
#  1. the new certificate and key are parsed, checked to be unexpired and to belong together,
#     and written to a new version directory BEFORE anything active changes;
#  2. `current` is switched with one rename(2) of a prepared symlink, so nginx always sees the
#     certificate and the key of the same version;
#  3. if the edge runs, `nginx -t` and `nginx -s reload` are run; if either fails, `current`
#     is switched back to the previous version (and nginx reloaded on it), the new version is
#     removed and the hook exits non-zero;
#  4. on success the old active version becomes `previous`; older versions are pruned.
#
# SELinux (RHEL family): the edge mounts $DEST with `:Z`, so $DEST carries the container's MCS
# label (container_file_t:s0:cNNN,cMMM). Everything the hook creates while the edge runs would
# get the hook's own level (s0, no categories) and nginx could not read it, so every new
# version directory, file and symlink gets the context of $DEST (chcon --reference).
# Nothing secret is printed: only the version id, subject, expiry and certificate fingerprint.
set -Eeuo pipefail
umask 077

DEST="${AEGIS_EDGE_TLS_DIR:-/var/lib/aegis-nexus/edge-tls}"
EDGE_UID="${AEGIS_EDGE_UID:-101}"
EDGE_GID="${AEGIS_EDGE_GID:-101}"
EDGE_CONTAINER="${AEGIS_EDGE_CONTAINER:-aegis-edge}"
DOCKER="${AEGIS_DOCKER:-docker}"

log() { echo "deploy-hook: $*"; }
fail() { echo "deploy-hook: ERROR: $*" >&2; exit 1; }

lineage="${RENEWED_LINEAGE:-}"
[[ -n "$lineage" && -d "$lineage" ]] || fail "RENEWED_LINEAGE is not set or not a directory (run from certbot --deploy-hook)"
[[ -s "$lineage/fullchain.pem" && -s "$lineage/privkey.pem" ]] || fail "fullchain.pem or privkey.pem missing in $lineage"
command -v openssl >/dev/null || fail "openssl is required"
[[ "$DEST" == /* && "$DEST" != "/" ]] || fail "AEGIS_EDGE_TLS_DIR must be an absolute directory path"

# ------------------------------------------------------------ 1. verify before any switch
openssl x509 -noout -in "$lineage/fullchain.pem" 2>/dev/null || fail "the certificate cannot be parsed"
openssl x509 -noout -checkend 0 -in "$lineage/fullchain.pem" >/dev/null 2>&1 || fail "the certificate has expired"
cert_pub="$(openssl x509 -noout -pubkey -in "$lineage/fullchain.pem" | openssl sha256)"
key_pub="$(openssl pkey -pubout -in "$lineage/privkey.pem" 2>/dev/null | openssl sha256)" \
    || fail "the private key cannot be parsed"
[[ "$cert_pub" == "$key_pub" ]] || fail "the private key does not match the certificate; the active pair is unchanged"
fingerprint="$(openssl x509 -noout -fingerprint -sha256 -in "$lineage/fullchain.pem" | sed 's/.*=//; s/://g')"

install -d -m 0700 -o "$EDGE_UID" -g "$EDGE_GID" "$DEST" "$DEST/versions"
if command -v flock >/dev/null; then
    exec 9>"$DEST/.lock"
    flock -w 60 9 || fail "another deploy hook holds $DEST/.lock"
fi

old_target="$(readlink "$DEST/current" 2>/dev/null || true)"
if [[ -n "$old_target" ]] \
   && cmp -s "$lineage/fullchain.pem" "$DEST/$old_target/fullchain.pem" \
   && cmp -s "$lineage/privkey.pem" "$DEST/$old_target/privkey.pem"; then
    log "unchanged: the active version ${old_target#versions/} already holds this pair"
    exit 0
fi

# Copy the SELinux context of $DEST onto the given paths (recursively, symlinks themselves).
# No-op when SELinux is not in use (other distributions, CI); a failure is fatal because nginx
# would not be able to read the pair.
selinux_relabel() {
    if command -v selinuxenabled >/dev/null 2>&1 && selinuxenabled 2>/dev/null; then
        command -v chcon >/dev/null 2>&1 || fail "SELinux is enabled but chcon is not installed (coreutils)"
        chcon -R -h --reference="$DEST" -- "$@"             || fail "chcon --reference=$DEST failed for $*; the edge could not read the new pair"
    fi
}

id="$(date -u +%Y%m%dT%H%M%SZ)-${fingerprint:0:12}"
[[ -e "$DEST/versions/$id" ]] && id="$id-$$"
staging="$(mktemp -d "$DEST/versions/.incoming.XXXXXX")"
cleanup() { [[ -n "${staging:-}" && -d "$staging" ]] && rm -rf -- "$staging"; rm -f -- "$DEST/.current.new" "$DEST/.previous.new"; }
trap cleanup EXIT
install -m 0444 -o "$EDGE_UID" -g "$EDGE_GID" "$lineage/fullchain.pem" "$staging/fullchain.pem"
install -m 0400 -o "$EDGE_UID" -g "$EDGE_GID" "$lineage/privkey.pem" "$staging/privkey.pem"
chown "$EDGE_UID:$EDGE_GID" "$staging"
chmod 0700 "$staging"
selinux_relabel "$staging"
mv -T "$staging" "$DEST/versions/$id"
staging=""

# Point a symlink NAME at TARGET with one rename(2). With "best-effort" a relabel failure is only
# logged: a rollback must always switch back, and "previous" is switched after the new pair is live.
switch_link() {
    local name="$1" target="$2" mode="${3:-strict}"
    ln -sfn "$target" "$DEST/.$name.new"
    chown -h "$EDGE_UID:$EDGE_GID" "$DEST/.$name.new"
    if [[ "$mode" == best-effort ]]; then
        ( selinux_relabel "$DEST/.$name.new" ) || log "warning: could not copy the SELinux context to $name; run: chcon -R -h --reference=$DEST $DEST"
    else
        selinux_relabel "$DEST/.$name.new"
    fi
    mv -Tf "$DEST/.$name.new" "$DEST/$name"
}

edge_running() {
    [[ "$("$DOCKER" container inspect -f '{{.State.Running}}' "$EDGE_CONTAINER" 2>/dev/null || true)" == "true" ]]
}

# Back to the previous active version after a failure; the new version is discarded.
rollback() {
    local reason="$1"
    if [[ -n "$old_target" ]]; then
        switch_link current "$old_target" best-effort
        if edge_running; then "$DOCKER" exec "$EDGE_CONTAINER" nginx -s reload >/dev/null 2>&1 || true; fi
        log "rolled back to ${old_target#versions/}"
    else
        rm -f -- "$DEST/current"
        log "no previous version; current removed"
    fi
    rm -rf -- "${DEST:?}/versions/$id"
    fail "$reason; the previous pair stays active"
}

# ------------------------------------------------------------ 2. atomic switch
switch_link current "versions/$id"

# ------------------------------------------------------------ 3. verify in nginx, roll back on failure
if edge_running; then
    "$DOCKER" exec "$EDGE_CONTAINER" nginx -t -q >/dev/null 2>&1 || rollback "nginx -t failed with version $id"
    "$DOCKER" exec "$EDGE_CONTAINER" nginx -s reload >/dev/null 2>&1 || rollback "nginx reload failed with version $id"
    log "reloaded $EDGE_CONTAINER"
else
    log "$EDGE_CONTAINER is not running; it will read the active pair on start"
fi

# ------------------------------------------------------------ 4. keep the previous version, prune the rest
if [[ -n "$old_target" ]]; then
    switch_link previous "$old_target" best-effort
fi
keep_previous="$(readlink "$DEST/previous" 2>/dev/null || true)"
for dir in "$DEST"/versions/*/; do
    dir="${dir%/}"
    rel="versions/${dir##*/}"
    [[ "$rel" == "versions/$id" || "$rel" == "$keep_previous" ]] && continue
    rm -rf -- "$dir"
done

log "active version $id: $(openssl x509 -noout -subject -enddate -in "$DEST/current/fullchain.pem" | tr '\n' ' ')sha256=$fingerprint"
