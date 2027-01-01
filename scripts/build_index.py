#!/usr/bin/env python3
"""Validate all LoRA Studio registry manifests and build dist/index.json."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
SCHEMAS_DIR = ROOT / "schemas"
DIST_DIR = ROOT / "dist"
SCHEMA_VERSION = 1

_HF_REPO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")
_RESERVED_MODEL_IDS = frozenset({"custom"})
_RESERVED_DATASET_MODEL_IDS = frozenset({"custom", "heuristic", "lanczos"})


def _load_json(path: Path) -> tuple[Any, str]:
    raw_text = path.read_text(encoding="utf-8")
    return json.loads(raw_text), raw_text


def _load_validator(schema_name: str) -> Draft202012Validator:
    schema_path = SCHEMAS_DIR / schema_name
    schema, _ = _load_json(schema_path)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def _is_valid_hf_repo(value: str) -> bool:
    if not value:
        return True
    if ".." in value or ":" in value or "\\" in value:
        return False
    return bool(_HF_REPO_RE.match(value))


def _check_model_security(rel: Path, data: dict[str, Any]) -> list[str]:
    errs: list[str] = []
    model_id = data.get("id")
    if isinstance(model_id, str) and model_id.lower() in _RESERVED_MODEL_IDS:
        errs.append(f"{rel}: reserved model id '{model_id}' is not allowed in models/")

    hf_repo = data.get("hf_repo", "")
    if isinstance(hf_repo, str) and not _is_valid_hf_repo(hf_repo):
        errs.append(f"{rel}: invalid hf_repo '{hf_repo}' (expected org/repo)")

    toolkit = data.get("toolkit")
    if isinstance(toolkit, dict):
        model_kwargs = toolkit.get("model_kwargs")
        if isinstance(model_kwargs, dict) and "name_or_path" in model_kwargs:
            errs.append(f"{rel}: 'name_or_path' is forbidden inside toolkit.model_kwargs")
        dataset_kwargs = toolkit.get("dataset_kwargs")
        if isinstance(dataset_kwargs, dict) and "folder_path" in dataset_kwargs:
            errs.append(f"{rel}: 'folder_path' is forbidden inside toolkit.dataset_kwargs")
    return errs


def _check_dataset_model_security(rel: Path, data: dict[str, Any]) -> list[str]:
    errs: list[str] = []
    model_id = data.get("id")
    if isinstance(model_id, str) and model_id.lower() in _RESERVED_DATASET_MODEL_IDS:
        errs.append(f"{rel}: reserved dataset model id '{model_id}' is not allowed in dataset_models/")

    hf_repo = data.get("hf_repo", "")
    if isinstance(hf_repo, str) and not _is_valid_hf_repo(hf_repo):
        errs.append(f"{rel}: invalid hf_repo '{hf_repo}' (expected org/repo)")

    filename = data.get("filename")
    if isinstance(filename, str) and (".." in filename or ":" in filename or "\\" in filename):
        errs.append(f"{rel}: unsafe filename '{filename}'")

    runtime = data.get("runtime")
    if isinstance(runtime, dict):
        mlx_repo = runtime.get("mlx_hf_repo")
        if isinstance(mlx_repo, str) and not _is_valid_hf_repo(mlx_repo):
            errs.append(
                f"{rel}: invalid runtime.mlx_hf_repo '{mlx_repo}' (expected org/repo)"
            )
    return errs


def _validate_collection(
    folder_name: str,
    schema_name: str,
) -> tuple[list[dict[str, Any]], list[str]]:
    folder = ROOT / folder_name
    validator = _load_validator(schema_name)
    entries: list[dict[str, Any]] = []
    errors: list[str] = []
    seen_ids: set[str] = set()

    if not folder.is_dir():
        return entries, [f"Missing directory: {folder_name}/"]

    for path in sorted(folder.glob("*.json")):
        rel = path.relative_to(ROOT)
        try:
            data, raw_text = _load_json(path)
        except UnicodeDecodeError as exc:
            errors.append(f"{rel}: invalid UTF-8 encoding ({exc})")
            continue
        except json.JSONDecodeError as exc:
            errors.append(f"{rel}: invalid JSON ({exc})")
            continue

        if raw_text and not raw_text.endswith("\n"):
            errors.append(f"{rel}: file must end with a trailing newline")

        if not isinstance(data, dict):
            errors.append(f"{rel}: expected a JSON object")
            continue

        for err in sorted(validator.iter_errors(data), key=lambda e: list(e.path)):
            loc = ".".join(str(p) for p in err.path) or "<root>"
            errors.append(f"{rel} [{loc}]: {err.message}")

        entry_id = data.get("id")
        if isinstance(entry_id, str):
            if path.stem != entry_id:
                errors.append(f"{rel}: filename stem '{path.stem}' must match id '{entry_id}'")
            if entry_id in seen_ids:
                errors.append(f"{rel}: duplicate id '{entry_id}' in {folder_name}/")
            seen_ids.add(entry_id)

        if folder_name == "models":
            errors.extend(_check_model_security(rel, data))
        elif folder_name == "dataset_models":
            errors.extend(_check_dataset_model_security(rel, data))

        entries.append(data)

    return entries, errors


def _git_commit() -> str | None:
    env_sha = os.environ.get("GITHUB_SHA", "").strip()
    if env_sha:
        return env_sha[:12]
    try:
        res = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        return res.stdout.strip() or None if res.returncode == 0 else None
    except OSError:
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Validate manifests only without writing dist/.",
    )
    args = parser.parse_args()

    models, model_errors = _validate_collection("models", "model.schema.json")
    presets, preset_errors = _validate_collection("presets", "preset.schema.json")
    dataset_models, dataset_model_errors = _validate_collection(
        "dataset_models", "dataset_model.schema.json"
    )

    errors = [*model_errors, *preset_errors, *dataset_model_errors]
    known_model_ids = {m["id"] for m in models if isinstance(m.get("id"), str)}

    for preset in presets:
        for target_id in preset.get("target_models", []):
            if target_id not in known_model_ids:
                errors.append(
                    f"presets/{preset.get('id')}.json: unknown target_model '{target_id}'"
                )

    if errors:
        print("Validation failed:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print(
        f"Validated {len(models)} models, {len(presets)} presets, "
        f"and {len(dataset_models)} dataset models."
    )
    if args.check:
        return 0

    if DIST_DIR.exists():
        shutil.rmtree(DIST_DIR)
    (DIST_DIR / "schemas").mkdir(parents=True, exist_ok=True)

    index_payload = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": datetime.now(UTC).isoformat(),
        "source_repo": "lora-studio/registry",
        "source_commit": _git_commit(),
        "models": models,
        "presets": presets,
        "dataset_models": dataset_models,
    }
    (DIST_DIR / "index.json").write_text(
        json.dumps(index_payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    for schema_file in sorted(SCHEMAS_DIR.glob("*.schema.json")):
        shutil.copy2(schema_file, DIST_DIR / "schemas" / schema_file.name)

    (DIST_DIR / ".nojekyll").write_text("", encoding="utf-8")
    (DIST_DIR / "index.html").write_text(
        """<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>LoRA Studio Registry</title>
  </head>
  <body>
    <h1>LoRA Studio Registry</h1>
    <ul>
      <li><a href="./index.json">index.json</a></li>
      <li><a href="./schemas/model.schema.json">schemas/model.schema.json</a></li>
      <li><a href="./schemas/preset.schema.json">schemas/preset.schema.json</a></li>
      <li><a href="./schemas/dataset_model.schema.json">schemas/dataset_model.schema.json</a></li>
    </ul>
  </body>
</html>
""",
        encoding="utf-8",
    )
    print(f"Wrote {DIST_DIR / 'index.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
