#!/bin/bash
# Installs manage-macos guest files on the macOS test VM. Run from the unpacked guest/ directory as root.
# Idempotent: the LaunchDaemon is reloaded, state files are kept.
set -euo pipefail
cd "$(dirname "$0")"

# На macOS из /usr/local может существовать только sbin: каталоги создаются явно.
install -d -m 755 /usr/local/bin /usr/local/sbin
install -d -m 755 "/Library/Application Support/manage-macos"
install -m 644 etc-manage-macos-idle-shutdown.json "/Library/Application Support/manage-macos/idle-shutdown.json"

install -m 755 manage-macos-idle-shutdown.sh /usr/local/sbin/manage-macos-idle-shutdown.sh
install -m 755 manage-macos-run /usr/local/bin/manage-macos-run

install -m 644 com.manage-macos.idle-shutdown.plist /Library/LaunchDaemons/com.manage-macos.idle-shutdown.plist
chown root:wheel /Library/LaunchDaemons/com.manage-macos.idle-shutdown.plist
install -m 440 sudoers-manage-macos /etc/sudoers.d/manage-macos

mkdir -p /var/tmp/manage-macos/active
chmod 1777 /var/tmp/manage-macos /var/tmp/manage-macos/active
# The keepalive file is touched by the bridge (tester) and by runner hooks (ci).
if [ ! -f /var/tmp/manage-macos/keepalive ]; then
    : > /var/tmp/manage-macos/keepalive
fi
chmod 666 /var/tmp/manage-macos/keepalive
if [ ! -f /var/tmp/manage-macos/last-activity ]; then
    date +%s > /var/tmp/manage-macos/last-activity
fi

launchctl bootout system/com.manage-macos.idle-shutdown 2>/dev/null || true
launchctl bootstrap system /Library/LaunchDaemons/com.manage-macos.idle-shutdown.plist
launchctl enable system/com.manage-macos.idle-shutdown
sleep 2
echo "manage-macos guest installed: $(launchctl print system/com.manage-macos.idle-shutdown 2>/dev/null | grep -m1 'state = ' || echo 'state unknown')"
