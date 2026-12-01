# Транслятор учебного конфигурационного языка в TOML (Вариант №19)

Инструмент командной строки (`CLI`), который читает конфигурацию на учебном языке из стандартного ввода (`stdin`) и выводит результат в формате **TOML** в стандартный вывод (`stdout`). При обнаружении синтаксических или лексических ошибок программа выводит сообщение об ошибке и завершается с ненулевым кодом.

## Возможности языка (Вариант №19)

- **Однострочные комментарии**: начинаются с `;` до конца строки (`; комментарий`).
- **Многострочные комментарии**: заключаются между `#[` и `]#`.
- **Имена**: соответствуют шаблону `[_A-Z][_a-zA-Z0-9]*`.
- **Значения**:
  - числа (включая научную нотацию вида `[+-]?\d+\.?\d*[eE][+-]?\d+`, а также целые и десятичные числа);
  - строки вида `q(...)` (с поддержкой экранирования);
  - словари вида `struct { ИМЯ = значение, ... }` с поддержкой вложенности.
- **Константы на этапе трансляции**: `var ИМЯ = значение`.
- **Постфиксные константные выражения**: `$...$` с поддержкой сложения (`+`) и функции `ord()`.

## Структура проекта

- `src/DZ.py` — основной скрипт транслятора (`stdin` -> `stdout`).
- `tests/test_config_translator.py` — модульные тесты (`unittest`), покрывающие конструкции языка, вложенность, обработку ошибок и работу через `stdin`/`stdout`.
- `example_gateway.cfg` — пример конфигурации edge-шлюза / балансировщика нагрузки.
- `example_smarthome.cfg` — пример конфигурации контроллера умного дома / IoT.
- `test.cfg` — вспомогательный входной файл для быстрой проверки.

## Запуск и проверка

### 1. Запуск через `stdin` и `stdout` (PowerShell)

```powershell
Get-Content -Encoding UTF8 .\example_gateway.cfg | & ".\.venv\Scripts\python.exe" .\DZ.py
Get-Content -Encoding UTF8 .\example_smarthome.cfg | & ".\.venv\Scripts\python.exe" .\DZ.py
```

Чтобы сохранить результат в `.toml`-файл, перенаправьте вывод:

```powershell
Get-Content -Encoding UTF8 .\example_gateway.cfg | & ".\.venv\Scripts\python.exe" .\DZ.py > gateway.toml
```

### 2. Запуск модульных тестов

```powershell
& ".\.venv\Scripts\python.exe" -m unittest -v test_config_translator.py
```

## Примеры конфигураций

### Пример 1: Веб-шлюз (`example_gateway.cfg`)

Вход:

```text
; Конфигурация edge-шлюза
#[
  Многострочный комментарий с описанием
  параметров балансировки нагрузки.
]#

var HTTP_BASE = 80
var TLS_OFFSET = 363
var ENV_CODE = q(P)

GATEWAY = struct {
    CLUSTER = q(eu-west-edge),
    HTTP_PORT = $HTTP_BASE 0 +$,
    HTTPS_PORT = $HTTP_BASE TLS_OFFSET +$,
    REGION_ASCII = $ENV_CODE ord$,
    UPSTREAM = struct {
        TIMEOUT_MS = 1.5e3,
        RETRY = struct {
            ATTEMPTS = 3,
            MODE = q(exponential-backoff),
        },
    },
}
```

Выход (TOML):

```toml
[GATEWAY]
CLUSTER = "eu-west-edge"
HTTP_PORT = 80
HTTPS_PORT = 443
REGION_ASCII = 80

[GATEWAY.UPSTREAM]
TIMEOUT_MS = 1500.0

[GATEWAY.UPSTREAM.RETRY]
ATTEMPTS = 3
MODE = "exponential-backoff"
```

### Пример 2: Умный дом (`example_smarthome.cfg`)

Вход:

```text
; Параметры контроллера умного дома
var BASE_INTERVAL = 30
var EXTRA_SEC = 15
var ZONE_MARK = q(H)

SMART_HOME = struct {
    LOCATION = q(LivingRoom),
    POLL_INTERVAL_SEC = $BASE_INTERVAL EXTRA_SEC +$,
    ZONE_ID = $ZONE_MARK ord$,
    THERMOSTAT = struct {
        TARGET_TEMP = 22.5,
        SENSOR = struct {
            MODEL = q(BME280),
            CALIBRATION_OFFSET = -0.5,
        },
    },
}
```

Выход (TOML):

```toml
[SMART_HOME]
LOCATION = "LivingRoom"
POLL_INTERVAL_SEC = 45
ZONE_ID = 72

[SMART_HOME.THERMOSTAT]
TARGET_TEMP = 22.5

[SMART_HOME.THERMOSTAT.SENSOR]
MODEL = "BME280"
CALIBRATION_OFFSET = -0.5
```