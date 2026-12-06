# equestria-pip

`equestria_pip.py` — точка входа; код в `equestria_pip_app/`:
naming — имена PyPI ⇄ pacman; pacman — чтение базы и вызовы `sudo pacman`;
resolver — план: что брать из репозиториев, что собирать (дерево зависимостей — от pip);
builder — проект PyPI → PKGBUILD → makepkg; cli — команды; localization — каталог kit.
Переводы — `locales/<код>.json` (12 языков), смысловые ключи.
