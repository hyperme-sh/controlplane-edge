"""Exercise the release workflow's digest contract with synthetic qualification data."""

import json
import os
from pathlib import Path
import subprocess
from textwrap import dedent
import unittest

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github/workflows"
DIGEST = "sha256:" + "a" * 64
OTHER = "sha256:" + "b" * 64


def workflow_block(filename, start, end):
    text = (WORKFLOWS / filename).read_text()
    position = text.index(start)
    return dedent(text[position:text.index(end, position)])


class EdgePublisher(unittest.TestCase):
    def test_runtime_publication_log_provides_the_digest(self):
        block = workflow_block("publish-stable-runtime.yml", "          package_job=$(", "          export DOCKER_CONFIG")
        package = {"id": 23, "name": "package", "conclusion": "success", "steps": [
            {"name": "Advance moving TEST from qualified current main", "conclusion": "success"},
        ]}
        line = f"package\tUNKNOWN STEP\t2026-11-29T10:00:00Z test: digest: {DIGEST} size: 856"
        for jobs, lines, expected, allowed in [
            ([package], [line], "", True),
            ([package], [line], DIGEST, True),
            ([package], [line], OTHER, False),
            ([package], [line, line], "", False),
            ([package], ["2026-11-29T10:00:00Z Superseded qualified build retained"], "", False),
            ([{**package, "conclusion": "failure"}], [line], "", False),
        ]:
            with self.subTest(jobs=jobs, lines=lines, expected=expected):
                result = subprocess.run(
                    ["bash", "-euc", 'gh() { if [[ "$1" == api ]]; then printf "%s" "$JOBS"; '
                     'else printf "%s\n" "$LOG"; fi; }\n' + block + 'printf "%s" "$digest"'],
                    env={**os.environ, "EXPECTED_DIGEST": expected, "LOG": "\n".join(lines),
                         "JOBS": json.dumps({"jobs": jobs}), "GITHUB_REPOSITORY": "hyperme-sh/controlplane-edge",
                         "QUALIFICATION_RUN": "12", "qualification_attempt": "3"},
                    capture_output=True, text=True, check=False,
                )
                self.assertEqual(result.returncode == 0, allowed, result.stderr)
                if allowed:
                    self.assertEqual(result.stdout, DIGEST)
