"""Verify a tagged release admission and return the admitted whole-wheel digest."""
import argparse
import json
import re
import sys


def admitted_wheel(records, tag, revision):
    if len(records) != 1:
        raise ValueError("Expected one successful Edge wheel admission")
    record = records[0]
    if record.get("admitted_version") != tag or record.get("revision") != revision:
        raise ValueError("Admission belongs to a different version or revision")
    digest = record.get("wheel_sha256", "")
    if not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ValueError("Missing whole-wheel digest in admission")
    return digest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag")
    parser.add_argument("revision")
    args = parser.parse_args()
    print(admitted_wheel([json.loads(line) for line in sys.stdin], args.tag, args.revision))
