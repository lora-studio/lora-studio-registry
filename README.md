# LoRA Studio Registry

Declarative, data-only catalog of base models, community training presets, and hardware compatibility entries for [LoRA Studio](https://github.com/lora-studio/lora-studio).

## Published Catalog

- Index JSON: `https://lora-studio.github.io/lora-studio-registry/index.json`
- Schemas:
  - `https://lora-studio.github.io/lora-studio-registry/schemas/model.schema.json`
  - `https://lora-studio.github.io/lora-studio-registry/schemas/preset.schema.json`
  - `https://lora-studio.github.io/lora-studio-registry/schemas/compatibility.schema.json`

## Directory Layout

- `models/<id>.json` — Declarative base model definitions consumed directly by LoRA Studio (no app code changes required).
- `presets/<id>.json` — Curated community LoRA training presets.
- `compatibility/<id>.json` — Hardware compatibility reports (GPU / VRAM / backend / model / status) for future diagnostics and matrix display.
- `schemas/` — JSON Schema (Draft 2020-12) definitions used in CI validation.
- `scripts/build_index.py` — Validates all JSON entries and builds `dist/index.json`.

## Contributing

1. Add or update a JSON file under `models/`, `presets/`, or `compatibility/`.
   The filename must match `<id>.json`.
2. Validate locally:
   ```bash
   pip install jsonschema
   python scripts/build_index.py --check
   ```
3. Open a pull request. CI automatically validates all entries against the JSON Schemas.
4. Once merged to `main`, GitHub Actions rebuilds and publishes `index.json` to GitHub Pages.

### Automated Hardware Report Import

Maintainers can import a validated `compatibility` issue into a PR automatically:

1. Apply the `approved` label to an issue labeled `compatibility` (or run **Actions → Import Hardware Report** manually with the issue number).
2. The workflow parses the issue form into `compatibility/<id>.json`, runs `python scripts/build_index.py --check`, and opens a PR referencing `Closes #<N>` (or posts validation errors back to the issue).

One-time repository setup:

- Create the `approved` label in GitHub.
- Enable **Settings → Actions → General → Workflow permissions → Allow GitHub Actions to create and approve pull requests**.
