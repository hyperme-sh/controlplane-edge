"""Build a credential-free container context from qualified package bytes."""
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tomllib

root = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("fixtures", root / "scripts/verify_dependency_fixtures.py")
fixtures = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixtures)


def prepare(distribution, output):
    wheels = fixtures.verify(root)
    subprocess.run([sys.executable, str(root / "scripts/verify_wheel.py"), str(distribution)], check=True)
    wheel, = distribution.glob("*.whl")
    base = ["uv", "export", "--frozen", "--no-dev", "--no-emit-project", "--format", "requirements-txt"]
    complete = subprocess.check_output(base + ["--no-hashes"], cwd=root, text=True)
    private = set(re.findall(r"^([a-z0-9-]+) @ git\+", complete, re.M))
    records = json.loads((root / "tests_artifacts/dependencies/manifest.json").read_text())["dependencies"]
    known = {r["distribution"]: r for r in records}
    if not private or private - known.keys():
        raise ValueError("Every runtime Git dependency requires a verified exact-source wheel")
    arguments = base + ["--no-emit-package", "ckzg"] + [arg for name in sorted(private) for arg in ["--no-emit-package", name]]
    public = subprocess.check_output(arguments, cwd=root, text=True)
    if "git+" in public or re.search(r"^\S+ @ ", public, re.M):
        raise ValueError("Runtime public lock cannot contain direct source references")
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    (output / "private").mkdir()
    verified = {p.name: p for p in wheels}
    for name in sorted(private):
        source = verified[known[name]["wheel"]]
        shutil.copyfile(source, output / "private" / source.name)
    shutil.copyfile(wheel, output / wheel.name)
    shutil.copyfile(root / "deploy/Dockerfile.runtime", output / "Dockerfile")
    (output / "requirements.txt").write_text(public)
    for name in ('LICENSE', 'NOTICE'):
        shutil.copyfile(root / name, output / name)
    shutil.copytree(root / '.github/workflows/third-party-notices', output / 'licenses')
    shutil.copyfile(root / 'scripts/prepare_notices.py', output / 'prepare_notices.py')
    locked = tomllib.loads((root / 'uv.lock').read_text())['package']
    ckzg, = (package for package in locked if package['name'] == 'ckzg')
    for name in ('fetch-locked-ckzg.py', 'ckzg-build-requirements.txt'):
        shutil.copyfile(root / 'scripts' / name, output / name)
    (output / 'ckzg-source.json').write_text(
        json.dumps({'version': ckzg['version'], 'sdist': ckzg['sdist']}) + '\n')
    inventory = {p.relative_to(output).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                 for p in sorted(output.rglob("*")) if p.is_file()}
    (output / "inventory.json").write_text(json.dumps(inventory, sort_keys=True, indent=2) + "\n")


if __name__ == "__main__":
    prepare(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
