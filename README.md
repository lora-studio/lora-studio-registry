# LoRA Studio Registry

Declarative, data-only catalog of base models and community training presets for [LoRA Studio](https://github.com/lora-studio/lora-studio).

## Published Catalog

- Index JSON: `https://lora-studio.github.io/registry/index.json`
- Schemas:
  - `https://lora-studio.github.io/registry/schemas/model.schema.json`
  - `https://lora-studio.github.io/registry/schemas/preset.schema.json`
  - `https://lora-studio.github.io/registry/schemas/dataset_model.schema.json`

## Directory Layout

- `models/<id>.json` — Declarative base model definitions consumed directly by LoRA Studio (no app code changes required).
- `presets/<id>.json` — Curated community LoRA training presets.
- `dataset_models/<id>.json` — Declarative Dataset Studio worker models (VLM captioners, WD14 taggers, YOLO auto-crop detectors, Spandrel upscalers) used for hardware compatibility report validation.
- `schemas/` — JSON Schema (Draft 2020-12) definitions used in CI validation.
- `scripts/build_index.py` — Validates all JSON entries and builds `dist/index.json`.

## Contributing

1. Add or update a JSON file under `models/` or `presets/`.
   The filename must match `<id>.json`.
2. Validate locally:
   ```bash
   pip install jsonschema
   python scripts/build_index.py --check
   ```
3. Open a pull request. CI automatically validates all entries against the JSON Schemas.
4. Once merged to `main`, GitHub Actions rebuilds and publishes `index.json` to GitHub Pages.
