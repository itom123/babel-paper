from __future__ import annotations

import datetime
from dataclasses import dataclass

UNTESTED = "untested recipe"
FAILED = "failed on the tablet"
STAGED = "passed on the tablet, staging only"
APPROVED = "approved on the tablet"
NOT_DONE, PASS, FAIL = "not done", "pass", "fail"


@dataclass(frozen=True)
class Verdict:
    status: str
    reasons: tuple[str, ...]


def template(manifest: dict) -> dict:
    return {
        "payload_sha256": manifest["payload"]["sha256"],
        "machine": manifest["tablet"]["machine"],
        "firmware": manifest["tablet"]["firmware"],
        "tested_by": "",
        "tested_on": "",
        "checks": [{**check, "result": NOT_DONE} for check in manifest["checks"]],
    }


def is_date(text: object) -> bool:
    try:
        return isinstance(text, str) and datetime.date.fromisoformat(text).isoformat() == text
    except ValueError:
        return False


def evaluate(manifest: dict, record: object) -> Verdict:
    expected = template(manifest)
    if not isinstance(record, dict) or set(record) != set(expected):
        return Verdict(UNTESTED, ("The record does not have the correct fields.",))
    for name, label in (("payload_sha256", "payload"), ("machine", "model"), ("firmware", "firmware")):
        if record[name] != expected[name]:
            return Verdict(UNTESTED, (f"The record is for a different {label}.",))
    checks = record["checks"]
    try:
        results = {(item["feature"], item["check"]): item["result"] for item in checks}
    except (KeyError, TypeError):
        return Verdict(UNTESTED, ("The checks in the record are damaged.",))
    wanted = [(item["feature"], item["check"]) for item in expected["checks"]]
    if len(checks) != len(wanted) or set(results) != set(wanted):
        return Verdict(UNTESTED, ("The record does not have the checks of this bundle.",))
    failed = tuple(f"{feature}: {check}" for feature, check in wanted if results[feature, check] == FAIL)
    if failed:
        return Verdict(FAILED, failed)
    reasons = [f"{feature}: {check}" for feature, check in wanted if results[feature, check] != PASS]
    if not (isinstance(record["tested_by"], str) and record["tested_by"].strip()):
        reasons.append("The record does not say who did the test.")
    if not is_date(record["tested_on"]):
        reasons.append("The record does not have the date of the test.")
    if reasons:
        return Verdict(UNTESTED, tuple(reasons))
    staging = manifest.get("status", {}).get("staging")
    return Verdict(STAGED, (staging,)) if staging else Verdict(APPROVED, ())
