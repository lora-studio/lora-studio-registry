# AGENTS.md

> [!WARNING]
> Keep changes small, declarative, and focused. If a requested change breaks schema compatibility with `lora-studio/lora-studio`, stop and confirm with the user first.

## Meta & Language

- Write all manifests, scripts, documentation, and commit messages in **English**. Respond to the user in **Russian** unless the user switches languages.

## Git Workflow

1. **Conventional Branches**: Use `<type>/<short-kebab-description>` (`feat`, `fix`, `chore`, `docs`, `ci`, `refactor`, `test`).
2. **Conventional Commits & PR Titles**: Format `<type>(<scope>): <concise imperative summary>`. This data-only repo intentionally has no `lefthook` or Node toolchain; PR titles are validated automatically by GitHub Actions (`.github/workflows/validate.yml`).
3. **Safety**: Never force-push (`git push --force`) and never merge PRs (`gh pr merge` is forbidden). Prefer feature branches and pull requests once the initial repository baseline is established.

## Schema & Security Invariants

- **Data-only repository**: Do not add executable plugin code or user-facing runtime binaries here.
- **Sync schemas carefully**: Never make breaking changes to `schemas/*.schema.json` without updating `lora-studio/backend/src/backend/runners/schemas.py` and `SUPPORTED_CATALOG_SCHEMA_VERSION` in `registry.py`.
- **Reserved IDs**: Never add the `"custom"` placeholder model to `models/`.
- **No path hijacking**: Never put `"name_or_path"` inside `toolkit.model_kwargs` or `"folder_path"` inside `toolkit.dataset_kwargs`.
- **Safe Hugging Face repos**: Non-empty `hf_repo` values must match `org/repo` (no `..`, `:`, or `\`).
- **Filename matches ID**: Every manifest in `models/`, `presets/`, and `compatibility/` must be named `<id>.json`, encoded in UTF-8, and end with a trailing newline.
- **Cross-references**: `presets[].target_models` and `compatibility[].model_id` must reference an existing file in `models/`.

## Verification

- Run before every commit:
  ```bash
  uv run --with jsonschema python scripts/build_index.py --check
  ```
- When building locally to inspect `dist/index.json`:
  ```bash
  uv run --with jsonschema python scripts/build_index.py
  ```

## Protected Zones (Ask Before Touching)

- `.github/workflows/*`
- `schemas/*.schema.json` (breaking changes)
- Destructive Git actions (`git push --force`, `git reset --hard`, `gh pr merge`)
