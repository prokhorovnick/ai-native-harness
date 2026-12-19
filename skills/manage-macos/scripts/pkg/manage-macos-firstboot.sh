#!/bin/bash
PATH="/usr/bin:/bin:/usr/sbin:/sbin:/usr/libexec"
LOG=/var/log/manage-macos-firstboot.log
mkdir -p /var/log 2>/dev/null
exec >> "$LOG" 2>&1
echo "=== manage-macos firstboot start $(date '+%Y-%m-%d %H:%M:%S %Z') ==="

decode_kcpassword() {
  local key=(125 137 82 35 210 188 221 234 163 185 31)
  local out="" i=0 b k val ch
  for b in $(/usr/bin/od -A n -t u1 -v "$1" 2>/dev/null); do
    k=${key[$((i % 11))]}
    val=$(( b ^ k ))
    i=$((i+1))
    [ "$val" -eq 0 ] && break
    printf -v ch "\\$(printf '%03o' "$val")"
    out="${out}${ch}"
  done
  printf '%s' "$out"
}

# 1) password: set ShadowHashData if missing
if /usr/bin/dscl . -read /Users/tester ShadowHashData >/dev/null 2>&1; then
  echo "password: ShadowHashData already present"
else
  if [ -f /etc/kcpassword ]; then
    PASS=$(decode_kcpassword /etc/kcpassword)
    if [ -n "$PASS" ]; then
      /usr/bin/dscl . -passwd /Users/tester "$PASS" >/dev/null 2>&1
      RC=$?
      echo "password: dscl . -passwd rc=$RC"
    else
      echo "password: decode failed"
    fi
    unset PASS
  else
    echo "password: /etc/kcpassword missing"
  fi
fi

# 2) SSH / Remote Login
/bin/launchctl enable system/com.openssh.sshd >/dev/null 2>&1
echo "ssh: launchctl enable rc=$?"
/usr/sbin/systemsetup -setremotelogin on >/dev/null 2>&1
RC_SS=${?}
echo "ssh: systemsetup -setremotelogin on rc=$RC_SS"
if [ "$RC_SS" -ne 0 ]; then
  /usr/bin/defaults write /var/db/com.apple.xpc.launchd/disabled com.openssh.sshd -bool false >/dev/null 2>&1
  echo "ssh: defaults disabled.plist false rc=$?"
  /bin/launchctl enable system/com.openssh.sshd >/dev/null 2>&1
  /bin/launchctl bootstrap system /System/Library/LaunchDaemons/ssh.plist >/dev/null 2>&1
  echo "ssh: launchctl bootstrap ssh.plist rc=$?"
fi

# 3) Screen Sharing
KS="/System/Library/CoreServices/RemoteManagement/ARDAgent.app/Contents/Resources/kickstart"
if [ -x "$KS" ]; then
  "$KS" -configure -allowAccessFor -allUsers -privs -all -access -on -restart -agent >/dev/null 2>&1
  echo "screensharing: kickstart rc=$?"
else
  echo "screensharing: kickstart not found"
fi

# 4) verify state (do not print secrets)
echo "verify: sshd_loaded=$(/bin/launchctl print system/com.openssh.sshd >/dev/null 2>&1 && echo yes || echo no)"
echo "verify: shadow=$(/usr/bin/dscl . -read /Users/tester ShadowHashData >/dev/null 2>&1 && echo yes || echo no)"
echo "=== manage-macos firstboot done $(date '+%Y-%m-%d %H:%M:%S %Z') ==="
exit 0
