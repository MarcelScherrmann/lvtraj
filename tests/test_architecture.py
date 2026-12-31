"""Module boundaries. A new import between modules is a design decision, so it has to be added here on purpose."""
import ast

import pytest

from conftest import ROOT

ALLOWED_IMPORTS = {
    "__init__": set(),
    "__main__": {"config", "guess", "ocp", "problem", "report", "solution"},
    "case": set(),
    "conditions": {"case", "masses", "models", "ocp"},
    "config": {"case"},
    "guess": {"case", "models", "ocp"},
    "limits": {"case", "models", "ocp"},
    "masses": {"case"},
    "models": set(),
    "ocp": set(),
    "phases": {"case"},
    "problem": {"case", "conditions", "guess", "limits", "masses", "models", "ocp", "phases", "provenance", "verify"},
    "provenance": {"__version__"},
    "report": {"models", "verify"},
    "solution": {"config", "ocp", "problem"},
    "verify": {"models"},
}
SHARED_BY_BOTH_DYNAMICS = {"F", "G0", "J2", "MU", "OMEGA", "RE", "us76"}


def package_imports(source):
    """Modules of the package that the source imports, at any depth and in any spelling."""
    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found |= {alias.name.split(".")[1] for alias in node.names if alias.name.startswith("lvtraj.")}
        elif isinstance(node, ast.ImportFrom) and node.module in (None, "lvtraj"):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and (node.level or node.module.startswith("lvtraj.")):
            found.add(node.module.removeprefix("lvtraj.").split(".")[0])
    return found


def test_every_module_is_listed():
    assert {path.stem for path in (ROOT / "lvtraj").glob("*.py")} == set(ALLOWED_IMPORTS)


@pytest.mark.parametrize("module", ALLOWED_IMPORTS)
def test_module_imports_only_what_is_allowed(module):
    assert package_imports((ROOT / f"lvtraj/{module}.py").read_text()) <= ALLOWED_IMPORTS[module]


@pytest.mark.parametrize("statement", [
    "from . import problem", "from .problem import Mission", "from lvtraj import problem", "import lvtraj.problem",
    "from lvtraj.problem import Mission", "def solve():\n    from .problem import Mission"])
def test_forbidden_import_is_found_in_any_spelling(statement):
    assert package_imports(statement) == {"problem"}


def names_used_from_models(source):
    tree = ast.parse(source)
    imported = {alias.name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module == "models"
                for alias in node.names}
    return imported | {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)
                       and isinstance(node.value, ast.Name) and node.value.id in ("M", "models")}


def test_second_dynamics_share_only_constants_and_atmosphere():
    """verify.py checks models.rhs, so it must not use the equations it is supposed to check."""
    assert names_used_from_models((ROOT / "lvtraj/verify.py").read_text()) <= SHARED_BY_BOTH_DYNAMICS
