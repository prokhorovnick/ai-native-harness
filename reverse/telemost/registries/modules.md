# Модули

| ID | Название | Тип | Путь в поставке | Назначение | Зависимости | Точки входа | Источник | Неизвестно |
|---|---|---|---|---|---|---|---|---|
| MOD-001 | YandexTelemost.exe | исполняемый файл | Yandex/YandexTelemost/YandexTelemost.exe | главный модуль: оболочка Qt, встроенный веб-интерфейс, ядро Goloom | MOD-002, MOD-003, MOD-004, MOD-005, MOD-006 | S-001 | EV-00002, EV-00004 | состав встроенных ресурсов |
| MOD-002 | Qt 6.8.3 | библиотеки | Yandex/YandexTelemost/Qt6*.dll (24 файла) | графическая оболочка, QML, WebEngine, WebChannel, мультимедиа, сеть | — | — | EV-00003, EV-00004 | — |
| MOD-003 | tsvb.dll | библиотека | Yandex/YandexTelemost/tsvb.dll | конвейер обработки видео: кадры, замена фона, авторизация результата | MOD-005, MOD-006 | — | EV-00004, EV-00007 | назначение аббревиатуры |
| MOD-004 | Шумоподавление | библиотеки | RNNoise01Wrapper.dll, RNNoise02Wrapper.dll, YarcoRnnoiseWrapper.dll, yarco_aec.dll | шумоподавление и эхоподавление | — | — | EV-00004 | — |
| MOD-005 | onnxruntime.dll, DirectML.dll | библиотеки | Yandex/YandexTelemost/ | выполнение моделей машинного обучения | — | — | EV-00004 | — |
| MOD-006 | QtWebEngineProcess.exe | исполняемый файл | Yandex/YandexTelemost/QtWebEngineProcess.exe | процесс браузерного движка веб-интерфейса | MOD-002 | — | EV-00004 | — |
| MOD-007 | YandexTelemostUpdateService.exe | исполняемый файл | Yandex/YandexTelemost/YandexTelemostUpdateService.exe | служба обновления | — | — | EV-00004 | протокол обновления |
| MOD-008 | UpdateProgress.exe | исполняемый файл | Yandex/YandexTelemost/UpdateProgress.exe | окно хода обновления | — | — | EV-00004 | — |
| MOD-009 | crashpad_handler.exe | исполняемый файл | Yandex/YandexTelemost/crashpad_handler.exe | отправка отчётов об авариях | — | — | EV-00004 | адрес приёмника |
| MOD-010 | Загрузчик установщика | исполняемый файл | TelemostSetup.exe | загрузка и установка дистрибутива | — | — | EV-00001, EV-00005 | — |
| MOD-011 | Ядро Goloom | подсистема | внутри MOD-001 | связь: WebSocket-обмен, WebRTC, публикация и подписка, участники, демонстрация экрана | MOD-002 | EP-002 | EV-00006 | сигнатуры функций |
