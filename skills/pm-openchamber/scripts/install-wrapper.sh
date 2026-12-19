#!/bin/sh
# Установка обёртки office-secret из репозитория харнесса (запасной вариант этапа 13.7).
#
# Копирует исходник обёртки в целевой файл с правами 0700, печатает права и владельца
# установленного файла, печатает sha256 исходника и установленной копии и сверяет их
# побайтно. Код 0 — установлено и сверено; любой ненулевой код — не установлено или не совпало.
#
# Пути фиксированы, аргументы не принимаются, секретов и их значений в скрипте нет.
set -eu

SRC=/data/projects/ai-native-harness/skills/pm-openchamber/scripts/office-secret.mjs
DST=/home/openchamber/.local/share/office-secrets/office-secret

/usr/bin/install -m 0700 "$SRC" "$DST"
/usr/bin/stat -c '%a %U %n' "$DST"
/usr/bin/sha256sum "$SRC" "$DST"
/usr/bin/cmp -s "$SRC" "$DST"
