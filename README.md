# Tuya BLE Controller

Десктопное приложение (Windows, Python 3.11+) для полного управления адресной
LED-подсветкой **Tuya BLE Dreamcolor** (модель `项目37-PCB_321P9-V1.0`):
две лампы подключены параллельно к одному контроллеру, 20 сегментов.

Приложение совмещает четыре режима работы:

* **Ambilight** — захват экрана и трансляция цвета на ленту в реальном времени
  (1 зона или 2 зоны «верх/низ»).
* **Статика** — заливка всей ленты или двух зон выбранными цветами.
* **Сцены (DP 51)** — автономные эффекты, хранящиеся в памяти контроллера
  (радуга, дыхание, течение и т.д.).
* **60+ встроенных пресетов** — готовые наборы параметров по категориям,
  плюс возможность сохранять свои.

---

## Ключевые особенности стабильности

* **Два независимых потока.** Никакого `qasync`!
  * Поток 1 — главный поток `PySide6`: только UI, трей, обработка
    системных событий Windows (`WM_POWERBROADCAST`).
  * Поток 2 — BLE/Ambilight worker как отдельный автономный скрипт с чистым
    `threading.Thread` + `asyncio.run()` и собственным event loop.
  * Обмен между потоками: UI → Worker через
    `loop.call_soon_threadsafe(...)` / `asyncio.Queue`; Worker → UI через
    Qt-сигналы.
* **Честный статус BLE.** Отслеживаются `is_connected`, disconnect-callback и
  счётчик ошибок отправки (3 ошибки подряд → `reconnecting` + чистый реконнект).
* **Устойчивое подключение на Windows (`bleak`/WinRT):**
  * **Таргетный скан** (`BleakScanner(detection_callback=...)` + `asyncio.Event`)
    вместо слепого `discover(timeout=8)`: сканер останавливается сразу, как
    только целевой `BLE_ADDR` дал рекламу, затем пауза `0.3 с` перед GATT.
    Общий бюджет скана на попытку — `9 с`.
  * **Жёсткий таймаут рукопожатия** `12 с` на `initialize()` + connect/pair
    (WinRT больше не зависает на 40–45 с). Запрос статуса `update()`
    вынесен из критического пути (best-effort, по умолчанию выключен): у этой
    лампы он после успешной сессии переводит контроллер в состояние, когда он
    рекламируется, но больше не принимает подключения (лечится только
    выключением питания).
  * **Экспоненциальный backoff** при ошибке/таймауте:
    `1.5 → 3 → 5 → 8 → 10 с` (потолок `10 с`); успешный коннект сбрасывает лестницу.
  * **Свежий `TuyaBLEDevice`** (новые `ble_device` + реклама) на каждую попытку.
  * **Единый `asyncio.Lock`** на connect/disconnect/отправку; статус `connected`
    и любые `DP` — только после `initialize()`+`update()` и паузы `0.5 с`.
    Команды из UI во время коннекта лишь обновляют желаемое состояние и
    применяются один раз после успешной инициализации.
  * **Чистый disconnect** при выходе и уходе ПК в сон.

  Логи этапов с таймингами: `старт скана → найдено за Ns → initialize/update →
  пауза → connected → применение состояния`, а также причина и номер попытки
  реконнекта.
  * **Локальные настройки ≠ BLE-команды.** Изменение параметров Ambilight/яркости
  и переключение `1Z ↔ 2Z` обновляют конфиг в памяти без отправки `DP 2` и без
  реконнекта. `DP 2` отправляется только при реальной смене `work_mode` или
  сразу после (пере)подключения.

---

## Критично: форк `ShonP40/Tuya-BLE`

Оригинальный `tuya-ble` из PyPI **не работает** с этим устройством. Нужен именно
форк **`ShonP40/Tuya-BLE`**, который поддерживает протокол **V4**
(`TuyaBLECode.FUN_SENDER_DPS_V4`) и GATT-канал **`FD50`**.

Форк `ShonP40/Tuya-BLE` распространяется как компонент Home Assistant, поэтому
его **нельзя** поставить напрямую через `pip` (в репозитории нет
`setup.py`/`pyproject.toml`):

```text
tuya_ble @ git+https://github.com/ShonP40/Tuya-BLE.git   # pip не установит
```

Поэтому пакет `tuya_ble` **уже вендорен** в репозиторий: `vendor/tuya_ble/`
(вместе с его `LICENSE`, лицензия MIT, © Shon). Импорт в
`src/protocol/ble_worker.py` сначала пытается взять `import tuya_ble`, а при
отсутствии — `vendor.tuya_ble`. Его рантайм-зависимости (`bleak-retry-connector`,
`pycryptodome`) перечислены в `requirements.txt`.

Альтернатива для свежей версии форка — добавить его как `git submodule` и
подключить по тому же пути. **Требуется установленный `git`** (для клонирования
форка / submodule).

---

## Установка

```powershell
# 1. Клонировать репозиторий
git clone https://github.com/painerit/tuya_ble_controller
cd tuya_ble_controller

# 2. Создать и активировать виртуальное окружение
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 3. Установить зависимости (форк Tuya-BLE уже вендорен в vendor/)
pip install -r requirements.txt

# 4. Создать .env из шаблона и заполнить своими значениями
Copy-Item .env.example .env
```

### `.env`

```dotenv
BLE_ADDR=AA:BB:CC:DD:EE:FF
TUYA_LOCAL_KEY=your_local_key
TUYA_DEVICE_ID=yourdeviceid
TUYA_CATEGORY=dd
TUYA_PRODUCT_ID=yourproductid
TUYA_DEVICE_NAME=Smart LED
TUYA_PRODUCT_MODEL=37-PCB_321P9-V1.0
```

> `.env`, `config/state.json`, `config/user_presets.json` и `.venv/` добавлены в
> `.gitignore` и **никогда не коммитятся**.

---

## Запуск

```powershell
python main.py             # обычный запуск
python main.py --minimized # старт свёрнутым в трей + авто-подключение
python main.py --autostart # автозапуск: трей + пауза 5с до первого BLE-скана
```

---

## Использование

* **Шапка** (видна всегда): статус BLE (точка + текст) + кнопка `↻`
  (переподключить), кнопка питания `ВКЛ/ВЫКЛ`, общий ползунок яркости,
  живое превью ламп.
* **Вкладка «Пресеты»:** поиск, фильтры категорий (`Все` / `Ambilight` /
  `Статика` / `Сцены` / `Мои`), сетка карточек в 2 колонки, кнопка
  «Сохранить текущие настройки как пресет».
* **Вкладка «Ambilight»:** `1 зона / 2 зоны`, выбор монитора, ползунки
  сглаживания, насыщенности, порога темноты, мин. яркости, `capture_fps`,
  `ble_fps`, `sample_step`.
* **Вкладка «Статика»:** `1 зона / 2 зоны`, Color Picker + HEX + быстрые свотчи,
  для 2Z отдельный выбор «Верх» и «Низ», live-отправка с debounce 60–80 мс.
* **Вкладка «Сцены»:** выбор `mode`, скорость, яркость, редактор палитры
  (2–6 цветов), кнопка «Применить на лампу».
* **Вкладка «Настройки»:** автозапуск с Windows (в трее), выключение лампы при
  уходе ПК в сон, калибровка ленты (`color_balance` R/G/B, `swap_rg`).

**Трей:** ЛКМ — показать/спрятать окно; ПКМ — `Вкл/Выкл`, быстрый выбор
пресетов, `Открыть окно`, `Выход`. Кнопка `X` сворачивает в трей
(полный выход — только через трей).

---

## Тесты

```powershell
pytest
```

---

## Сборка `.exe` и релиз

Собрать standalone-исполняемый файл (нужен `pyinstaller`, ставится отдельно):

```powershell
.\.venv\Scripts\python.exe -m pip install pyinstaller
.\.venv\Scripts\python.exe build_exe.py
```

Результат: **`dist\TuyaBLEController.exe`** — один файл, без окна консоли.
Рядом сборка кладёт `dist\.env.example`: скопируйте его в `dist\.env` и
заполните своими данными (exe читает `.env` и хранит `config/` **рядом с
собой**). Параметр `--autostart` в собранном exe регистрируется в реестре уже
как путь к самому `.exe`.

Готовый релиз с exe: [`v1.0.0`](https://github.com/painerit/tuya_ble_controller/releases).

---

## Структура проекта

```text
tuya_ble_controller/
├── .env / .env.example
├── .gitignore
├── README.md
├── requirements.txt
├── main.py
├── build_exe.py            # сборка TuyaBLEController.exe (PyInstaller)
├── conftest.py
├── tests/
│   ├── test_packets.py
│   ├── test_color_math.py
│   └── test_reconnect.py
├── vendor/
│   └── tuya_ble/           # форк ShonP40/Tuya-BLE (с LICENSE)
└── src/
    ├── config.py
    ├── presets_builtin.py
    ├── presets_manager.py
    ├── autostart.py
    ├── protocol/
    │   ├── tuya_packets.py
    │   ├── reconnect.py
    │   └── ble_worker.py
    ├── engine/
    │   ├── color_math.py
    │   └── screen_capture.py
    └── ui/
        ├── styles.py
        ├── widgets.py
        ├── tray.py
        └── main_window.py
```

---

## Credits

* Оригинальный проект [`tuya-ble`](https://github.com/tuya/tuya-ble) — базовая
  библиотека протокола Tuya BLE.
* Форк [`ShonP40/Tuya-BLE`](https://github.com/ShonP40/Tuya-BLE) — **используется
  в этом проекте**: поддержка V4 (`FUN_SENDER_DPS_V4`) и GATT-канал `FD50`.
* [`bleak`](https://github.com/hbldh/bleak) — кроссплатформенный BLE-клиент.
* [`PySide6`](https://www.qt.io/qt-for-python) — GUI и системный трей.
* [`mss`](https://github.com/BoboTiG/python-mss) и
  [`numpy`](https://numpy.org/) — захват экрана и обработка кадров.

---

## License

Проект распространяется под лицензией MIT. Код `vendor/tuya_ble` (если
используется) сохраняет собственную лицензию форка.
