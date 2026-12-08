import importlib.util
from pathlib import Path
import pytest

spec = importlib.util.spec_from_file_location('verify_release_candidate', Path(__file__).resolve().parents[1] / 'scripts/verify_release_candidate.py')
verifier = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verifier)


def test_admission_requires_a_unique_tag_revision_and_wheel():
    tag, revision, wheel = "v0.2.1", "a" * 40, "b" * 64
    record = {"admitted_version": tag, "revision": revision, "wheel_sha256": wheel}
    assert verifier.admitted_wheel([record], tag, revision) == wheel
    for records in ([], [record, record], [{**record, "revision": "c" * 40}],
                    [{**record, "admitted_version": "v0.2.2"}], [{**record, "wheel_sha256": ""}]):
        with pytest.raises(ValueError):
            verifier.admitted_wheel(records, tag, revision)
