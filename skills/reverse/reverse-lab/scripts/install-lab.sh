#!/usr/bin/env bash
# Установка и самопроверка исследовательской лаборатории на Debian.
# Идемпотентно: повторный запуск устанавливает только недостающее и не трогает
# материалы исследования в каталоге исследования.
#
# Использование:
#   sudo bash install-lab.sh install   # установка инструментария
#   bash install-lab.sh check          # самопроверка, вывод JSON, код 0 — готова
#
# Версии закреплены: REA 7.2.0 требует Node ^22.23.4 || ^24.22.1 || >=26.12.1,
# Ghidra линии 12.2 и 64-разрядный JDK 25 или новее.
set -uo pipefail

MODE="${1:-check}"
REA_VERSION="7.2.0"
GHIDRA_LINE="12.2"
GHIDRA_DIR="/opt/manage-re-lab/ghidra"
JDK_DIR="/opt/manage-re-lab/jdk"
NODE_DIR="/opt/manage-re-lab/node"
LAB_DIR="/opt/manage-re-lab"
RESEARCH_ROOT="${LAB_DIR}/research"
CHECKPOINT_DIR="${RESEARCH_ROOT}/checkpoints/ghidra"
STAMPS="${LAB_DIR}/stamps"
LOG="${LAB_DIR}/install.log"
RESEARCH_USER="researcher"
RESEARCH_HOME=""
export JAVA_HOME="${JDK_DIR}"
export PATH="${NODE_DIR}/bin:${JDK_DIR}/bin:${PATH}"
PACKAGES=(ca-certificates curl gnupg unzip xz-utils jq file binutils bsdextrautils python3 python3-venv
  p7zip-full cabextract innoextract xvfb x11-utils xdotool imagemagick git rsync less procps)

log() { mkdir -p "${LAB_DIR}"; printf '%s %s\n' "$(date -u +%FT%TZ)" "$*" | tee -a "${LOG}" >&2; }
have() { command -v "$1" >/dev/null 2>&1; }
stamp_ok() { [ -f "${STAMPS}/$1" ]; }
stamp() { mkdir -p "${STAMPS}"; touch "${STAMPS}/$1"; }

install_packages() {
  stamp_ok packages && return 0
  log "apt: обновление списков и установка пакетов"
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq || return 1
  apt-get install -y -qq --no-install-recommends "${PACKAGES[@]}" || return 1
  stamp packages
}

java_major() {
  have java || return 1
  java -version 2>&1 | sed -n '1s/.*version "\([0-9]*\).*/\1/p'
}

install_jdk() {
  [ "$(java_major 2>/dev/null || echo 0)" -ge 25 ] 2>/dev/null && { stamp jdk; return 0; }
  stamp_ok jdk && [ -x "${JDK_DIR}/bin/java" ] && return 0
  log "JDK 25: пробую пакет openjdk-25-jdk-headless"
  export DEBIAN_FRONTEND=noninteractive
  if apt-get install -y -qq --no-install-recommends openjdk-25-jdk-headless; then
    local home
    home="$(dirname "$(dirname "$(readlink -f "$(command -v java)")")")"
    ln -sfn "${home}" "${JDK_DIR}"
  else
    log "JDK 25: пакета нет, скачиваю Temurin из релизов на GitHub"
    local archive url
    url="$(curl -fsSL "https://api.github.com/repos/adoptium/temurin25-binaries/releases/latest" \
      | jq -r '[.assets[] | select(.name | test("OpenJDK25U-jdk_x64_linux_hotspot_.*\\.tar\\.gz$")) | .browser_download_url][0] // empty')"
    [ -n "${url}" ] || { log "JDK 25: архив не найден"; return 1; }
    archive="$(mktemp --suffix=.tar.gz)"
    curl -fsSL -o "${archive}" "${url}" || return 1
    rm -rf "${JDK_DIR}" && mkdir -p "${JDK_DIR}"
    tar -xzf "${archive}" -C "${JDK_DIR}" --strip-components=1 || return 1
    rm -f "${archive}"
  fi
  update-alternatives --install /usr/local/bin/java java "${JDK_DIR}/bin/java" 2000 >/dev/null 2>&1 || true
  [ "$(java_major 2>/dev/null || echo 0)" -ge 25 ] || return 1
  stamp jdk
}

node_version() { have node && node -v | sed 's/^v//'; }

node_supported() {
  local v="${1:-0}" major minor patch
  IFS=. read -r major minor patch <<<"${v}"
  [ "${major:-0}" -eq 22 ] && [ "${minor:-0}" -ge 23 ] && [ "${patch:-0}" -ge 4 ] && return 0
  [ "${major:-0}" -eq 24 ] && [ "${minor:-0}" -ge 22 ] && [ "${patch:-0}" -ge 1 ] && return 0
  [ "${major:-0}" -ge 26 ] && [ "${minor:-0}" -ge 12 ] && return 0
  [ "${major:-0}" -gt 26 ] && return 0
  return 1
}

install_node() {
  local current
  current="$(node_version 2>/dev/null || echo 0)"
  if node_supported "${current}"; then stamp node; return 0; fi
  log "Node.js: текущая версия ${current} не подходит, скачиваю подходящую"
  local line name archive
  for line in latest-v24.x latest-v26.x; do
    name="$(curl -fsSL "https://nodejs.org/dist/${line}/" | grep -o 'node-v[0-9][0-9.]*-linux-x64\.tar\.xz' | head -1 || true)"
    [ -n "${name}" ] || continue
    node_supported "$(printf '%s' "${name}" | sed 's/^node-v//; s/-linux.*//')" || continue
    archive="$(mktemp --suffix=.tar.xz)"
    curl -fsSL -o "${archive}" "https://nodejs.org/dist/${line}/${name}" || return 1
    rm -rf "${NODE_DIR}" && mkdir -p "${NODE_DIR}"
    tar -xJf "${archive}" -C "${NODE_DIR}" --strip-components=1 || return 1
    rm -f "${archive}"
    for tool in node npm npx; do ln -sfn "${NODE_DIR}/bin/${tool}" "/usr/local/bin/${tool}"; done
    node_supported "$(node_version)" || return 1
    stamp node
    return 0
  done
  return 1
}

ghidra_version() {
  [ -f "${GHIDRA_DIR}/Ghidra/application.properties" ] || return 1
  sed -n 's/^application.version=//p' "${GHIDRA_DIR}/Ghidra/application.properties"
}

install_ghidra() {
  local current
  current="$(ghidra_version 2>/dev/null || echo)"
  case "${current}" in "${GHIDRA_LINE}"|"${GHIDRA_LINE}".*) stamp ghidra; return 0 ;; esac
  log "Ghidra: скачиваю релиз линии ${GHIDRA_LINE}"
  local url
  url="$(curl -fsSL "https://api.github.com/repos/NationalSecurityAgency/ghidra/releases?per_page=15" \
    | jq -r --arg line "ghidra_${GHIDRA_LINE}_PUBLIC_" '[.[].assets[]? | select(.name | startswith($line)) | .browser_download_url][0] // empty')"
  [ -n "${url}" ] || { log "Ghidra ${GHIDRA_LINE}: релиз не найден"; return 1; }
  local archive work unpacked
  archive="$(mktemp --suffix=.zip)"
  work="$(mktemp -d)"
  curl -fsSL -o "${archive}" "${url}" || return 1
  rm -rf "${GHIDRA_DIR}" && mkdir -p "${GHIDRA_DIR}"
  unzip -q "${archive}" -d "${work}" || return 1
  unpacked="$(find "${work}" -mindepth 1 -maxdepth 1 -type d | head -1)"
  cp -a "${unpacked}/." "${GHIDRA_DIR}/" || return 1
  rm -rf "${work}" "${archive}"
  [ -x "${GHIDRA_DIR}/support/analyzeHeadless" ] || return 1
  case "$(ghidra_version)" in "${GHIDRA_LINE}"|"${GHIDRA_LINE}".*) ;; *) return 1 ;; esac
  stamp ghidra
}

install_rea() {
  have rea && [ "$(rea --version 2>/dev/null | grep -o '[0-9][0-9.]*' | head -1)" = "${REA_VERSION}" ] && { stamp rea; return 0; }
  log "REA: установка rea-agents@${REA_VERSION}"
  npm install -g "rea-agents@${REA_VERSION}" || return 1
  ln -sfn "${NODE_DIR}/bin/rea" /usr/local/bin/rea 2>/dev/null || true
  have rea || return 1
  stamp rea
}

configure_rea() {
  as_researcher rea config --set "GHIDRA_INSTALL_DIR=${GHIDRA_DIR}" >/dev/null 2>&1 || return 1
  stamp config
}

# Команда от непривилегированного пользователя исследования: анализ не выполняется от root.
as_researcher() {
  runuser -u "${RESEARCH_USER}" -- env HOME="${RESEARCH_HOME}" PATH="${NODE_DIR}/bin:${JDK_DIR}/bin:${PATH}" \
    JAVA_HOME="${JDK_DIR}" REA_GHIDRA_CHECKPOINT_DIR="${CHECKPOINT_DIR}" "$@"
}

prepare_dirs() {
  id -u "${RESEARCH_USER}" >/dev/null 2>&1 || useradd -m -s /bin/bash "${RESEARCH_USER}"
  RESEARCH_HOME="$(getent passwd "${RESEARCH_USER}" | cut -d: -f6)"
  install -d -m 0755 "${LAB_DIR}" "${STAMPS}"
  install -d -o "${RESEARCH_USER}" -g "${RESEARCH_USER}" -m 0750 "${RESEARCH_ROOT}"
  for dir in original workspace projects checkpoints/ghidra evidence captures fixtures sessions registry exports logs tmp; do
    install -d -o "${RESEARCH_USER}" -g "${RESEARCH_USER}" -m 0750 "${RESEARCH_ROOT}/${dir}"
  done
  stamp dirs
}

check() {
  local missing=() node java ghidra rea doctor probe disk mem
  node="$(node_version 2>/dev/null || echo)"
  java="$(java_major 2>/dev/null || echo)"
  ghidra="$(ghidra_version 2>/dev/null || echo)"
  rea="$(have rea && rea --version 2>/dev/null | head -1 || echo)"
  doctor="skipped"
  [ -n "${node}" ] && node_supported "${node}" || missing+=("node")
  [ -n "${java}" ] && [ "${java}" -ge 25 ] || missing+=("java")
  [ -n "${ghidra}" ] || missing+=("ghidra")
  [ -n "${rea}" ] || missing+=("rea")
  if [ -n "${rea}" ] && [ -n "${ghidra}" ]; then
    if as_researcher rea doctor --provider ghidra >/dev/null 2>&1; then
      doctor="ok"
    else
      doctor="failed"
      missing+=("rea-doctor")
    fi
  fi
  probe="skipped"
  if [ -n "${rea}" ]; then
    if [ -z "${RESEARCH_HOME}" ] && id -u "${RESEARCH_USER}" >/dev/null 2>&1; then
      RESEARCH_HOME="$(getent passwd "${RESEARCH_USER}" | cut -d: -f6)"
    fi
    install -d -o "${RESEARCH_USER}" -g "${RESEARCH_USER}" -m 0750 "${RESEARCH_ROOT}/tmp"
    cp -f /bin/true "${RESEARCH_ROOT}/tmp/rea-probe.elf" 2>/dev/null
    chown "${RESEARCH_USER}:${RESEARCH_USER}" "${RESEARCH_ROOT}/tmp/rea-probe.elf" 2>/dev/null
    if [ -n "${RESEARCH_HOME}" ] && as_researcher timeout 600 rea inspect-artifact "${RESEARCH_ROOT}/tmp/rea-probe.elf" 2>/dev/null | head -c 4000 | grep -q "sha256"; then
      probe="ok"
    else
      probe="failed"
      missing+=("rea-probe")
    fi
  fi
  disk="$(df -BG --output=avail "${RESEARCH_ROOT}" 2>/dev/null | tail -1 | tr -dc '0-9')"
  mem="$(awk '/MemTotal/ {printf "%d", $2/1048576}' /proc/meminfo)"
  [ -d "${RESEARCH_ROOT}" ] || missing+=("research-root")
  [ -d "${CHECKPOINT_DIR}" ] || missing+=("checkpoint-dir")
  local ok="false"
  [ "${#missing[@]}" -eq 0 ] && ok="true"
  printf '{"ok":%s,"missing":%s,"node":"%s","java":"%s","ghidra":"%s","rea":"%s","rea_doctor":"%s","rea_probe":"%s","disk_free_gb":"%s","mem_gb":"%s","checkpoint_dir":"%s","research_root":"%s"}\n' \
    "${ok}" "$(printf '"%s",' "${missing[@]:-}" | sed 's/,$//; s/^""$//; s/^/[/; s/$/]/')" \
    "${node}" "${java}" "${ghidra}" "${rea}" "${doctor}" "${probe}" "${disk:-0}" "${mem:-0}" "${CHECKPOINT_DIR}" "${RESEARCH_ROOT}"
  [ "${ok}" = "true" ]
}

case "${MODE}" in
  install)
    prepare_dirs || exit 1
    install_packages || exit 1
    install_jdk || exit 1
    install_node || exit 1
    install_ghidra || exit 1
    install_rea || exit 1
    configure_rea || exit 1
    log "установка завершена"
    check || exit 4
    ;;
  check)
    check
    ;;
  *)
    echo "режим: install | check" >&2
    exit 2
    ;;
esac
