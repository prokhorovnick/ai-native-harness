# Сессия 1: команды и результаты

Дата: 2026-12-27. Лаборатория: `rea-telemost`.

| ID | Команда | Результат |
|---|---|---|
| EV-00001 | `curl https://cloud-api.yandex.net/v1/telemost/clients/v3-win64/installer` | файл `YTelemostSetup.msi`, версия 3.11.2.11023, sha256 89031122f905963ed323688644b3e94541e130153238dc8a4d9d429998ba5d8e, размер 340697088 |
| EV-00002 | REA `open_binary` | PE x86_64, sha256 eb93a2e918cf7e826e0916e057e895d156f53235ec357979237e4ef94586d82a |
| EV-00003 | `strings Qt6Core.dll` | Qt 6.8.3 (x86_64-little_endian-llp64 shared release; MSVC 2022) |
| EV-00004 | листинг каталога поставки | 195 файлов: 114 dll, 57 pak, 5 exe; главный модуль 231693848 байт; tsvb.dll 56100376 байт |
| EV-00005 | `strings -n 6 YandexTelemost.exe` | 566470 строк; хосты и пути API; имена сообщений протокола |
| EV-00006 | `grep` по строкам: `goloom` | 42 вхождения `goloom`, 582 `Goloom`; пути подсистем и классы WebRTC |
| EV-00007 | `objdump -p tsvb.dll` | экспортируемые имена `tsvb`: IAuthResult, IError, IFrame, IFrameFactory, ILockedFrameData, IPipeline, IPipelineConfiguration, IRelease, IReplacementController, ISDKFactory |
| EV-00008 | подсчёт вхождений имён | serverHello 3, publisherSdpOffer 1, subscriberSdpOffer 2, slotsConfig 2, upsertDescription 2, participantId 2, roomId 14, joinLink 2 |

Загрузчик `TelemostSetup.exe`: sha256 151579f8b4554598efefa357882bfe7805959c47ee3ff9076b83d881298c2032, размер 5590112.
Полный дамп строк и ответ API хранятся на лаборатории в `research/evidence/`.
| EV-00009 | `grep -c` по строкам: `<!DOCTYPE html`, `__webpack_require__`, `webpackJsonp`, `createRoot` | 0, 0, 0, 0; `qwebchannel` 2, `WebChannel` 16, `telemost_config` 4 |
| EV-00010 | REA `binary_overview`, `search_strings`, `list_procedures` в двух сессиях | таймаут провайдера: 330 с и 1800 с; бандлы доказательств экспортированы, цель закрыта |
