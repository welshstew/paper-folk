#!/bin/sh
# Nightly encrypted backup of Paper Folk's data with restic. Runs inside the
# restic/restic container (see compose.yml); /data is mounted read-only.
#
# Keeps 7 daily, 4 weekly and 12 monthly snapshots. Skips the cache (it is
# rebuilt from the photos) and exports (they can be made again).
set -u

BACKUP_AT="${BACKUP_AT:-03:30}"

log() { echo "$(date '+%Y-%m-%d %H:%M:%S') $*"; }

run_backup() {
    log "Backup starting"
    if ! restic cat config >/dev/null 2>&1; then
        log "No repository yet: creating it"
        restic init || { log "Could not create the repository. Check RESTIC_REPOSITORY and the keys."; return 1; }
    fi
    restic backup /data/config \
        --exclude /data/config/cache \
        --exclude '/data/config/users/*/cache' \
        --tag paper-folk --host paper-folk \
    && restic forget --tag paper-folk --host paper-folk \
        --keep-daily 7 --keep-weekly 4 --keep-monthly 12 --prune \
    && log "Backup done" \
    || { log "Backup FAILED"; return 1; }
}

seconds_until() {   # seconds from now until the next HH:MM
    now=$(date +%s)
    target=$(date -d "$(date +%Y-%m-%d) $1" +%s 2>/dev/null) || target=$now
    [ "$target" -le "$now" ] && target=$((target + 86400))
    echo $((target - now))
}

case "${1:-}" in
    now) run_backup; exit $? ;;   # docker compose exec backup sh /backup.sh now
esac

log "Backups run every day at $BACKUP_AT ($TZ)"
while true; do
    sleep "$(seconds_until "$BACKUP_AT")"
    run_backup
    sleep 60
done
