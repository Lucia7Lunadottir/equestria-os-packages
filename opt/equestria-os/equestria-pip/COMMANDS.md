# equestria-pip

Пакеты с PyPI ставятся в систему **настоящими пакетами pacman**: pacman их видит,
удаляет и не даст им конфликтовать с официальными. Обычный `pip install` в систему
запрещён (PEP 668, файл `/usr/lib/python3.X/EXTERNALLY-MANAGED`), и это правильно —
equestria-pip обходит запрет честно, а не ломая его.

| Команда | Что делает |
|---|---|
| `equestria-pip install имя` | поставить (`имя==1.2` — конкретную версию, путь к `.whl` — скачанный файл) |
| `equestria-pip remove имя` | удалить (`pacman -Rs pypi-имя`) |
| `equestria-pip list` | что стоит из PyPI |
| `equestria-pip upgrade [имя…]` | обновить до новых версий |
| `equestria-pip rebuild` | пересобрать после обновления Python (3.14 → 3.15) |

Запускать от своего пользователя: пароль (sudo) спросит сам при установке.

Как устроено:
- зависимости подбирает pip (`--dry-run --report`, в систему ничего не пишет);
- если проект есть в официальных репозиториях Arch с подходящей версией — ставится он;
- остальное собирается в пакет `pypi-<имя>` (группа `equestria-pypi`, `provides=python-<имя>`,
  `conflicts=python-<имя>`) через `pip wheel` + `python -m installer` + `makepkg`;
- кэш сборки: `~/.cache/equestria-pip`;
- хук pacman после обновления Python сообщает, какие пакеты из PyPI пересобрать.

Через pacman: `pacman -Qg equestria-pypi` — список, `pacman -Qi pypi-имя` — подробности.

## Без терминала (после обновления Python)

- **Уведомление.** Хук pacman находит графическую сессию и показывает уведомление
  «Пакеты Python нужно пересобрать» с кнопкой «Пересобрать»; пароль — окном (pkexec),
  итог — тоже уведомлением.
- **Центр приложений** (и «Настройки», где он встроен): такие пакеты видны в
  «Обновлениях» как источник PyPI — кнопка пересобирает; «Обновить систему» после
  шага pacman пересобирает их сама.

Без терминала equestria-pip сам выбирает pkexec вместо sudo и ждёт, пока pacman
освободит базу.

Скачанный файл `.whl` можно открыть двойным щелчком: мастер AppInstaller покажет, что будет
сделано, и поставит его через equestria-pip (а если equestria-pip нет — сначала поставит его).

## Просто `pip`

После установки (и нового входа в систему) обычные `pip install …` / `pip uninstall …`
работают без ошибки externally-managed-environment: обёртки `pip`, `pip3`, `pip3.X`
из `/usr/lib/equestria-pip/bin` стоят в PATH раньше системных и передают установку
в equestria-pip. Понимают `-r requirements.txt`, `-U`, `--user`, `-i/--extra-index-url`,
`pip install .`. Всё остальное (`list`, `show`, `freeze`…), pip внутри venv/conda и явные
`--target/--prefix/--root/-e` — настоящий pip. Выключить перехват: `EQUESTRIA_PIP_REAL=1`.

Не перехватываются: `python -m pip install …` и `sudo pip install …` (sudo сбрасывает PATH).
