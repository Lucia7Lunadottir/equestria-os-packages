"""pip: cli — команда equestria-pip."""
from __future__ import annotations

import argparse
import json
import os
import sys
import sysconfig

from .builder import BuildError, PackageBuilder
from .localization import tr
from .naming import canon, package_name, pypi_name_of, upstream_version
from .pacman import Pacman
from .resolver import Plan, ResolveError, Resolver
from .session import GraphicalSession, Notifier


class App:
    """Команды: install, remove, list, upgrade, rebuild, check-python."""

    EXE = "/usr/bin/equestria-pip"

    def __init__(self, pacman: Pacman | None = None, resolver: Resolver | None = None,
                 builder: PackageBuilder | None = None, out=print,
                 session: GraphicalSession | None = None, notifier: Notifier | None = None):
        self.pacman = pacman or Pacman()
        self.resolver = resolver or Resolver(self.pacman)
        self.builder = builder or PackageBuilder()
        self.say = out
        self.session = session or GraphicalSession()
        self.notifier = notifier or Notifier()

    # --- общее
    def _not_root(self) -> bool:
        if os.geteuid() == 0:
            self.say(tr("cli.no_root"))
            return False
        return True

    def _show_plan(self, plan: Plan) -> None:
        if plan.build:
            self.say(tr("cli.will_build"))
            for d in plan.build:
                self.say(f"  {package_name(d.name)} {d.version}")
        official = sorted({p for p in plan.system.values() if p not in self.pacman.installed})
        if official:
            self.say(tr("cli.from_repos"))
            for p in official:
                self.say(f"  {p}")

    def _apply(self, plan: Plan, explicit: set[str], pkgrels: dict | None = None) -> int:
        """Собрать и поставить. explicit — canon(имя) проектов, поставленных «по просьбе»."""
        self._show_plan(plan)
        repo_explicit = sorted({plan.system[n] for n in explicit if n in plan.system
                                and plan.system[n] not in self.pacman.installed})
        if repo_explicit and self.pacman.install_repo(repo_explicit) != 0:
            return 1
        files, as_deps = [], []
        for d in plan.build:
            self.say(tr("cli.building", package_name(d.name), d.version))
            try:
                files.append(str(self.builder.build(d, plan, (pkgrels or {}).get(canon(d.name), 1))))
            except BuildError as e:
                self.say(tr(e.key, *e.args_))
                return 1
            if canon(d.name) not in explicit and package_name(d.name) not in self.pacman.explicit():
                as_deps.append(package_name(d.name))
        if not files:
            if not repo_explicit:
                self.say(tr("cli.nothing_to_do"))
            return 0
        return self.pacman.install_files(files, as_deps)

    # --- команды
    def install(self, specs: list[str], pip_args: tuple = (), index_args: tuple = (),
                upgrade: bool = False) -> int:
        if not self._not_root():
            return 1
        try:
            plan = self.resolver.plan(specs, upgrade=upgrade, pip_args=tuple(pip_args))
        except ResolveError as e:
            self.say(tr(e.key, *e.args_))
            return 1
        if upgrade:   # свои пакеты той же версии пересобирать незачем
            plan.build = [d for d in plan.build
                          if upstream_version(self.pacman.installed.get(package_name(d.name), "")) != d.version]
        if hasattr(self.builder, "index_args"):
            self.builder.index_args = list(index_args)
        return self._apply(plan, set(plan.requested))

    def pip_compat(self, call) -> int:
        """Обычная команда pip install/uninstall (через обёртку) → пакеты pacman."""
        print(tr("pipcompat.redirect"), file=sys.stderr)
        if call.command == "uninstall":
            return self.remove(call.specs) if call.specs else 1
        return self.install(call.specs, call.pip_args, call.index_args, call.upgrade)

    def remove(self, names: list[str]) -> int:
        group = set(self.pacman.group())
        targets = []
        for n in names:
            pkg = n if n in group else package_name(n)
            if pkg in group:
                targets.append(pkg)
            else:   # официальные и прочие пакеты — не наше дело, их удаляет pacman
                self.say(tr("cli.not_ours", n))
        return self.pacman.remove(targets) if targets else 1

    def list(self) -> int:
        group = self.pacman.group()
        if not group:
            self.say(tr("cli.list_empty"))
            return 0
        explicit = self.pacman.explicit()
        for p in sorted(group):
            mark = "" if p in explicit else "  " + tr("cli.as_dependency")
            self.say(f"{pypi_name_of(p)} {upstream_version(self.pacman.installed.get(p, '?'))}{mark}")
        return 0

    def upgrade(self, names: list[str]) -> int:
        if not self._not_root():
            return 1
        group = self.pacman.group()
        explicit = self.pacman.explicit()
        wanted = [pypi_name_of(p) for p in group if p in explicit] if not names else names
        if not wanted:
            self.say(tr("cli.list_empty"))
            return 0
        try:
            plan = self.resolver.plan(wanted, upgrade=True)
        except ResolveError as e:
            self.say(tr(e.key, *e.args_))
            return 1
        # свои пакеты той же версии пересобирать незачем
        plan.build = [d for d in plan.build
                      if upstream_version(self.pacman.installed.get(package_name(d.name), "")) != d.version]
        return self._apply(plan, {canon(n) for n in wanted})

    def stale(self) -> list[str]:
        """Наши пакеты, собранные под другую версию Python (лежат в /usr/lib/python3.X)."""
        cur = "/usr/lib/" + os.path.basename(os.path.dirname(sysconfig.get_path("purelib"))) + "/"
        out = []
        for p in self.pacman.group():
            files = [f for f in self.pacman.files(p) if f.startswith("/usr/lib/python3")]
            if files and not any(f.startswith(cur) for f in files):
                out.append(p)
        return out

    def rebuild(self) -> int:
        if not self._not_root():
            return 1
        stale = self.stale()
        if not stale:
            self.say(tr("cli.nothing_to_rebuild"))
            return 0
        names = [pypi_name_of(p) for p in stale]
        try:
            plan = self.resolver.plan([f"{n}=={upstream_version(self.pacman.installed[package_name(n)])}"
                                       for n in names], rebuild={canon(n) for n in names})
        except ResolveError as e:
            self.say(tr(e.key, *e.args_))
            return 1
        rels = {}
        for n in names:
            v = self.pacman.installed.get(package_name(n), "1-0")
            rels[canon(n)] = int(v.rsplit("-", 1)[-1]) + 1 if v.rsplit("-", 1)[-1].isdigit() else 1
        explicit = self.pacman.explicit()
        return self._apply(plan, {canon(n) for n in names if package_name(n) in explicit}, rels)

    def plan_json(self, specs: list[str]) -> int:
        """Для мастера AppInstaller: что будет сделано, одной строкой JSON (ничего не ставит)."""
        try:
            plan = self.resolver.plan(specs)
        except ResolveError as e:
            self.say(json.dumps({"error": str(tr(e.key, *e.args_))}, ensure_ascii=False))
            return 1
        req = set(plan.requested)
        self.say(json.dumps({
            "requested": [{"name": d.name, "version": d.version, "summary": d.summary}
                          for d in plan.build if canon(d.name) in req]
                         + [{"name": n, "package": plan.system[n]} for n in plan.requested if n in plan.system],
            "build": [{"name": d.name, "version": d.version, "package": package_name(d.name)} for d in plan.build],
            "repos": sorted({p for p in plan.system.values() if p not in self.pacman.installed}),
        }, ensure_ascii=False))
        return 0

    def stale_json(self) -> int:
        """Для «Центра приложений»: по строке JSON на пакет, который надо пересобрать."""
        for p in self.stale():
            self.say(json.dumps({"name": p, "version": upstream_version(self.pacman.installed.get(p, ""))},
                                ensure_ascii=False))
        return 0

    def check_python(self) -> int:
        """Хук pacman после обновления Python (root): сообщение в вывод обновления и
        уведомление с кнопкой «Пересобрать» каждому, у кого открыта графическая сессия."""
        stale = self.stale()
        if stale:
            self.say(tr("cli.python_changed", ", ".join(stale)))
            for user in self.session.users():
                self.session.launch(user, [self.EXE, "notify-rebuild"])
        return 0

    def notify_rebuild(self) -> int:
        """В сессии пользователя: уведомление с кнопкой; нажали — пересобрать без терминала."""
        stale = self.stale()
        if not stale:
            return 0
        names = ", ".join(pypi_name_of(p) for p in stale)
        if self.notifier.ask(tr("notify.title"), tr("notify.body", names),
                             {"rebuild": str(tr("notify.rebuild"))}) != "rebuild":
            return 0
        self.notifier.show(tr("notify.title"), tr("notify.running"))
        log: list[str] = []
        say, self.say = self.say, lambda s: log.append(str(s))
        try:
            code = self.rebuild()
        finally:
            self.say = say
        if code == 0 and not self.stale():
            self.notifier.show(tr("notify.title"), tr("notify.done"))
        else:
            tail = "\n".join(log)[-400:]
            self.notifier.show(tr("notify.title"), tr("notify.failed", tail), urgency="critical")
        return code


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="equestria-pip", description=str(tr("cli.description")))
    sub = p.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("install", help=str(tr("cli.help_install")))
    i.add_argument("specs", nargs="+")
    r = sub.add_parser("remove", help=str(tr("cli.help_remove")))
    r.add_argument("names", nargs="+")
    sub.add_parser("list", help=str(tr("cli.help_list")))
    u = sub.add_parser("upgrade", help=str(tr("cli.help_upgrade")))
    u.add_argument("names", nargs="*")
    sub.add_parser("rebuild", help=str(tr("cli.help_rebuild")))
    sub.add_parser("check-python")   # служебная: хук pacman после обновления Python
    sub.add_parser("notify-rebuild")   # служебная: уведомление с кнопкой в сессии пользователя
    sub.add_parser("stale")            # служебная: JSON для «Центра приложений»
    pl = sub.add_parser("plan")        # служебная: план в JSON для мастера AppInstaller
    pl.add_argument("specs", nargs="+")
    a = p.parse_args(argv)
    app = App()
    try:
        return {"install": lambda: app.install(a.specs), "remove": lambda: app.remove(a.names),
                "list": app.list, "upgrade": lambda: app.upgrade(a.names), "rebuild": app.rebuild,
                "check-python": app.check_python, "notify-rebuild": app.notify_rebuild,
                "stale": app.stale_json, "plan": lambda: app.plan_json(a.specs)}[a.cmd]()
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
