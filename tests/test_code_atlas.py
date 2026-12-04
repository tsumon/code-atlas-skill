#!/usr/bin/env python3
"""Executable schema, scanner, grounding, and HTML build regression tests for code-atlas."""

from __future__ import annotations

import copy
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL_ROOT = REPO_ROOT / "skills" / "code-atlas"
SCRIPTS_DIR = SKILL_ROOT / "scripts"
EXAMPLES_DIR = SKILL_ROOT / "examples"
SCHEMA_PATH = SKILL_ROOT / "schemas" / "atlas.schema.json"
TEMPLATE_PATH = SKILL_ROOT / "assets" / "template.html"

sys.path.insert(0, str(SCRIPTS_DIR))
import build_atlas  # noqa: E402
import scan_repo  # noqa: E402


def _resolve_ref(root_schema: dict[str, Any], ref: str) -> dict[str, Any]:
    if not ref.startswith("#/"):
        raise ValueError(f"Unsupported external ref: {ref}")
    node: Any = root_schema
    for part in ref[2:].split("/"):
        node = node[part]
    return node


def validate_against_schema(
    instance: Any,
    schema: dict[str, Any],
    root_schema: dict[str, Any] | None = None,
    path: str = "$",
) -> list[str]:
    """Minimal Draft 2020-12 JSON Schema validator using Python stdlib only."""
    if root_schema is None:
        root_schema = schema
    if "$ref" in schema:
        schema = _resolve_ref(root_schema, schema["$ref"])

    errors: list[str] = []
    expected_type = schema.get("type")
    if expected_type is not None:
        type_ok = {
            "object": lambda v: isinstance(v, dict),
            "array": lambda v: isinstance(v, list),
            "string": lambda v: isinstance(v, str),
            "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
            "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
            "boolean": lambda v: isinstance(v, bool),
        }[expected_type](instance)
        if not type_ok:
            return [f"{path}: expected type {expected_type}, got {type(instance).__name__}"]

    if "enum" in schema and instance not in schema["enum"]:
        errors.append(f"{path}: value {instance!r} not in enum {schema['enum']}")

    if isinstance(instance, str):
        if "minLength" in schema and len(instance) < schema["minLength"]:
            errors.append(f"{path}: string shorter than minLength {schema['minLength']}")
        if "maxLength" in schema and len(instance) > schema["maxLength"]:
            errors.append(f"{path}: string longer than maxLength {schema['maxLength']}")

    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            errors.append(f"{path}: value {instance} < minimum {schema['minimum']}")

    if isinstance(instance, list):
        if "minItems" in schema and len(instance) < schema["minItems"]:
            errors.append(f"{path}: array shorter than minItems {schema['minItems']}")
        if "maxItems" in schema and len(instance) > schema["maxItems"]:
            errors.append(f"{path}: array longer than maxItems {schema['maxItems']}")
        if "prefixItems" in schema:
            for idx, subschema in enumerate(schema["prefixItems"]):
                if idx < len(instance):
                    errors.extend(
                        validate_against_schema(instance[idx], subschema, root_schema, f"{path}[{idx}]")
                    )
        if "items" in schema:
            for idx, item in enumerate(instance):
                errors.extend(
                    validate_against_schema(item, schema["items"], root_schema, f"{path}[{idx}]")
                )

    if isinstance(instance, dict):
        for req in schema.get("required", []):
            if req not in instance:
                errors.append(f"{path}: missing required property {req!r}")
        if "anyOf" in schema:
            if not any(
                not validate_against_schema(instance, branch, root_schema, path)
                for branch in schema["anyOf"]
            ):
                errors.append(f"{path}: failed anyOf constraint")
        props = schema.get("properties", {})
        pat_props = schema.get("patternProperties", {})
        for key, val in instance.items():
            matched = False
            if key in props:
                matched = True
                errors.extend(validate_against_schema(val, props[key], root_schema, f"{path}.{key}"))
            for pat, subschema in pat_props.items():
                if re.search(pat, key):
                    matched = True
                    errors.extend(validate_against_schema(val, subschema, root_schema, f"{path}.{key}"))
            if not matched and schema.get("additionalProperties") is False:
                errors.append(f"{path}: unexpected property {key!r}")

    return errors


class CodeAtlasSchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        cls.demo_data = json.loads((EXAMPLES_DIR / "demo-data.json").read_text(encoding="utf-8"))
        cls.weknora_data = json.loads((EXAMPLES_DIR / "weknora-atlas.json").read_text(encoding="utf-8"))

    def test_schema_matches_builder_constants(self) -> None:
        defs = self.schema["$defs"]
        self.assertEqual(set(defs["category"]["enum"]), build_atlas.VALID_CATEGORIES)
        self.assertEqual(set(defs["side"]["enum"]), build_atlas.VALID_SIDES)
        self.assertEqual(set(defs["tab"]["properties"]["mode"]["enum"]), build_atlas.VALID_MODES)

    def test_examples_conform_to_json_schema(self) -> None:
        for name, payload in (("demo-data.json", self.demo_data), ("weknora-atlas.json", self.weknora_data)):
            with self.subTest(example=name):
                errors = validate_against_schema(payload, self.schema)
                self.assertEqual(errors, [], f"Stdlib schema errors for {name}: {errors}")

        try:
            import jsonschema  # type: ignore[import-not-found]
        except ImportError:
            return

        validator_cls = jsonschema.Draft202012Validator
        validator_cls.check_schema(self.schema)
        validator = validator_cls(self.schema)
        for name, payload in (("demo-data.json", self.demo_data), ("weknora-atlas.json", self.weknora_data)):
            with self.subTest(jsonschema_example=name):
                js_errors = [e.message for e in validator.iter_errors(payload)]
                self.assertEqual(js_errors, [], f"jsonschema errors for {name}: {js_errors}")

    def test_schema_rejects_invalid_datasets(self) -> None:
        bad_missing_project = copy.deepcopy(self.demo_data)
        del bad_missing_project["project"]
        self.assertTrue(validate_against_schema(bad_missing_project, self.schema))

        bad_category = copy.deepcopy(self.demo_data)
        bad_category["tabs"][0]["nodes"][0]["category"] = "invalid-cat"
        self.assertTrue(validate_against_schema(bad_category, self.schema))

        bad_tab_content = copy.deepcopy(self.demo_data)
        del bad_tab_content["tabs"][0]["codeLines"]
        self.assertTrue(validate_against_schema(bad_tab_content, self.schema))


class ScanRepoTests(unittest.TestCase):
    def test_scan_repo_cli_json_and_ignores(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "sample-app"
            (root / "cmd").mkdir(parents=True)
            (root / "node_modules" / "pkg").mkdir(parents=True)
            (root / "__pycache__").mkdir(parents=True)
            (root / "VERSION").write_text("2.4.1\n", encoding="utf-8")
            (root / "cmd" / "main.go").write_text("package main\nfunc main() {}\n", encoding="utf-8")
            (root / "app.py").write_text("print('ok')\n", encoding="utf-8")
            (root / "node_modules" / "pkg" / "index.js").write_text("ignored\n", encoding="utf-8")
            (root / "__pycache__" / "x.pyc").write_bytes(b"00")

            proc = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "scan_repo.py"), str(root), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(proc.stdout)

            self.assertEqual(report["name"], "sample-app")
            self.assertEqual(report["version"], "v2.4.1")
            self.assertEqual(report["totalFiles"], 3)
            self.assertIn("Go", report["languages"])
            self.assertIn("Python", report["languages"])
            self.assertIn("app.py", report["entrypoints"])
            self.assertIn("cmd/main.go", [p.replace("\\", "/") for p in report["entrypoints"]])
            tree_blob = "\n".join(report["treeLines"])
            self.assertNotIn("node_modules", tree_blob)
            self.assertNotIn("__pycache__", tree_blob)

    def test_scan_repo_on_self_and_url_normalization(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "scan_repo.py"), str(REPO_ROOT), "--max-depth", "2", "--json"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        report = json.loads(proc.stdout)
        self.assertGreater(report["totalFiles"], 5)
        self.assertIn("Python", report["languages"])
        self.assertEqual(
            scan_repo.normalize_repo_url("git@github.com:tsumon/code-atlas-skill.git"),
            "https://github.com/tsumon/code-atlas-skill",
        )


class BuildAtlasRegressionTests(unittest.TestCase):
    def _assert_self_contained_html(self, html_text: str, expected_project_name: str) -> None:
        self.assertTrue(html_text.lstrip().startswith("<!DOCTYPE html>"))
        self.assertIn("</html>", html_text)
        self.assertNotIn("__ATLAS_DATA__", html_text)
        self.assertNotIn("__ATLAS_TITLE__", html_text)
        self.assertIn(expected_project_name, html_text)
        # Ensure zero external stylesheet/script CDN links (offline single-file guarantee)
        self.assertIsNone(
            re.search(r'<script[^>]+src=["\']https?://', html_text, re.I),
            "Generated HTML must not load external scripts",
        )
        self.assertIsNone(
            re.search(r'<link[^>]+rel=["\']stylesheet["\'][^>]+href=["\']https?://', html_text, re.I),
            "Generated HTML must not load external stylesheets",
        )

    def test_build_examples_cli_validate_and_compile(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out_demo = Path(td) / "demo.html"
            out_weknora = Path(td) / "weknora.html"

            # 1. Built-in --demo mode
            res_demo = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "build_atlas.py"), "--demo", "-o", str(out_demo)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res_demo.returncode, 0, res_demo.stderr)
            self.assertIn("[OK] Built", res_demo.stdout)
            demo_html = out_demo.read_text(encoding="utf-8")
            self._assert_self_contained_html(demo_html, "MiniRAG-Agent")
            self.assertGreater(out_demo.stat().st_size, 20_000)

            # 2. Validate-only on weknora-atlas.json
            res_val = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS_DIR / "build_atlas.py"),
                    str(EXAMPLES_DIR / "weknora-atlas.json"),
                    "--validate-only",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res_val.returncode, 0, res_val.stderr)
            self.assertIn("[OK] Validated", res_val.stdout)

            # 3. Full HTML build of weknora-atlas.json
            res_wk = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS_DIR / "build_atlas.py"),
                    str(EXAMPLES_DIR / "weknora-atlas.json"),
                    "-o",
                    str(out_weknora),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res_wk.returncode, 0, res_wk.stderr)
            wk_html = out_weknora.read_text(encoding="utf-8")
            self._assert_self_contained_html(wk_html, "WeKnora")
            self.assertIn("CompositeRetrieveEngine", wk_html)

    def test_repo_root_grounding_passes_and_catches_hallucinations(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            (repo / "src").mkdir(parents=True)
            (repo / "src" / "app.py").write_text("line1\nline2\nline3\nline4\n", encoding="utf-8")

            valid_atlas = {
                "project": {"name": "GroundedApp"},
                "tabs": [
                    {
                        "id": "flow",
                        "label": "1. Flow",
                        "mode": "code",
                        "graphTitle": "Flow",
                        "files": [
                            {
                                "id": "app",
                                "label": "app.py",
                                "path": "src/app.py",
                                "codeLines": ["line1", "line2", "line3"],
                            }
                        ],
                        "nodes": [{"id": "n1", "title": "Entry", "category": "entry"}],
                        "edges": [],
                        "steps": [
                            {
                                "title": "Boot",
                                "fileId": "app",
                                "lines": [1, 3],
                                "realLines": [1, 4],
                                "nodeIds": ["n1"],
                                "insights": {
                                    "mechanism": "Boots cleanly.",
                                    "pitfalls": "None.",
                                    "interview": "Q/A",
                                },
                            }
                        ],
                    }
                ],
            }
            errors, _ = build_atlas.validate_atlas_data(valid_atlas, repo_root=repo)
            self.assertEqual(errors, [])

            # Out-of-bounds realLines must fail grounding
            oob = copy.deepcopy(valid_atlas)
            oob["tabs"][0]["steps"][0]["realLines"] = [1, 99]
            errors_oob, _ = build_atlas.validate_atlas_data(oob, repo_root=repo)
            self.assertTrue(any("[GROUNDING]" in e for e in errors_oob), errors_oob)

            # Non-existent file must fail grounding
            missing = copy.deepcopy(valid_atlas)
            missing["tabs"][0]["files"][0]["path"] = "src/ghost.py"
            errors_missing, _ = build_atlas.validate_atlas_data(missing, repo_root=repo)
            self.assertTrue(any("[GROUNDING]" in e for e in errors_missing), errors_missing)

    def test_compile_html_escapes_script_close_tag(self) -> None:
        payload = json.loads((EXAMPLES_DIR / "demo-data.json").read_text(encoding="utf-8"))
        payload["tabs"][0]["steps"][0]["insights"]["mechanism"] = "avoid </script> injection"
        rendered = build_atlas.compile_html(payload, TEMPLATE_PATH)
        self.assertIn(r"<\/script>", rendered)
        self.assertNotIn("avoid </script> injection", rendered)


if __name__ == "__main__":
    unittest.main()
