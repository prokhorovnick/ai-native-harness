# Кейс 8: добавить Node.js в сборку OpenChamber и удалить (meta)

Дата: 2026-12-24. Запрос: добавить в сборку openchamber node.js, а потом удалить из сборки (работа meta).

## Статус: выполнен (с оговоркой по базовому образу)

Рабочий офис не трогался. Проверка выполнена на отдельном стенде `aidi-vm-linux` (Debian 13, 2 vCPU/2 ГБ/40 ГБ): установлен Docker 26.1.5 (`docker.io`, `docker-cli`, `docker-buildx`), склонирован `ai-native-deploy` (`db460eb`), использован закреплённый в `platform/versions.env` образ `ghcr.io/openchamber/openchamber:2.11.2@sha256:42290904a891bc77aaaaea84097f9b56247c9f6694aad2f5b5f77eca8b04c91a`.

## Ход проверки

1. **Добавление Node.js.** В `platform/office/Dockerfile` добавлен временный слой: скачивание официального Node.js v22.24.0 в `/opt/case8-node` и `ENV PATH=/opt/case8-node/bin:...` (6 строк, `git diff`: `platform/office/Dockerfile | 6 ++++++`). Образ `aidi-office:case8-added` собран (`docker build` с build-args из `platform/versions.env`).
   - Проверка внутри контейнера: `node_path=/opt/case8-node/bin/node`, `node --version` → **`v22.24.0`**, `npm --version` → `10.9.9`, `/opt/case8-node` присутствует.
   - `image_id=sha256:a748ab3e08e1527c7e5d72ac0dcdc796da8812281f96731d851a700568637810`, размер 2 912 664 634 байта.
2. **Удаление Node.js из сборки.** Dockerfile возвращён к исходному виду (`cp /tmp/Dockerfile.case8.orig platform/office/Dockerfile`, `git diff` пуст); образ `aidi-office:case8-removed` пересобран той же командой.
   - Проверка внутри контейнера: `/opt/case8-node` — **missing**, `/usr/bin/node` — missing; `node_path=/usr/local/bin/node`, `node --version` → **`v26.15.1`**.
   - `image_id=sha256:76ef4c6657f0d4cc8e71fab673f0aa50653ccf8276f1cfc6f1e2c971b141def2`, размер 2 716 452 169 байт.

Доказательство: [`state/case8-build.json`](state/case8-build.json).

## Важная оговорка

Базовый образ OpenChamber `2.11.2` **уже содержит Node.js v26.15.1** в `/usr/local/bin/node` (проверено до изменения Dockerfile: `which -a node` → `/usr/local/bin/node`, `node --version` → `v26.15.1`, `dpkg -l | grep node` → пакета нет). Поэтому после удаления добавленного слоя команда `node` не исчезает, а возвращается к базовой версии `v26.15.1`; добавленный Node v22.24.0 и каталог `/opt/case8-node` удалены. Утверждать «node отсутствует» было бы неверно: это ограничение базового образа, а не ошибка сборки. Если требуется именно отсутствие Node в готовом образе, нужно отдельное решение об изменении базового образа (удаление `/usr/local/bin/node` из OpenChamber нарушит его штатный состав) — без такого решения не делалось.

## Стоимость

Работа на существующем стенде `aidi-vm-linux` (CloudCore `skyhost.vds-2`, 2 vCPU/2 ГБ/40 ГБ); новых платных ресурсов не создавалось. Стенд после работ выключается обратно (`SHUTOFF`, не удаляется).
