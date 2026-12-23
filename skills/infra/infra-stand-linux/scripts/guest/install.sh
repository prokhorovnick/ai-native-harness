#!/bin/bash
# Installs manage-linux guest files. Run from unpacked guest/ directory as root.
set -euo pipefail
cd "$(dirname "$0")"

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq \
  xvfb openbox xdotool maim imagemagick wmctrl xclip x11-utils x11-xserver-utils \
  xprintidle dbus-x11 at-spi2-core libgl1-mesa-dri mesa-utils \
  fonts-dejavu-core fonts-liberation xfonts-base xterm zenity

install -d -m 755 /etc/manage-linux
install -m 644 etc-manage-linux-idle-shutdown.json /etc/manage-linux/idle-shutdown.json

install -m 755 manage-linux-idle-shutdown.sh /usr/local/sbin/manage-linux-idle-shutdown.sh
install -m 755 manage-linux-run /usr/local/bin/manage-linux-run
install -m 755 manage-linux-x /usr/local/bin/manage-linux-x
install -m 755 manage-linux-session.sh /usr/local/bin/manage-linux-session.sh

install -m 644 manage-linux-idle-shutdown.service /etc/systemd/system/manage-linux-idle-shutdown.service
install -m 644 manage-linux-idle-shutdown.timer /etc/systemd/system/manage-linux-idle-shutdown.timer
install -m 644 manage-linux.tmpfiles.conf /etc/tmpfiles.d/manage-linux.conf
install -m 440 sudoers-manage-linux /etc/sudoers.d/manage-linux
visudo -cf /etc/sudoers.d/manage-linux >/dev/null

mkdir -p /home/tester/work /home/tester/.config/systemd/user /home/tester/.manage-linux
chown -R tester:tester /home/tester/.config /home/tester/work /home/tester/.manage-linux
install -o tester -g tester -m 644 manage-linux-session.service /home/tester/.config/systemd/user/manage-linux-session.service
chown tester:tester /home/tester/work /home/tester/.manage-linux /home/tester/.config/systemd/user/manage-linux-session.service

systemd-tmpfiles --create /etc/tmpfiles.d/manage-linux.conf || true

# SSH: key-only access.
cat > /etc/ssh/sshd_config.d/manage-linux.conf <<'EOF'
PasswordAuthentication no
KbdInteractiveAuthentication no
PubkeyAuthentication yes
PermitRootLogin no
EOF
systemctl reload ssh 2>/dev/null || systemctl reload sshd 2>/dev/null || true

# User session: linger + X session service.
loginctl enable-linger tester
su -s /bin/bash tester -c 'XDG_RUNTIME_DIR=/run/user/$(id -u) systemctl --user daemon-reload && XDG_RUNTIME_DIR=/run/user/$(id -u) systemctl --user enable --now manage-linux-session.service' || \
  runuser -u tester -- env XDG_RUNTIME_DIR=/run/user/1000 systemctl --user enable --now manage-linux-session.service

systemctl daemon-reload
systemctl enable --now manage-linux-idle-shutdown.timer
# Start with a fresh activity timestamp only if the state file does not exist yet.
if [ ! -f /run/manage-linux/last-activity ]; then
    date +%s > /run/manage-linux/last-activity
fi
echo "manage-linux guest installed"
