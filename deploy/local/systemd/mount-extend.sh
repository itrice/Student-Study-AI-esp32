#!/bin/sh
# Mount the Windows share \\192.168.1.66\Extend at /mnt/extend.
#
# WSL2 cannot mount the SMB share directly: mount -t cifs needs the account
# password and nothing stores it here. What works is the Windows side's cached
# credentials: map the share to a drive letter with net.exe, then mount that
# letter into WSL with drvfs. The mapping lives as long as the Windows user
# session, so this script recreates it on every boot.
#
# Started by mnt-extend.service, which runs before docker.service: if Docker
# starts first it creates /mnt/extend as a plain directory and the container's
# logs-shared volume silently points at that empty directory instead of the
# share.
#
# Install:
#   sudo install -m 0755 deploy/local/systemd/mount-extend.sh /usr/local/sbin/
#   sudo install -m 0644 deploy/local/systemd/mnt-extend.service /etc/systemd/system/
#   sudo systemctl daemon-reload && sudo systemctl enable --now mnt-extend.service
set -u

SHARE='\\192.168.1.66\Extend'
LETTER='Z:'
TARGET='/mnt/extend'
NET='/mnt/c/Windows/System32/net.exe'

log() {
    echo "mount-extend: $*"
}

if mountpoint -q "$TARGET"; then
    log "$TARGET is already mounted"
    exit 0
fi

if [ ! -x "$NET" ]; then
    log "$NET not available (Windows interop down?)"
    exit 1
fi

mkdir -p "$TARGET"

# Mapping an already-mapped drive returns error 2; either state is fine.
"$NET" use "$LETTER" "$SHARE" /persistent:no >/dev/null 2>&1 || true

# The mapping can take a moment to become visible from WSL.
attempt=0
while [ "$attempt" -lt 30 ]; do
    if mount -t drvfs "$LETTER" "$TARGET" 2>/dev/null; then
        if [ -d "$TARGET/WorkingExtend" ]; then
            log "mounted $SHARE at $TARGET"
            exit 0
        fi
        # Mounted but the share content is not there: retry from a clean slate.
        umount "$TARGET" 2>/dev/null || true
    fi
    attempt=$((attempt + 1))
    sleep 2
done

log "could not mount $SHARE (is the Windows session logged in?)"
exit 1
