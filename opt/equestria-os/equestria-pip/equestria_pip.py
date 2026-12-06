#!/usr/bin/env python3
"""Entry point for equestria-pip."""
import os
import sys


def _pip_compat() -> int | None:
    """Обёртка pip/pip3: решить до загрузки переводов и Qt — pip list и pip внутри
    venv должны запускаться так же быстро, как настоящий pip."""
    if len(sys.argv) < 3 or sys.argv[1] != "pip-compat":
        return None
    from equestria_pip_app.pip_compat import in_virtualenv, parse, real_pip
    name, args = sys.argv[2], sys.argv[3:]
    call = parse(args)
    if call.use_real or in_virtualenv():
        real = real_pip(name)
        os.execv(real, [real, *args])
    from equestria_pip_app.cli import App
    return App().pip_compat(call)


if __name__ == "__main__":
    code = _pip_compat()
    if code is None:
        from equestria_pip_app.cli import main
        code = main()
    raise SystemExit(code)
