import re
import tomllib
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import NormalizedName, canonicalize_name
from packaging.version import Version

REPO_ROOT = Path(__file__).resolve().parents[3]
UI_REQUIREMENTS_PATH = REPO_ROOT / "apps" / "ui" / "requirements.txt"
PYPROJECT_PATH = REPO_ROOT / "pyproject.toml"
UV_LOCK_PATH = REPO_ROOT / "uv.lock"

EXACT_PIN_RE = re.compile(r"^([A-Za-z0-9_.-]+)==([^\s#]+)$")
REQUIRED_UI_PACKAGES: frozenset[NormalizedName] = frozenset(
    canonicalize_name(name) for name in ("streamlit", "plotly", "duckdb", "streamlit-searchbox")
)


def _parse_ui_requirements(path: Path) -> dict[NormalizedName, Version]:
    """Parse pinned package versions from apps/ui/requirements.txt."""
    pins: dict[NormalizedName, Version] = {}
    for line_no, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        # 1. Strip inline comments and whitespace before inspecting each entry.
        line = raw_line.split("#", maxsplit=1)[0].strip()
        if not line:
            continue
        # 2. Enforce exact == pins so Streamlit Cloud builds stay deterministic.
        match = EXACT_PIN_RE.match(line)
        assert match is not None, f"{path.name}:{line_no} must use an exact '==' pin, got: {line!r}"
        name = canonicalize_name(match.group(1))
        assert name not in pins, f"Duplicate package in {path.name}: {name}"
        pins[name] = Version(match.group(2))
    return pins


def _load_pyproject_dependencies(path: Path) -> dict[NormalizedName, Requirement]:
    """Load top-level [project].dependencies from pyproject.toml."""
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    raw_deps = data["project"]["dependencies"]
    deps: dict[NormalizedName, Requirement] = {}
    for spec in raw_deps:
        req = Requirement(str(spec))
        deps[canonicalize_name(req.name)] = req
    return deps


def _load_uv_lock_versions(path: Path) -> dict[NormalizedName, Version]:
    """Load all resolved package versions from uv.lock."""
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    versions: dict[NormalizedName, Version] = {}
    for pkg in data.get("package", []):
        raw_version = pkg.get("version")
        if raw_version is None:
            continue
        versions[canonicalize_name(str(pkg["name"]))] = Version(str(raw_version))
    return versions


def test_ui_requirements_pinned_and_synced_with_pyproject() -> None:
    """Ensure apps/ui/requirements.txt matches uv.lock and satisfies pyproject.toml."""
    # 1. Load pinned UI requirements, pyproject constraints, and locked package versions.
    ui_pins = _parse_ui_requirements(UI_REQUIREMENTS_PATH)
    pyproject_deps = _load_pyproject_dependencies(PYPROJECT_PATH)
    locked_versions = _load_uv_lock_versions(UV_LOCK_PATH)

    # 2. Verify all mandatory UI runtime packages are listed in requirements.txt.
    missing_core = sorted(REQUIRED_UI_PACKAGES - ui_pins.keys())
    assert not missing_core, f"Missing required UI packages in requirements.txt: {missing_core}"

    # 3. Verify every pinned UI package matches uv.lock exactly and satisfies pyproject.toml.
    for pkg_name, pinned_version in ui_pins.items():
        assert pkg_name in locked_versions, (
            f"Package '{pkg_name}' in apps/ui/requirements.txt is not present in uv.lock"
        )
        locked_version = locked_versions[pkg_name]
        assert pinned_version == locked_version, (
            f"Lockfile mismatch for '{pkg_name}': "
            f"apps/ui/requirements.txt pins {pinned_version}, "
            f"but uv.lock resolves {locked_version}"
        )
        if pkg_name in pyproject_deps:
            specifier = pyproject_deps[pkg_name].specifier
            assert specifier.contains(pinned_version, prereleases=True), (
                f"Version mismatch for '{pkg_name}': "
                f"apps/ui/requirements.txt pins {pinned_version}, "
                f"but pyproject.toml requires '{pyproject_deps[pkg_name]}'"
            )
