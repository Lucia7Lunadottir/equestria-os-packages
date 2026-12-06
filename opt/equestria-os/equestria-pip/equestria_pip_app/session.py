"""pip: session — уведомление в графической сессии пользователя.

Хук pacman работает от root без DISPLAY и D-Bus, а уведомление с кнопкой ждёт
нажатия — держать им pacman нельзя. Поэтому хук находит активную графическую
сессию (как pg-reboot-notify) и запускает `equestria-pip notify-rebuild` уже от
имени пользователя, в его менеджере systemd (systemd-run --user), и сразу выходит.
"""
from __future__ import annotations

import os
import pwd
import subprocess
import time


class GraphicalSession:
    def __init__(self, run=subprocess.run):
        self._run = run

    def users(self) -> list[str]:
        """Пользователи с графической сессией (x11 / wayland)."""
        r = self._run(["loginctl", "list-sessions", "--no-legend"], capture_output=True, text=True)
        out = []
        for line in (r.stdout or "").splitlines():
            parts = line.split()
            if len(parts) < 3 or parts[2] == "root":
                continue
            t = self._run(["loginctl", "show-session", parts[0], "-p", "Type", "-p", "Class", "--value"],
                          capture_output=True, text=True)
            vals = (t.stdout or "").split()
            # экран входа (gdm/sddm) — тоже x11/wayland, но Class=greeter: туда не шлём
            if len(vals) >= 2 and vals[0] in ("x11", "wayland", "mir") and vals[1] == "user" \
                    and parts[2] not in out:
                out.append(parts[2])
        return out

    def launch(self, user: str, argv: list[str]) -> bool:
        """Запустить argv от имени user в его сессии, не дожидаясь конца."""
        unit = f"equestria-pip-notify-{int(time.time())}"
        r = self._run(["systemd-run", "--user", f"--machine={user}@.host", "--collect", "--quiet",
                       f"--unit={unit}", *argv], capture_output=True, text=True)
        if r.returncode == 0:
            return True
        try:   # запасной путь: runuser + адрес шины сессии
            uid = pwd.getpwnam(user).pw_uid
        except KeyError:
            return False
        env = {"XDG_RUNTIME_DIR": f"/run/user/{uid}",
               "DBUS_SESSION_BUS_ADDRESS": f"unix:path=/run/user/{uid}/bus",
               "PATH": "/usr/bin:/bin", "LANG": os.environ.get("LANG", "")}
        try:
            subprocess.Popen(["runuser", "-u", user, "--", "env", *[f"{k}={v}" for k, v in env.items()], *argv],
                             start_new_session=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except OSError:
            return False


class Notifier:
    """notify-send: обычное уведомление и уведомление с кнопками."""
    APP = "Equestria OS"
    ICON = "python"

    def __init__(self, run=subprocess.run):
        self._run = run

    def show(self, title: str, body: str, urgency: str = "normal") -> None:
        self._run(["notify-send", f"--app-name={self.APP}", f"--icon={self.ICON}", f"--urgency={urgency}",
                   str(title), str(body)], capture_output=True, text=True)

    def ask(self, title: str, body: str, actions: dict) -> str:
        """Показать кнопки {имя: подпись} и дождаться выбора; «» — закрыли."""
        cmd = ["notify-send", f"--app-name={self.APP}", f"--icon={self.ICON}", "--urgency=normal"]
        cmd += [f"--action={k}={v}" for k, v in actions.items()]
        r = self._run(cmd + [str(title), str(body)], capture_output=True, text=True)
        return (r.stdout or "").strip()
