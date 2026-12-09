"""Run a loopback demo action with an explicit public-cloud JSON configuration."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from support.azure_context import REQUIRED_VALUES, validate_values


ROOT = Path(__file__).resolve().parents[1]


def _unique_settings(pairs):
    values = {}
    for key, value in pairs:
        if key in values:
            raise ValueError(f"Duplicate configuration setting: {key}")
        values[key] = value
    return values


def load_configuration(path) -> dict[str, str]:
    """Read only the supplied JSON file; never discover or merge target settings."""
    try:
        values = json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=_unique_settings)
    except (OSError, UnicodeError) as exc:
        raise ValueError("Cannot read configuration file") from exc
    except json.JSONDecodeError as exc:
        raise ValueError("Invalid configuration JSON") from exc
    if not isinstance(values, dict):
        raise ValueError("Configuration JSON must be an object")
    return validate_values(values)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", nargs="?", choices=("serve", "configure", "upload-only", "search-settings", "evaluate"), default="serve")
    parser.add_argument("--config", required=True, help="Explicit JSON configuration file (Azure public cloud only)")
    parser.add_argument("--replace-existing", action="store_true", help="Allow configure to replace existing demo definitions")
    parser.add_argument("--baseline", action="store_true", help="Evaluate retrieval without semantic reranking")
    parser.add_argument("--suite", choices=("all", "development", "validation"))
    parser.add_argument("--output", help="Write an evaluation report to this explicit path instead of stdout")
    args = parser.parse_args()
    if args.action != "evaluate" and (args.baseline or args.suite is not None or args.output is not None):
        parser.error("--baseline, --suite and --output are only supported with evaluate")
    if args.replace_existing and args.action != "configure":
        parser.error("--replace-existing is only supported with configure")
    values = load_configuration(args.config)
    module_name = "app.main" if args.action == "serve" else "demo.configure_search"
    if args.action == "evaluate":
        module_name = "demo.evaluate_search"
    command = [sys.executable, "-u", "-m", module_name]
    if args.action == "upload-only":
        command.append("--data-only")
    elif args.action == "search-settings":
        command.append("--settings-only")
    elif args.action == "configure" and args.replace_existing:
        command.append("--replace-existing")
    elif args.action == "evaluate":
        command.extend(["--suite", args.suite or "all"])
        if args.baseline:
            command.append("--baseline")
        if args.output is not None:
            command.extend(["--output", args.output])
    return subprocess.run(command, cwd=ROOT, env={**os.environ, **values}, check=False).returncode


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (RuntimeError, ValueError, OSError) as exc:
        print(f"Cannot start the demo: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
