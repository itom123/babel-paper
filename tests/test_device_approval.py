from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]

from device import approval

MANIFEST = {
    "payload": {"sha256": "a" * 64},
    "tablet": {"machine": "reMarkable Ferrari", "firmware": "3.29.1.0"},
    "checks": [{"feature": "xovi", "check": "Restart."}, {"feature": "zoom", "check": "Zoom."}],
}


class Approval(unittest.TestCase):
    def setUp(self) -> None:
        self.record = approval.template(MANIFEST)
        self.record.update(tested_by="owner", tested_on="2026-12-28")
        for check in self.record["checks"]:
            check["result"] = "pass"

    def status(self, record: object) -> str:
        return approval.evaluate(MANIFEST, record).status

    def test_new_record_is_untested(self) -> None:
        verdict = approval.evaluate(MANIFEST, approval.template(MANIFEST))
        self.assertEqual(verdict.status, approval.UNTESTED)
        self.assertEqual(len(verdict.reasons), 4)

    def test_complete_record_is_an_approval(self) -> None:
        self.assertEqual(approval.evaluate(MANIFEST, self.record), approval.Verdict(approval.APPROVED, ()))

    def test_complete_record_for_staging_is_not_an_approval(self) -> None:
        manifest = {**MANIFEST, "status": {"staging": "Made-up reason."}}
        verdict = approval.evaluate(manifest, self.record)
        self.assertEqual(verdict, approval.Verdict(approval.STAGED, ("Made-up reason.",)))
        self.record["checks"][0]["result"] = "not done"
        self.assertEqual(approval.evaluate(manifest, self.record).status, approval.UNTESTED)
        self.record["checks"][0]["result"] = "fail"
        self.assertEqual(approval.evaluate(manifest, self.record).status, approval.FAILED)

    def test_one_failure_is_a_failure(self) -> None:
        self.record["checks"][1]["result"] = "fail"
        self.record["checks"][0]["result"] = "not done"
        verdict = approval.evaluate(MANIFEST, self.record)
        self.assertEqual(verdict, approval.Verdict(approval.FAILED, ("zoom: Zoom.",)))

    def test_record_that_is_not_complete_is_untested(self) -> None:
        changes = {
            "other payload": lambda item: item.update(payload_sha256="b" * 64),
            "other model": lambda item: item.update(machine="reMarkable Chiappa"),
            "other firmware": lambda item: item.update(firmware="3.29.0.153"),
            "no person": lambda item: item.update(tested_by=" "),
            "no date": lambda item: item.update(tested_on=""),
            "bad date": lambda item: item.update(tested_on="28 December"),
            "short date": lambda item: item.update(tested_on="20261228"),
            "date type": lambda item: item.update(tested_on=20261228),
            "result": lambda item: item["checks"][0].update(result="yes"),
            "result type": lambda item: item["checks"][0].update(result=True),
            "missing check": lambda item: item["checks"].pop(),
            "double check": lambda item: item["checks"].append(dict(item["checks"][0])),
            "other check": lambda item: item["checks"][0].update(check="Look."),
            "no result": lambda item: item["checks"][0].pop("result"),
            "checks type": lambda item: item.update(checks=None),
            "extra field": lambda item: item.update(note="fine"),
            "missing field": lambda item: item.pop("tested_by"),
        }
        for name, change in changes.items():
            with self.subTest(name):
                record = copy.deepcopy(self.record)
                change(record)
                self.assertEqual(self.status(record), approval.UNTESTED)

    def test_text_that_is_not_a_record_is_untested(self) -> None:
        for record in (None, [], "pass", 1, {}):
            with self.subTest(record):
                self.assertEqual(self.status(record), approval.UNTESTED)


if __name__ == "__main__":
    unittest.main()
