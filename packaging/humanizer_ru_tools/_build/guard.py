# -*- coding: utf-8 -*-
# START_MODULE_CONTRACT
# PURPOSE: Keep the tools distribution closed over the approved runtime files.
# SCOPE: Build time only. No changes to the skill; this hook stays out of the wheel.
# DEPENDS: setuptools build backend and Python 3.8+ stdlib.
# LINKS: M-CHECK-FACTS; M-CLEAN-PASTE; M-LINT-STYLE; M-SKILL; M-PROMPT-CHAT; R-TEXT-ONLY.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# CheckedBuildPy.finalize_options: require the inputs and reject implicit Python modules.
# CheckedBuildPy.run: reject extra, missing or stale build outputs before bdist_wheel copies them.
# END_MODULE_MAP
from pathlib import Path

from setuptools.command.build_py import build_py
from setuptools.errors import SetupError

FILES = {
    "humanizer_ru_tools": {"__init__.py", "__main__.py", "cli.py", "lint_paths.py"},
    "humanizer_ru_tools.scripts": {"check_facts.py", "clean_paste.py", "lint_style.py", "rules.json"},
    "humanizer_ru_tools.skill": {"SKILL.md"},
    "humanizer_ru_tools.prompt": {"chat.md"},
}


class CheckedBuildPy(build_py):
    def finalize_options(self):
        super().finalize_options()
        root = Path.cwd().resolve()
        self._payload = {}
        for package, required in FILES.items():
            source = root / self.get_package_dir(package)
            if root not in source.parents or source.resolve() != source:
                raise SetupError("Для сборки нужна папка внутри проекта без ссылок: %s" % source)
            names = set(required)
            # Explicit packages still pick up every *.py beside the listed modules. A
            # MANIFEST.in exclusion alone would not protect a direct wheel build.
            for path in source.glob("*.py"):
                if path.name not in names:
                    raise SetupError("Посторонний модуль в пакете: %s" % path)
            for name in sorted(names):
                path = source / name
                if path.is_symlink() or not path.is_file():
                    raise SetupError("Для сборки нужен обычный файл: %s" % path)
                self._payload[Path(*package.split("."), name)] = path

    def run(self):
        super().run()
        if self.dry_run or self.editable_mode:
            return
        root = Path(self.build_lib)
        actual = {p.relative_to(root) for p in root.rglob("*") if p.is_file() or p.is_symlink()}
        difference = actual ^ self._payload.keys()
        if difference:
            raise SetupError("Неверный состав сборки: %s" % ", ".join(map(str, sorted(difference))))
        for name, source in self._payload.items():
            target = root / name
            if target.is_symlink() or target.read_bytes() != source.read_bytes():
                raise SetupError("Файл сборки не совпадает с исходником: %s" % name)
