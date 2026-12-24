# Вычеркнутые факты

Сюда попадают факты прежних инструкций, которые сознательно не перенесены. Каждый факт указан дословно, чтобы сверка `tests/facts_inventory.py` считала его вычеркнутым, а не потерянным. Причина обязательна.

## office-process (прежний manage-workflows)

- `references/pdlc.puml` — PlantUML-диаграмма больше не источник правды: процесс описан таблицами и правилами переходов.
- `references/tweak_methodology.puml` — то же.
- `references/tweak_server.puml` — то же.
- `references/other.puml` — то же.
- `plantuml -tsvg references/<процесс>.puml` — рендер диаграмм как обязательный шаг процесса не используется.
- `check_harness.py` — проверка состава и прав описана в `methodologist-harness-guard`.

## office-secrets (прежний manage-openchamber)

- `parameters.html` — раздел «Файловые инструменты» относится к возможностям среды, а не к доступам.
- `skills/manage-openchamber/scripts/office-key.mjs` — путь заменён на `skills/office/office-secrets/scripts/office-key.mjs`.

## office-plans (прежний manage-plans)

- `/plans/1797954381044-plan.md` — пример пути плана из тест-кейса; путь зависит от проекта и времени.
- `/tmp/opencode/plan-tick-check.txt` — временный файл проверки из тест-кейса.

## office-knowledge (прежний manage-knowledge)

- `openrc.sh` — профиль OpenStack перенесён в `infra-cloudcore`.

## infra-cloudcore (прежний manage-cloudcore)

- `manage-macos/references/console.md` — справочник консоли перенесён в `infra-stand/references/console.md`.
- `manage-macos/scripts/console/console.mjs` — путь драйвера: `infra-stand-macos/scripts/console/console.mjs`.

## infra-serverspace (прежний manage-serverspace)

- `GET /api/v1/servers/{server_id}` — тот же эндпоинт записан как `/api/v1/servers/{id}`.
- `DELETE /api/v1/ssh-keys/{id}` — тот же эндпоинт записан как `/api/v1/ssh-keys/{ssh_key_id}`.
- `sh -c` — канонический вызов через внутреннюю оболочку заменён скриптом `ss.py`.
- `skills/manage-openchamber/scripts/project-office-key.mjs` — механика проектных секретов описана в `office-secrets`.

## infra-domains (прежний manage-timeweb-domains)

- `opencode.db` — запрет чтения хранилищ относится к `office-secrets`.

## infra-llm-proxy (прежний manage-llm-proxy)

- `GET /api/v1/servers` — вызовы переведены на `ss.py`; эндпоинты — `infra-serverspace/references/api.md`.
- `GET /api/v1/servers/{id}` — то же.
- `GET /api/v1/servers/{server_id}` — то же.
- `DELETE /api/v1/servers/{id}` — то же.
- `DELETE /api/v1/servers/` — то же.
- `GET /api/v1/tasks/{task_id}` — то же.
- `POST /api/v1/ssh-keys` — то же.
- `ssh_key_ids` — поле заменено параметром `--ssh-key-id` скрипта.
- `dig +short @dns.google` — команда приведена с именем домена.
- `ssh 'cat > файл' < локальный_файл` — приём описан в `infra-serverspace/references/api.md`.
- `skills/manage-openchamber/scripts/project-office-key.mjs` — механика проектных секретов описана в `office-secrets`.
- `opencode.db` — запрет чтения хранилищ относится к `office-secrets`.

## infra-stand-linux, infra-stand-windows, infra-stand-macos

- `ci-keepalive-start.sh` — перенесено в `infra-stand/references/runner.md`.
- `ci-keepalive-stop.sh` — перенесено в `infra-stand/references/runner.md`.
- `config.yaml` — конфигурация раннера описана в `infra-stand/references/runner.md`.
- `gitea-runner` — версия и каталог раннера описаны в `infra-stand/references/runner.md`.
- `etc/systemd/system/gitea-runner.service` — путь службы описан в `infra-stand/references/runner.md`.
- `Library/LaunchDaemons/org.gitea.runner.ci-macos.plist` — путь LaunchDaemon описан в `infra-stand/references/runner.md`.
- `home/openchamber/.local/share/manage-linux/bridge/server.mjs` — пример с домашним каталогом офиса заменён на `~/.local/share/manage-linux/bridge/`.
- `node /home/openchamber/.local/share/manage-linux/bridge/server.mjs` — то же.
- `home/openchamber/.local/share/manage-windows/bridge/server.mjs` — пример заменён на `~/.local/share/manage-windows/bridge/`.
- `home/openchamber/.local/share/manage-macos/bridge/server.mjs` — пример заменён на `~/.local/share/manage-macos/bridge/`.
- `manage-macos/references/console.md` — справочник консоли перенесён в `infra-stand/references/console.md`.
- `manage-macos/scripts/console/console.mjs` — путь драйвера: `infra-stand-macos/scripts/console/console.mjs`.

## infra-build-android, infra-build-ios

- `skills/manage-linux/references/build-env.md` — путь переименован: `skills/infra/infra-stand-linux/references/build-env.md`.
- `skills/manage-macos/references/build-env.md` — путь переименован: `skills/infra/infra-stand-macos/references/build-env.md`.
- `skills/manage-ios/references/build-env.md` — путь переименован: `skills/infra/infra-build-ios/references/build-env.md`.
- `manage-macos/references/from-scratch.md` — путь переименован: `infra-stand-macos/references/from-scratch.md`.

## methodologist-skill-creator

- `skills/methodologist-skill-creator/scripts/run_task.py` — путь записан относительно каталога скилла: `scripts/run_task.py`.
- `skills/methodologist-skill-creator/scripts/run_eval.py` — то же.
- `skills/methodologist-skill-creator/scripts/run_loop.py` — то же.
- `skills/methodologist-skill-creator/scripts/quick_validate.py` — то же.
- `skills/methodologist-skill-creator/scripts/aggregate_benchmark.py` — то же.
- `skills/methodologist-skill-creator/eval-viewer/generate_review.py` — путь записан как `eval-viewer/generate_review.py`.
- `python3 skills/methodologist-skill-creator/scripts/quick_validate.py skills/<скилл>` — проверку формата выполняет `check_skills.py`.
- `evals/trigger-set.json` — наборы триггеров перенесены в `tests/skills/<id>/trigger-set.json`.
- `iteration-1/benchmark.json` — сводка теперь в отчётах волн в `docs/processes/`.
- `iteration-1/review.html` — страница просмотра генерируется `eval-viewer/generate_review.py`.
- `bash -c` — запуск скриптов только как `python3 <путь> <аргументы>`.

## methodologist-harness-guard

- `skills/methodologist-harness-guard/scripts/check_harness.py` — путь переименован: `skills/methodologist/methodologist-harness-guard/scripts/check_harness.py`.
- `benchmark.json` — сводка теперь в отчётах волн в `docs/processes/`.
- `benchmark.md` — то же.
- `bash -c` — запуск скриптов только как `python3 <путь>`.

## Рефакторинг переносимости W1 (2026-12-24)

Факты прежних инструкций, убранные из поставки вместе с проектными данными. Причина у каждого факта обязательна.

- `infra-llm-proxy`: `GET /api/v2/domains/prokhorovnick.ru/dns-records` — домен или адрес конкретного развёртывания: перенесён в профиль проекта и знание; скилл хранит только метод.
- `infra-llm-proxy`: `POST /api/v1/domains/prokhorovnick.ru/dns-records` — домен или адрес конкретного развёртывания: перенесён в профиль проекта и знание; скилл хранит только метод.
- `infra-llm-proxy`: `POST /api/v1/servers` — эндпоинт и база API описаны в `infra-serverspace/references/api.md`; скилл LLM-прокси не дублирует справочник API.
- `infra-llm-proxy`: `POST /api/v1/servers/price` — эндпоинт и база API описаны в `infra-serverspace/references/api.md`; скилл LLM-прокси не дублирует справочник API.
- `infra-llm-proxy`: `certbot certonly --webroot -w /var/www/html -d claude.prokhorovnick.ru -d openai.prokhorovnick.ru -d googleai.prokhorovnick.ru --cert-name llm-proxy` — домен или адрес конкретного развёртывания: перенесён в профиль проекта и знание; скилл хранит только метод.
- `infra-llm-proxy`: `curl -sS -o /dev/null -w '%{http_code}\n' https://claude.prokhorovnick.ru/v1/models` — домен или адрес конкретного развёртывания: перенесён в профиль проекта и знание; скилл хранит только метод.
- `infra-llm-proxy`: `curl -x socks5h://<user>:<pass>@socks5.prokhorovnick.ru:1080 https://example.com -sS -o /dev/null -w '%{http_code}\n'` — домен или адрес конкретного развёртывания: перенесён в профиль проекта и знание; скилл хранит только метод.
- `infra-llm-proxy`: `dig +short claude.prokhorovnick.ru @dns.google` — домен или адрес конкретного развёртывания: перенесён в профиль проекта и знание; скилл хранит только метод.
- `infra-llm-proxy`: `etc/danted.conf` — путь конфига конкретного развёртывания: фиксируется в профиле и знании проекта.
- `infra-llm-proxy`: `etc/nginx/conf.d/llm-443.conf` — путь конфига конкретного развёртывания: фиксируется в профиле и знании проекта.
- `infra-llm-proxy`: `etc/nginx/conf.d/llm-http.conf` — путь конфига конкретного развёртывания: фиксируется в профиле и знании проекта.
- `infra-llm-proxy`: `etc/nginx/nginx.conf` — путь конфига конкретного развёртывания: фиксируется в профиле и знании проекта.
- `infra-llm-proxy`: `https://api.serverspace.ru` — эндпоинт и база API описаны в `infra-serverspace/references/api.md`; скилл LLM-прокси не дублирует справочник API.
- `infra-llm-proxy`: `https://api.timeweb.cloud` — база API доменов описана в `infra-domains/references/api.md`.
- `infra-llm-proxy`: `https://claude.prokhorovnick.ru/v1/models` — домен или адрес конкретного развёртывания: перенесён в профиль проекта и знание; скилл хранит только метод.
- `infra-llm-proxy`: `nc -vz 78.140.245.159 1080` — домен или адрес конкретного развёртывания: перенесён в профиль проекта и знание; скилл хранит только метод.
- `infra-stand-macos`: `9b80fa5d983589814b1f93cbfc5f8cf179bfbd08518f8a20cc37b40aa6bac3e4` — контрольная сумма образа конкретной сборки: файл `build_meta.json` удалён, сборщик создаёт метаданные заново.
- `infra-stand-macos`: `System/Volumes/Data/Library/LaunchDaemons/com.manage-macos.firstboot.plist` — путь или перечень файлов тома Data конкретного прогона установки: образец отчёта удалён, состав описан словами в `references/deploy.md`.
- `infra-stand-macos`: `System/Volumes/Data/private/var/db/com.apple.xpc.launchd/disabled.plist` — путь или перечень файлов тома Data конкретного прогона установки: образец отчёта удалён, состав описан словами в `references/deploy.md`.
- `infra-stand-macos`: `System/Volumes/Data/private/var/db/dslocal/nodes/Default/users/tester.plist` — путь или перечень файлов тома Data конкретного прогона установки: образец отчёта удалён, состав описан словами в `references/deploy.md`.
- `infra-stand-macos`: `System/Volumes/Data/usr/local/sbin/manage-macos-firstboot.sh` — путь или перечень файлов тома Data конкретного прогона установки: образец отчёта удалён, состав описан словами в `references/deploy.md`.
- `infra-stand-macos`: `python3 patch_opencore_i440.py /root/macos/boottree/EFI/OC/OpenCore.efi /root/macos/OpenCore-release-patched.efi` — каталог сборщика заменён параметром `MACOS_BUILDER_ROOT`; команда приведена к новому виду в `scripts/README.md`.
- `infra-stand-macos`: `references/a8-postinstall-report.txt` — образец отчёта конкретного прогона удалён.
- `infra-stand-macos`: `root.plist/_securityagent.plist` — путь или перечень файлов тома Data конкретного прогона установки: образец отчёта удалён, состав описан словами в `references/deploy.md`.
- `infra-stand-macos`: `root/macos/OSX-KVM/fetch-macOS-v2.py` — каталог сборщика заменён параметром `MACOS_BUILDER_ROOT`; команда приведена к новому виду в `scripts/README.md`.
- `infra-stand-macos`: `root/macos/os/os_cloud.py` — каталог сборщика заменён параметром `MACOS_BUILDER_ROOT`; команда приведена к новому виду в `scripts/README.md`.
- `infra-stand-macos`: `sudo scutil --set ComputerName/HostName/LocalHostName broker-vm-mac` — имя компьютера конкретного стенда: берётся из профиля проекта.
