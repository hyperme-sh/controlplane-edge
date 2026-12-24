"""Exercise the publisher's registry exchange and digest verification with local command fixtures."""

import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from textwrap import dedent
import unittest

WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/publish-azure-runtime.yml"
MOCK = r'''
import json
import os
from pathlib import Path
import sys

command = Path(sys.argv[0]).name
args = sys.argv[1:]
server = "fixtureacr.azurecr.io"
endpoint = f"https://{server}"
repository = "controlplane-edge"
digest = os.environ["DIGEST"]

if command == "az":
    assert args == ["account", "get-access-token", "--resource", "https://containerregistry.azure.net",
                    "--query", "accessToken", "-o", "tsv"], args
    print("test-azure-token")
elif command == "docker":
    if args[:1] == ["login"]:
        assert args[1] in {"ghcr.io", server}, args
        assert args[-1] == "--password-stdin", args
        expected = "test-gh-token" if args[1] == "ghcr.io" else "test-refresh"
        assert sys.stdin.read() == expected
    elif args[:2] == ["manifest", "inspect"]:
        assert args[2] == f"{server}/{repository}:v1.2.3"
    else:
        assert args[:3] == ["buildx", "imagetools", "inspect"], args
        reference = args[3]
        if args[-1] == "{{json .Image}}":
            assert reference == f"ghcr.io/hyperme-sh/{repository}/runtime@{digest}"
            failure = os.environ["DIGEST_MISMATCH"]
            labels = {"org.opencontainers.image.revision": "" if failure == "revision" else os.environ["REVISION"],
                      "sh.hyperme.qualified-wheel-sha256": "" if failure == "wheel" else os.environ["WHEEL"]}
            print(json.dumps({"config": {"Labels": labels}}))
            sys.exit(0)
        assert reference in {f"ghcr.io/hyperme-sh/{repository}/runtime:v1.2.3", f"{server}/{repository}:v1.2.3"}, args
        actual = "sha256:" + "b" * 64 if os.environ["DIGEST_MISMATCH"] == "digest" else digest
        print(json.dumps({"digest": actual}))
else:
    assert command == "curl" and args[:4] == ["--disable", "-fsS", "--max-time", "30"], args
    body = sys.stdin.read()
    request = args[4:]
    if request[0] == endpoint + "/oauth2/exchange":
        assert body == "test-azure-token"
        assert request[1:] == [
            "--data", "grant_type=access_token", "--data-urlencode", "tenant=test-tenant",
            "--data-urlencode", f"service={server}", "--data-urlencode", "access_token@-",
        ]
        print(json.dumps({"refresh_token": "test-refresh"}))
    elif request[0] == endpoint + "/oauth2/token":
        assert body == "test-refresh"
        assert request[1:] == [
            "--data", "grant_type=refresh_token", "--data-urlencode", f"service={server}",
            "--data-urlencode", f"scope=repository:{repository}:metadata_read,metadata_write",
            "--data-urlencode", "refresh_token@-",
        ]
        print(json.dumps({"access_token": "test-metadata"}))
    else:
        assert request[:2] == ["--config", "-"]
        assert body == 'header = "Authorization: Bearer test-metadata"\n'
        tag_url = f"{endpoint}/acr/v1/{repository}/_tags/v1.2.3?api-version=2021-07-01"
        manifest_url = f"{endpoint}/acr/v1/{repository}/_manifests/{digest}?api-version=2021-07-01"
        url, *options = request[2:]
        assert url in {tag_url, manifest_url}, url
        kind = "tag" if url == tag_url else "manifest"
        assert not options, options
        with open(os.environ["REQUESTS"], "a") as log:
            print(f"GET {kind}", file=log)
        actual = "sha256:" + "b" * 64 if os.environ["DIGEST_MISMATCH"] == kind else digest
        print(json.dumps({kind: {"digest": actual}}))
'''


class PublisherContract(unittest.TestCase):
    def test_publisher_verifies_registry_digests(self):
        workflow = WORKFLOW.read_text()
        self.assertIn("    environment: edge-azure-release", workflow)
        for failure in ("", "tag", "manifest", "digest", "revision", "wheel"):
            with self.subTest(failure=failure), TemporaryDirectory() as directory:
                run_case(Path(directory), failure)


def run_case(tmp_path, mismatch):
    step = WORKFLOW.read_text().split(
        "- name: Copy the qualified image without rebuilding and verify the tag", 1
    )[1]
    script = dedent(step.split("run: |\n", 1)[1].split("\n      - name:", 1)[0])
    for command in ("az", "docker", "curl"):
        fixture = tmp_path / command
        fixture.write_text(f"#!{sys.executable}\n{MOCK}")
        fixture.chmod(0o700)
    requests = tmp_path / "requests"
    summary = tmp_path / "summary"
    env = {
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "RUNNER_TEMP": str(tmp_path),
        "REQUESTS": str(requests),
        "GITHUB_STEP_SUMMARY": str(summary),
        "DIGEST": "sha256:" + "a" * 64,
        "VERSION_TAG": "v1.2.3",
        "REVISION": "1" * 40,
        "WHEEL": "c" * 64,
        "ACR_NAME": "fixtureacr",
        "ACR_TENANT": "test-tenant",
        "GH_TOKEN": "test-gh-token",
        "GITHUB_ACTOR": "test-actor",
        "DIGEST_MISMATCH": mismatch,
    }

    result = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True, timeout=10)

    expected = ["GET tag"]
    if mismatch != "tag":
        expected.append("GET manifest")
    actual = requests.read_text().splitlines() if requests.exists() else []
    assert actual == ([] if mismatch in {"digest", "revision", "wheel"} else expected), result.stderr
    assert result.returncode == (1 if mismatch else 0), result.stderr
    if mismatch:
        assert not summary.exists()
    else:
        assert "Verified fixtureacr.azurecr.io/controlplane-edge:v1.2.3" in summary.read_text()


PUBLISH_RUN_MOCK = r'''
import json
import os
import sys

args = sys.argv[1:]
repository = "hyperme-sh/controlplane-edge"
source = "a" * 40
failure = os.environ["FAILURE"]
if args[0] == "run":
    if args[2] == "100":
        print('job\tstep\tdate ' + json.dumps({"admitted_version": "v0.2.1", "revision": source,
              "wheel_sha256": "b" * 64}, separators=(",", ":")))
    else:
        print("package\tstep\tdate latest: digest: sha256:" + "c" * 64 + " size: 1")
elif any("commits/refs/tags/v0.2.1" in arg for arg in args):
    print(source)
elif "--method" in args:
    if any("package.yml/runs" in arg for arg in args):
        print("200")
    else:
        print(json.dumps([{"workflow_runs": [{"display_title": "Admit Edge v0.2.1", "event": "push",
                                             "head_branch": "v0.2.1", "head_sha": source, "id": 100}]}]))
elif args[-1].endswith("/jobs?per_page=100"):
    admission = "/runs/100/" in args[-1]
    step = {"name": "Advance moving TEST from qualified current main", "conclusion": "success"}
    print(json.dumps({"jobs": [{"id": 101, "name": "Admit the exact Edge runtime wheel" if admission else "package",
                               "conclusion": "success", "steps": [step]}]}))
elif args[-1].endswith(("/runs/100", "/runs/200")):
    admission = args[-1].endswith("/100")
    workflow = "release-admission" if admission else "package"
    print(json.dumps({"head_sha": "e" * 40 if failure == "revision" else source,
                      "path": "other.yml" if failure == "workflow" else f".github/workflows/{workflow}.yml",
                      "event": "push", "head_branch": "v0.2.1" if admission else "main", "conclusion": "success",
                      "head_repository": {"full_name": repository}, "repository": {"full_name": repository},
                      "run_attempt": 1}))
else:
    raise AssertionError(args)
'''


class StableOCIInputContract(unittest.TestCase):
    def test_tag_admission_and_qualification_supply_the_azure_image(self):
        step = WORKFLOW.read_text().split("- name: Resolve admission and qualification for the tagged release", 1)[1]
        script = dedent(step.split("run: |\n", 1)[1].split("\n  publish:", 1)[0])
        for failure in ("", "workflow", "revision"):
            with self.subTest(failure=failure), TemporaryDirectory() as directory:
                root = Path(directory)
                cli = root / "gh"
                cli.write_text(f"#!{sys.executable}\n{PUBLISH_RUN_MOCK}")
                cli.chmod(0o700)
                output = root / "output"
                env = {"PATH": f"{root}{os.pathsep}{os.environ['PATH']}", "RUNNER_TEMP": directory,
                       "GITHUB_REPOSITORY": "hyperme-sh/controlplane-edge", "GITHUB_OUTPUT": str(output),
                       "VERSION_TAG": "v0.2.1", "FAILURE": failure}
                result = subprocess.run(["bash", "-c", script], env=env, cwd=WORKFLOW.parents[2],
                                        capture_output=True, text=True, timeout=10)
                if failure:
                    self.assertNotEqual(result.returncode, 0, result.stderr)
                    self.assertFalse(output.exists())
                else:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(output.read_text().splitlines(), [
                        "revision=" + "a" * 40, "digest=sha256:" + "c" * 64, "wheel=" + "b" * 64])


class PublisherIsolation(unittest.TestCase):
    def test_azure_identity_is_isolated_from_repository_code(self):
        workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/publish-azure-runtime.yml").read_text()
        qualify, publish = workflow.split("  publish:\n")
        assert "actions/checkout@" in qualify and "id-token: write" not in qualify
        assert "needs: qualify" in publish and "id-token: write" in publish
        assert "needs.qualify.outputs.digest" in publish
        assert "actions/checkout@" not in publish and "bash scripts/" not in publish
