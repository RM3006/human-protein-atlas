import argparse
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DBT_CI_VARS = '{"source_root": "models/fixtures/bronze"}'
DBT_MODULE_PREFIX = ("-W", "ignore::RuntimeWarning:runpy", "-m", "dbt.cli.main")


@dataclass(frozen=True)
class CheckStep:
    """Single verification command belonging to a check group."""

    name: str
    group: str
    python_args: tuple[str, ...]
    env_defaults: tuple[tuple[str, str], ...] = ()


STEPS: tuple[CheckStep, ...] = (
    CheckStep("ruff check", "py", ("-m", "ruff", "check", ".")),
    CheckStep("ruff format", "py", ("-m", "ruff", "format", "--check", ".")),
    CheckStep("pyright", "py", ("-m", "pyright")),
    CheckStep(
        "pytest",
        "py",
        ("-m", "pytest"),
        env_defaults=(("MODAL_CONFIG_PATH", str(REPO_ROOT / ".pytest_cache" / "modal.toml")),),
    ),
    CheckStep(
        "dbt parse (ci)",
        "dbt",
        (
            *DBT_MODULE_PREFIX,
            "parse",
            "--project-dir",
            "models",
            "--profiles-dir",
            "models",
            "--target",
            "ci",
        ),
    ),
    CheckStep(
        "dbt build (ci)",
        "dbt",
        (
            *DBT_MODULE_PREFIX,
            "build",
            "--project-dir",
            "models",
            "--profiles-dir",
            "models",
            "--target",
            "ci",
            "--vars",
            DBT_CI_VARS,
            "--exclude",
            "tag:real_data",
        ),
    ),
)


def _parse_args(argv: list[str]) -> argparse.Namespace:
    """Parse CLI flags controlling which verification groups execute."""
    parser = argparse.ArgumentParser(
        description="Run the Protein Atlas local and CI verification gate."
    )
    parser.add_argument("--py", action="store_true", help="Run only Python checks.")
    parser.add_argument("--dbt", action="store_true", help="Run only dbt CI checks.")
    parser.add_argument(
        "-x",
        "--fail-fast",
        action="store_true",
        help="Stop immediately after the first failed step.",
    )
    return parser.parse_args(argv)


def _select_steps(args: argparse.Namespace) -> list[CheckStep]:
    """Return the ordered steps matching the requested CLI flags."""
    if not args.py and not args.dbt:
        return list(STEPS)
    selected_groups: set[str] = set()
    if args.py:
        selected_groups.add("py")
    if args.dbt:
        selected_groups.add("dbt")
    return [step for step in STEPS if step.group in selected_groups]


def main(argv: list[str] | None = None) -> int:
    """Execute selected verification steps and emit a compact pass/fail summary."""
    # 1. Parse flags and select the target verification steps.
    args = _parse_args(sys.argv[1:] if argv is None else argv)
    selected = _select_steps(args)
    results: list[tuple[str, bool, float]] = []

    # 2. Run each step via sys.executable from the repository root to avoid Windows trampolines.
    for step in selected:
        sys.stdout.write(f"\n==> {step.name}\n")
        sys.stdout.flush()
        step_env = os.environ.copy()
        for key, value in step.env_defaults:
            step_env.setdefault(key, value)
        start = time.perf_counter()
        completed = subprocess.run(
            [sys.executable, *step.python_args],
            cwd=REPO_ROOT,
            env=step_env,
            check=False,
        )
        elapsed = time.perf_counter() - start
        passed = completed.returncode == 0
        results.append((step.name, passed, elapsed))
        if not passed and args.fail_fast:
            break

    # 3. Emit the summary table and return a non-zero exit code if any step failed.
    sys.stdout.write("\n--- Verification Summary ---\n")
    all_passed = True
    for name, passed, elapsed in results:
        status = "PASS" if passed else "FAIL"
        sys.stdout.write(f"  [{status}] {name:<16} ({elapsed:.2f}s)\n")
        if not passed:
            all_passed = False
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
