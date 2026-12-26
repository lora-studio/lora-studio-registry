#!/usr/bin/env python3
"""Parse a GitHub Hardware Compatibility Report issue into compatibility/<id>.json."""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_VERSION = 1

_HEADING_RE = re.compile(r"^###[ \t]+(.+?)[ \t]*$", re.MULTILINE)
_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$")
_TOKEN_RE = re.compile(r"[a-z0-9]+")
_VRAM_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*(?:gb)?$", re.IGNORECASE)

_BOOL_QUANTIZE_RE = re.compile(r"\bquantize\s*=\s*(true|false)\b", re.IGNORECASE)
_BOOL_LOW_VRAM_RE = re.compile(r"\blow_vram\s*=\s*(true|false)\b", re.IGNORECASE)
_RES_LIST_RE = re.compile(r"\bresolution\s*=\s*\[([0-9,\s]+)\]", re.IGNORECASE)
_RES_SINGLE_RE = re.compile(r"\bresolution\s*=\s*(\d{2,4})\b", re.IGNORECASE)
_BATCH_SIZE_RE = re.compile(r"\bbatch_size\s*=\s*(\d+)\b", re.IGNORECASE)
_STEPS_PER_SEC_RE = re.compile(
    r"(?:^|[\s,;])steps(?:/s|_per_sec)\s*=\s*(\d+(?:\.\d+)?)\b",
    re.IGNORECASE,
)
_RAM_GB_RE = re.compile(r"\bram_gb\s*=\s*(\d+(?:\.\d+)?)\b", re.IGNORECASE)
_APP_VERSION_RE = re.compile(r"\bapp_version\s*=\s*([A-Za-z0-9._+-]{1,40})")
_COMMIT_RE = re.compile(r"\bai_toolkit_commit\s*=\s*([A-Za-z0-9._-]{1,64})")

_SECTION_MAP = {
    "gpu name": "gpu_name",
    "gpu vendor": "gpu_vendor",
    "vram / unified memory (gb)": "vram_gb",
    "os": "os",
    "training backend": "backend",
    "model id": "model_id",
    "result status": "status",
    "settings & notes": "details",
}

_ALLOWED_VENDORS = frozenset({"nvidia", "amd", "apple", "cpu"})
_ALLOWED_OS = frozenset({"windows", "linux", "macos"})
_ALLOWED_BACKENDS = frozenset({"ai-toolkit", "mflux", "remote"})
_ALLOWED_STATUSES = frozenset({"verified", "partial", "oom", "unsupported"})
_VENDOR_PREFIXES = frozenset({"nvidia", "geforce", "amd", "radeon"})
_MAX_ID_LEN = 64
_MAX_NOTES_LEN = 600


def _strip_scalar(raw: str) -> str:
    value = raw.strip()
    if value.lower() == "_no response_":
        return ""
    if len(value) >= 2 and value[0] == "`" and value[-1] == "`":
        value = value[1:-1].strip()
    if value.lower() == "_no response_":
        return ""
    return value


def _parse_sections(body: str) -> dict[str, str]:
    normalized = body.replace("\r\n", "\n").replace("\r", "\n")
    matches = list(_HEADING_RE.finditer(normalized))
    sections: dict[str, str] = {}
    for idx, match in enumerate(matches):
        heading = match.group(1).strip().lower()
        key = _SECTION_MAP.get(heading)
        if not key:
            continue
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(normalized)
        content = normalized[start:end].strip()
        if content.lower() == "_no response_":
            content = ""
        sections[key] = content
    return sections


def _parse_number(raw: str) -> int | float:
    num = float(raw)
    if num.is_integer():
        return int(num)
    return round(num, 1)


def _slug_tokens(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


def _build_base_id(gpu_name: str, model_id: str) -> str:
    gpu_tokens = _slug_tokens(gpu_name)
    trimmed = list(gpu_tokens)
    while trimmed and trimmed[0] in _VENDOR_PREFIXES:
        trimmed.pop(0)
    if trimmed:
        gpu_tokens = trimmed
    gpu_slug = "-".join(gpu_tokens) or "gpu"
    model_slug = "-".join(_slug_tokens(model_id)) or "model"
    return f"{gpu_slug}-{model_slug}"


def _fit_id(base: str, suffix: str = "") -> str:
    clean_suffix = suffix.strip("-")
    if clean_suffix:
        budget = _MAX_ID_LEN - len(clean_suffix) - 1
        head = base[:budget].rstrip("-._")
        candidate = f"{head}-{clean_suffix}" if head else clean_suffix[:_MAX_ID_LEN]
    else:
        candidate = base[:_MAX_ID_LEN].rstrip("-._")
    if not candidate or not candidate[0].isalnum():
        candidate = f"hw-{candidate}"[:_MAX_ID_LEN].rstrip("-._")
    return candidate


def _resolve_unique_id(
    compat_dir: Path,
    base: str,
    os_name: str,
    backend: str,
    issue_number: int | None,
) -> str:
    candidates = [
        _fit_id(base),
        _fit_id(base, os_name),
        _fit_id(base, f"{os_name}-{backend}"),
    ]
    if issue_number is not None:
        candidates.append(_fit_id(base, f"issue-{issue_number}"))
    for candidate in candidates:
        if not (compat_dir / f"{candidate}.json").exists():
            return candidate
    prefix = f"issue-{issue_number}" if issue_number is not None else "report"
    counter = 2
    while True:
        candidate = _fit_id(base, f"{prefix}-{counter}")
        if not (compat_dir / f"{candidate}.json").exists():
            return candidate
        counter += 1


def _parse_details(details: str) -> dict[str, Any]:
    parsed: dict[str, Any] = {}
    if not details:
        return parsed

    if m := _BOOL_QUANTIZE_RE.search(details):
        parsed["quantize"] = m.group(1).lower() == "true"
    if m := _BOOL_LOW_VRAM_RE.search(details):
        parsed["low_vram"] = m.group(1).lower() == "true"

    if m := _RES_LIST_RE.search(details):
        items = [int(tok.strip()) for tok in m.group(1).split(",") if tok.strip().isdigit()]
        if items:
            parsed["resolution"] = items
    elif m := _RES_SINGLE_RE.search(details):
        parsed["resolution"] = [int(m.group(1))]

    if m := _BATCH_SIZE_RE.search(details):
        parsed["batch_size"] = int(m.group(1))
    if m := _STEPS_PER_SEC_RE.search(details):
        parsed["steps_per_sec"] = float(m.group(1))
    if m := _RAM_GB_RE.search(details):
        parsed["ram_gb"] = _parse_number(m.group(1))
    if m := _APP_VERSION_RE.search(details):
        parsed["app_version"] = m.group(1)
    if m := _COMMIT_RE.search(details):
        commit_val = m.group(1)
        parsed["ai_toolkit_commit"] = (
            None if commit_val.lower() in {"null", "none"} else commit_val
        )

    lines = [" ".join(line.split()) for line in details.splitlines() if line.strip()]
    notes = "; ".join(lines)
    if notes:
        if len(notes) > _MAX_NOTES_LEN:
            notes = notes[: _MAX_NOTES_LEN - 3].rstrip() + "..."
        parsed["notes"] = notes
    return parsed


def _load_validator(root: Path) -> Draft202012Validator:
    schema_path = root / "schemas" / "compatibility.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def build_compatibility_entry(
    issue: dict[str, Any],
    root: Path,
) -> tuple[dict[str, Any] | None, list[str]]:
    errors: list[str] = []
    issue_number = issue.get("number")
    if not isinstance(issue_number, int):
        issue_number = None

    if "pull_request" in issue and issue["pull_request"] is not None:
        label = f"#{issue_number}" if issue_number is not None else "issue"
        return None, [f"Target {label} is a pull request, not a hardware report issue."]

    body = issue.get("body")
    if not isinstance(body, str) or not body.strip():
        return None, ["Issue body is empty."]

    sections = _parse_sections(body)

    gpu_name = _strip_scalar(sections.get("gpu_name", ""))
    gpu_vendor = _strip_scalar(sections.get("gpu_vendor", "")).lower()
    vram_raw = _strip_scalar(sections.get("vram_gb", ""))
    os_name = _strip_scalar(sections.get("os", "")).lower()
    if os_name == "darwin":
        os_name = "macos"
    backend = _strip_scalar(sections.get("backend", "")).lower()
    model_id = _strip_scalar(sections.get("model_id", ""))
    status = _strip_scalar(sections.get("status", "")).lower()
    details = sections.get("details", "").strip()

    if not gpu_name:
        errors.append("Missing required field 'GPU Name'.")
    elif len(gpu_name) > 120:
        errors.append("Field 'GPU Name' exceeds 120 characters.")

    if gpu_vendor not in _ALLOWED_VENDORS:
        errors.append(
            f"Invalid 'GPU Vendor' value '{gpu_vendor}' "
            f"(expected one of: {', '.join(sorted(_ALLOWED_VENDORS))})."
        )

    vram_gb: int | float | None = None
    if not vram_raw:
        errors.append("Missing required field 'VRAM / Unified Memory (GB)'.")
    elif not (vram_match := _VRAM_RE.match(vram_raw)):
        errors.append(f"Invalid 'VRAM / Unified Memory (GB)' value '{vram_raw}'.")
    else:
        vram_gb = _parse_number(vram_match.group(1))
        if not (0 <= vram_gb <= 512):
            errors.append(f"Field 'VRAM / Unified Memory (GB)' out of range [0, 512]: {vram_gb}.")

    if os_name not in _ALLOWED_OS:
        errors.append(
            f"Invalid 'OS' value '{os_name}' (expected one of: {', '.join(sorted(_ALLOWED_OS))})."
        )

    if backend not in _ALLOWED_BACKENDS:
        errors.append(
            f"Invalid 'Training Backend' value '{backend}' "
            f"(expected one of: {', '.join(sorted(_ALLOWED_BACKENDS))})."
        )

    if not model_id:
        errors.append("Missing required field 'Model ID'.")
    elif model_id.lower() == "custom":
        errors.append("Model ID 'custom' is not supported in compatibility/.")
    elif not _ID_RE.match(model_id):
        errors.append(f"Invalid 'Model ID' format '{model_id}'.")
    elif not (root / "models" / f"{model_id}.json").is_file():
        errors.append(f"Unknown model_id '{model_id}' (missing models/{model_id}.json).")

    if status not in _ALLOWED_STATUSES:
        errors.append(
            f"Invalid 'Result Status' value '{status}' "
            f"(expected one of: {', '.join(sorted(_ALLOWED_STATUSES))})."
        )

    if errors:
        return None, errors

    assert vram_gb is not None
    base_id = _build_base_id(gpu_name, model_id)
    entry_id = _resolve_unique_id(
        root / "compatibility",
        base_id,
        os_name,
        backend,
        issue_number,
    )

    created_at = issue.get("created_at")
    if isinstance(created_at, str) and created_at.strip():
        reported_at = created_at.strip()[:64]
    else:
        reported_at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    entry: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "id": entry_id,
        "gpu_name": gpu_name,
        "gpu_vendor": gpu_vendor,
        "vram_gb": vram_gb,
        "os": os_name,
        "backend": backend,
        "model_id": model_id,
        "status": status,
        "reported_at": reported_at,
    }
    entry.update(_parse_details(details))

    validator = _load_validator(root)
    for err in sorted(validator.iter_errors(entry), key=lambda e: list(e.path)):
        loc = ".".join(str(p) for p in err.path) or "<root>"
        errors.append(f"Schema validation failed [{loc}]: {err.message}")

    if errors:
        return None, errors
    return entry, []


def _write_meta(path: Path | None, payload: dict[str, Any]) -> None:
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--issue-file", required=True, type=Path, help="Path to GitHub issue JSON.")
    parser.add_argument("--root", type=Path, default=ROOT, help="Registry repository root.")
    parser.add_argument("--write", action="store_true", help="Write compatibility/<id>.json.")
    parser.add_argument("--output-meta", type=Path, help="Write summary JSON for CI workflows.")
    args = parser.parse_args()

    try:
        issue = json.loads(args.issue_file.read_text(encoding="utf-8"))
        if not isinstance(issue, dict):
            raise ValueError("Issue payload must be a JSON object.")
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        errors = [f"Failed to read issue file: {exc}"]
        _write_meta(
            args.output_meta,
            {"ok": False, "id": None, "path": None, "pr_title": None, "errors": errors},
        )
        for err in errors:
            print(err, file=sys.stderr)
        return 1

    entry, errors = build_compatibility_entry(issue, args.root.resolve())
    if errors or entry is None:
        _write_meta(
            args.output_meta,
            {"ok": False, "id": None, "path": None, "pr_title": None, "errors": errors},
        )
        for err in errors:
            print(err, file=sys.stderr)
        return 1

    entry_id = entry["id"]
    rel_path = f"compatibility/{entry_id}.json"
    pr_title = f"feat(compatibility): add {entry_id} report"
    rendered = json.dumps(entry, indent=2, ensure_ascii=False) + "\n"

    if args.write:
        out_path = args.root.resolve() / rel_path
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")

    _write_meta(
        args.output_meta,
        {"ok": True, "id": entry_id, "path": rel_path, "pr_title": pr_title, "errors": []},
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
