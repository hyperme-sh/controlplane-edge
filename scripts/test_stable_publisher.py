"""Exercise the release workflow's digest contract with synthetic qualification data."""

import json
import os
from pathlib import Path
import subprocess
import unittest

DIGEST = "sha256:" + "a" * 64


class EdgePublisher(unittest.TestCase):
    def test_registry_write_job_only_receives_verified_outputs(self):
        workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/publish-stable-runtime.yml").read_text()
        qualify, publish = workflow.split("  publish:\n")
        self.assertIn("actions/checkout@", qualify)
        self.assertNotIn("packages: write", qualify)
        self.assertIn("packages: write", publish)
        self.assertNotIn("actions/checkout@", publish)
        for output in ["digest", "revision", "wheel"]:
            self.assertIn(f"needs.qualify.outputs.{output}", publish)

    def test_runtime_publication_log_provides_the_digest(self):
        resolver = (Path(__file__).parent / "qualified-tag.sh").read_text()
        block = resolver[resolver.index("package_job=$("):resolver.index("printf '%s %s %s")]
        package = {"id": 23, "name": "package", "conclusion": "success", "steps": [
            {"name": "Advance moving TEST from qualified current main", "conclusion": "success"},
        ]}
        latest_line = f"package\tUNKNOWN STEP\t2026-11-29T10:00:00Z latest: digest: {DIGEST} size: 856"
        historical_test_line = f"package\tUNKNOWN STEP\t2026-11-29T10:00:00Z test: digest: {DIGEST} size: 856"
        for jobs, lines, allowed in [
            ([package], [latest_line], True),
            ([package], [historical_test_line], True),
            ([package], [latest_line, latest_line], False),
            ([package], [historical_test_line, latest_line], False),
            ([package], ["2026-11-29T10:00:00Z Superseded qualified build retained"], False),
            ([{**package, "conclusion": "failure"}], [latest_line], False),
        ]:
            with self.subTest(jobs=jobs, lines=lines):
                result = subprocess.run(
                    ["bash", "-euc", 'gh() { if [[ "$1" == api ]]; then printf "%s" "$JOBS"; '
                     'else printf "%s\n" "$LOG"; fi; }\n' + block + 'printf "%s" "$digest"'],
                    env={**os.environ, "LOG": "\n".join(lines),
                         "JOBS": json.dumps({"jobs": jobs}), "GITHUB_REPOSITORY": "hyperme-sh/controlplane-edge",
                         "QUALIFICATION_RUN": "12", "qualification_attempt": "3"},
                    capture_output=True, text=True, check=False,
                )
                self.assertEqual(result.returncode == 0, allowed, result.stderr)
                if allowed:
                    self.assertEqual(result.stdout, DIGEST)
