#!/usr/bin/env python3
"""Unit tests for scripts/import_hardware_report.py."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from import_hardware_report import build_compatibility_entry

REPO_ROOT = Path(__file__).resolve().parents[1]

ISSUE_2_BODY = """### GPU Name

NVIDIA GeForce RTX 3070

### GPU Vendor

nvidia

### VRAM / Unified Memory (GB)

8

### OS

windows

### Training Backend

ai-toolkit

### Model ID

sdxl

### Result Status

verified

### Settings & Notes

quantize=true, low_vram=true, grad_ckpt=true, cache_te=false, preview_mode=post_training, resolution=[512], batch_size=1, grad_accum=1, rank=8/8, lr=0.0001, dtype=bf16, optimizer=adamw8bit
steps=300/300, steps/s=0.23, duration=23m 09s, last_loss=0.0117, checkpoints=2, artifact=true
ram_gb=15.8, cpu=20C/28T, python=3.14.7, app_version=1.9.0, ai_toolkit_commit=06b9f3fe, torch=2.11.0+cu128
env=Windows 11, CUDA 13.5, Driver 621.47, CC 8.6, bf16=true, fp8=false"""


class ImportHardwareReportTests(unittest.TestCase):
    def _make_root(self, tmp: str, model_ids: list[str] | None = None) -> Path:
        root = Path(tmp)
        (root / "schemas").mkdir()
        (root / "models").mkdir()
        (root / "compatibility").mkdir()
        shutil.copy2(
            REPO_ROOT / "schemas" / "compatibility.schema.json",
            root / "schemas" / "compatibility.schema.json",
        )
        for model_id in model_ids or ["sdxl", "flux-dev"]:
            (root / "models" / f"{model_id}.json").write_text("{}\n", encoding="utf-8")
        return root

    def test_issue_2_payload_parses_and_validates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._make_root(tmp)
            issue = {
                "number": 2,
                "title": "[HW] NVIDIA GeForce RTX 3070 / sdxl (verified)",
                "body": ISSUE_2_BODY,
                "created_at": "2026-12-26T03:55:41Z",
            }
            entry, errors = build_compatibility_entry(issue, root)
            self.assertEqual(errors, [])
            assert entry is not None
            self.assertEqual(entry["id"], "rtx-3070-sdxl")
            self.assertEqual(entry["gpu_name"], "NVIDIA GeForce RTX 3070")
            self.assertEqual(entry["gpu_vendor"], "nvidia")
            self.assertEqual(entry["vram_gb"], 8)
            self.assertEqual(entry["ram_gb"], 15.8)
            self.assertEqual(entry["os"], "windows")
            self.assertEqual(entry["backend"], "ai-toolkit")
            self.assertEqual(entry["model_id"], "sdxl")
            self.assertTrue(entry["quantize"])
            self.assertTrue(entry["low_vram"])
            self.assertEqual(entry["resolution"], [512])
            self.assertEqual(entry["batch_size"], 1)
            self.assertEqual(entry["status"], "verified")
            self.assertEqual(entry["steps_per_sec"], 0.23)
            self.assertEqual(entry["app_version"], "1.9.0")
            self.assertEqual(entry["ai_toolkit_commit"], "06b9f3fe")
            self.assertEqual(entry["reported_at"], "2026-12-26T03:55:41Z")
            self.assertIn("last_loss=0.0117", entry["notes"])

    def test_multi_res_normalization_and_no_response(self) -> None:
        body = """### GPU Name
`Apple M3 Max`

### GPU Vendor
`apple`

### VRAM / Unified Memory (GB)
24 GB

### OS
darwin

### Training Backend
mflux

### Model ID
flux-dev

### Result Status
partial

### Settings & Notes
_No response_
"""
        with tempfile.TemporaryDirectory() as tmp:
            root = self._make_root(tmp)
            entry, errors = build_compatibility_entry({"number": 9, "body": body}, root)
            self.assertEqual(errors, [])
            assert entry is not None
            self.assertEqual(entry["id"], "apple-m3-max-flux-dev")
            self.assertEqual(entry["vram_gb"], 24)
            self.assertEqual(entry["os"], "macos")
            self.assertEqual(entry["backend"], "mflux")
            self.assertNotIn("notes", entry)

        body_multi = body.replace(
            "_No response_",
            "resolution=[512, 768, 1024], batch_size=2, steps_per_sec=0.55, ai_toolkit_commit=null",
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = self._make_root(tmp)
            entry, errors = build_compatibility_entry({"number": 10, "body": body_multi}, root)
            self.assertEqual(errors, [])
            assert entry is not None
            self.assertEqual(entry["resolution"], [512, 768, 1024])
            self.assertEqual(entry["batch_size"], 2)
            self.assertEqual(entry["steps_per_sec"], 0.55)
            self.assertIsNone(entry["ai_toolkit_commit"])

    def test_collision_resolution_and_max_id_length(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._make_root(tmp)
            issue = {"number": 42, "body": ISSUE_2_BODY}
            compat_dir = root / "compatibility"
            (compat_dir / "rtx-3070-sdxl.json").write_text("{}\n", encoding="utf-8")
            entry, errors = build_compatibility_entry(issue, root)
            self.assertEqual(errors, [])
            assert entry is not None
            self.assertEqual(entry["id"], "rtx-3070-sdxl-windows")

            (compat_dir / "rtx-3070-sdxl-windows.json").write_text("{}\n", encoding="utf-8")
            entry2, errors2 = build_compatibility_entry(issue, root)
            self.assertEqual(errors2, [])
            assert entry2 is not None
            self.assertEqual(entry2["id"], "rtx-3070-sdxl-windows-ai-toolkit")

            (compat_dir / "rtx-3070-sdxl-windows-ai-toolkit.json").write_text(
                "{}\n", encoding="utf-8"
            )
            entry3, errors3 = build_compatibility_entry(issue, root)
            self.assertEqual(errors3, [])
            assert entry3 is not None
            self.assertEqual(entry3["id"], "rtx-3070-sdxl-issue-42")

            long_body = ISSUE_2_BODY.replace(
                "NVIDIA GeForce RTX 3070",
                "NVIDIA GeForce Super Ultra Long Graphics Card Name Edition 9999 TI PRO MAX",
            )
            long_entry, long_errors = build_compatibility_entry(
                {"number": 99, "body": long_body},
                root,
            )
            self.assertEqual(long_errors, [])
            assert long_entry is not None
            self.assertLessEqual(len(long_entry["id"]), 64)

    def test_rejections_and_notes_truncation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._make_root(tmp)

            _, pr_errors = build_compatibility_entry(
                {"number": 5, "body": ISSUE_2_BODY, "pull_request": {"url": "https://example"}},
                root,
            )
            self.assertTrue(any("pull request" in e.lower() for e in pr_errors))

            for old, new, expected in [
                ("sdxl", "custom", "custom"),
                ("sdxl", "does-not-exist", "does-not-exist"),
                ("nvidia", "intel", "gpu vendor"),
                ("verified", "maybe", "result status"),
                ("\n8\n", "\nabc\n", "vram"),
            ]:
                _, errs = build_compatibility_entry(
                    {"number": 6, "body": ISSUE_2_BODY.replace(old, new, 1)},
                    root,
                )
                self.assertTrue(any(expected in e.lower() for e in errs), msg=f"{old}->{new}: {errs}")

            _, missing_errs = build_compatibility_entry(
                {"number": 7, "body": "### GPU Name\nRTX 3070\n"},
                root,
            )
            self.assertTrue(len(missing_errs) >= 4)

            long_notes_body = ISSUE_2_BODY + "\n" + ("note=value " * 80)
            entry, errors = build_compatibility_entry({"number": 8, "body": long_notes_body}, root)
            self.assertEqual(errors, [])
            assert entry is not None
            self.assertLessEqual(len(entry["notes"]), 600)
            self.assertTrue(entry["notes"].endswith("..."))
            json.dumps(entry)


if __name__ == "__main__":
    unittest.main()
