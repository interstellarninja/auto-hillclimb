"""The layering rule, enforced.

Parses every module under ``src/auto_hillclimb`` with ``ast`` and fails on any internal import
that crosses a layer the wrong way, or that reaches from one adapter into another. Adapters
share code only through ``adapters/common``, which itself imports no adapter. The composition
root names no adapter: it finds each one through an entry-point group.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src" / "auto_hillclimb"
PKG = "auto_hillclimb"

LOWER = frozenset({"core", "engine", "strategies", "services"})

ALLOWED: dict[str, frozenset[str]] = {
    "core": frozenset(),
    "engine": frozenset({"core"}),
    "strategies": frozenset({"core"}),
    "services": frozenset({"core"}),
    "adapters": frozenset({"core"}),
    "steering": LOWER,
    "api": LOWER | {"adapters", "steering"},
}

ADAPTER_GROUPS = frozenset(
    {"targets", "benchmarks", "proposers", "classifiers", "owners", "drivers", "users"}
)
#: What any adapter may import, and which imports no adapter itself.
ADAPTER_COMMON = "common"
COMPOSITION_ROOT = ROOT / "api" / "compose.py"


def _module_name(path: Path) -> str:
    parts = list(path.relative_to(ROOT.parent).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _resolve(node: ast.ImportFrom, module: str, is_package: bool) -> str | None:
    if node.level == 0:
        return node.module
    base = module.split(".") if is_package else module.split(".")[:-1]
    if node.level > 1:
        base = base[: -(node.level - 1)]
    return ".".join([*base, node.module] if node.module else base)


def _imports(path: Path) -> list[tuple[int, str]]:
    module = _module_name(path)
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend((node.lineno, alias.name) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            target = _resolve(node, module, path.name == "__init__.py")
            if target:
                found.append((node.lineno, target))
    return [(line, name) for line, name in found if name.split(".")[0] == PKG]


def _layer(module: str) -> str | None:
    parts = module.split(".")
    return parts[1] if len(parts) > 1 else None


def _adapter(module: str) -> str | None:
    """The adapter a module belongs to (``targets.fake``); ``common`` for the shared folder;
    None outside one."""
    parts = module.split(".")
    if len(parts) > 2 and parts[1] == "adapters" and parts[2] == ADAPTER_COMMON:
        return ADAPTER_COMMON
    if len(parts) < 4 or parts[1] != "adapters":
        return None
    return f"{parts[2]}.{parts[3]}"


def _violation(source: str, target: str) -> str | None:
    src_layer, dst_layer = _layer(source), _layer(target)
    if src_layer is None or dst_layer is None:
        return None
    if src_layer not in ALLOWED:
        return f"layer {src_layer!r} is not in the layering rule"
    if src_layer == dst_layer:
        if src_layer == "adapters" and _adapter(source) != _adapter(target):
            if _adapter(source) == ADAPTER_COMMON:
                return "adapters.common never imports an adapter"
            if _adapter(target) != ADAPTER_COMMON:
                return "an adapter never imports another adapter"
        return None
    if dst_layer not in ALLOWED[src_layer]:
        return f"{src_layer} may not import {dst_layer}"
    return None


def _packages(directory: Path) -> set[str]:
    return {p.name for p in directory.iterdir() if p.is_dir() and p.name != "__pycache__"}


class TestLayeringRule:
    def test_given_the_source_tree_when_every_import_is_read_then_none_crosses_a_layer(
        self,
    ) -> None:
        problems: list[str] = []
        for path in sorted(ROOT.rglob("*.py")):
            source = _module_name(path)
            for line, target in _imports(path):
                reason = _violation(source, target)
                if reason:
                    rel = path.relative_to(ROOT.parents[1])
                    problems.append(f"{rel}:{line}: imports {target} ({reason})")
        assert problems == []

    def test_given_the_packages_on_disk_when_compared_with_the_rule_then_they_are_the_same(
        self,
    ) -> None:
        assert _packages(ROOT) == set(ALLOWED)
        assert _packages(ROOT / "adapters") == {*ADAPTER_GROUPS, ADAPTER_COMMON}

    def test_given_every_package_folder_when_listed_then_each_has_init_and_claude_md(
        self,
    ) -> None:
        folders = [ROOT / layer for layer in ALLOWED]
        folders += [ROOT / "adapters" / group for group in (*ADAPTER_GROUPS, ADAPTER_COMMON)]
        missing = [
            f"{folder.name}/{name}"
            for folder in folders
            for name in ("__init__.py", "CLAUDE.md")
            if not (folder / name).is_file()
        ]
        assert missing == []

    def test_given_core_when_it_imports_any_layer_then_it_is_a_violation(self) -> None:
        for layer in ("engine", "strategies", "services", "adapters", "steering", "api"):
            assert _violation(f"{PKG}.core.types", f"{PKG}.{layer}.x") == (
                f"core may not import {layer}"
            )

    def test_given_a_lower_layer_when_it_imports_core_then_it_is_allowed(self) -> None:
        for layer in ("engine", "strategies", "services", "adapters", "steering", "api"):
            assert _violation(f"{PKG}.{layer}.x", f"{PKG}.core.types") is None

    def test_given_the_peer_layers_when_one_imports_another_then_it_is_a_violation(self) -> None:
        peers = ("engine", "strategies", "services", "adapters")
        for source in peers:
            for target in peers:
                if source != target:
                    assert _violation(f"{PKG}.{source}.x", f"{PKG}.{target}.y") == (
                        f"{source} may not import {target}"
                    )

    def test_given_steering_when_it_imports_then_adapters_and_api_are_refused(self) -> None:
        for layer in ("core", "engine", "strategies", "services"):
            assert _violation(f"{PKG}.steering.workflow", f"{PKG}.{layer}.x") is None
        assert _violation(f"{PKG}.steering.workflow", f"{PKG}.adapters.targets.fake") == (
            "steering may not import adapters"
        )
        assert _violation(f"{PKG}.steering.workflow", f"{PKG}.api.cli") == (
            "steering may not import api"
        )

    def test_given_api_when_it_imports_any_layer_then_it_is_allowed(self) -> None:
        for layer in ("core", "engine", "strategies", "services", "adapters", "steering"):
            assert _violation(f"{PKG}.api.cli", f"{PKG}.{layer}.x") is None

    def test_given_an_adapter_when_it_imports_another_adapter_then_it_is_a_violation(
        self,
    ) -> None:
        refused = "an adapter never imports another adapter"
        fake_target = f"{PKG}.adapters.targets.fake"
        assert _violation(fake_target, f"{PKG}.adapters.benchmarks.fake") == refused
        assert _violation(fake_target, f"{PKG}.adapters.targets.other") == refused
        assert _violation(f"{PKG}.adapters.benchmarks.lab.judge", fake_target) == refused

    def test_given_an_adapter_package_when_it_imports_its_own_module_then_it_is_allowed(
        self,
    ) -> None:
        assert (
            _violation(
                f"{PKG}.adapters.benchmarks.lab.judge", f"{PKG}.adapters.benchmarks.lab.task"
            )
            is None
        )

    def test_given_the_shared_folder_when_an_adapter_imports_it_then_it_is_allowed(self) -> None:
        common = f"{PKG}.adapters.common.docx"
        assert _violation(f"{PKG}.adapters.targets.hermes.adapter", common) is None
        assert _violation(f"{PKG}.adapters.benchmarks.fake", common) is None
        assert _violation(common, f"{PKG}.adapters.common.trace") is None
        assert _violation(common, f"{PKG}.core.types") is None

    def test_given_the_shared_folder_when_it_imports_an_adapter_then_it_is_a_violation(
        self,
    ) -> None:
        refused = "adapters.common never imports an adapter"
        common = f"{PKG}.adapters.common.trace"
        assert _violation(common, f"{PKG}.adapters.targets.fake") == refused
        assert _violation(common, f"{PKG}.adapters.benchmarks.lab.judge") == refused
        assert _violation(common, f"{PKG}.services.metering") == (
            "adapters may not import services"
        )

    def test_given_the_composition_root_when_its_imports_are_read_then_it_names_no_adapter(
        self,
    ) -> None:
        named = [
            name
            for _, name in _imports(COMPOSITION_ROOT)
            if _layer(name) == "adapters" and _adapter(name) != ADAPTER_COMMON
        ]
        assert named == []

    def test_given_the_composition_root_when_its_imports_are_read_then_it_imports_no_steering(
        self,
    ) -> None:
        assert [name for _, name in _imports(COMPOSITION_ROOT) if _layer(name) == "steering"] == []

    def test_given_the_composition_root_when_its_text_is_read_then_no_adapter_module_is_in_it(
        self,
    ) -> None:
        text = COMPOSITION_ROOT.read_text(encoding="utf-8")
        adapters = sorted(
            f"{group}.{path.stem if path.is_file() else path.name}"
            for group in ADAPTER_GROUPS
            for path in (ROOT / "adapters" / group).iterdir()
            if path.name not in ("__init__.py", "__pycache__", "CLAUDE.md")
        )
        assert "targets.fake" in adapters and "targets.hermes" in adapters
        assert [name for name in adapters if f"adapters.{name}" in text] == []
