"""Offline, standard-library regression tests for the check_pcb_pins.py CLI."""

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile


CHECKER = Path(__file__).resolve().parents[1] / "scripts" / "check_pcb_pins.py"


def record(kind, body, obj_id=None, ticket=1):
    head = {"type": kind, "ticket": ticket}
    if obj_id is not None:
        head["id"] = obj_id
    return json.dumps(head) + "||" + (json.dumps(body) if body is not None else "") + "|"


def pad(net, ticket=1, parent="component-1"):
    key = json.dumps(["PAD_NET", parent, "1", 0])
    return record("PAD_NET", {"padNet": net} if net is not None else None, key, ticket)


def board(uuid="pcb-a", title="Main", net="GND"):
    return [
        record("DOCHEAD", {"docType": "PCB", "uuid": uuid}),
        record("META", {"title": title}),
        record("COMPONENT", {}, "component-1"),
        record("ATTR", {"key": "Designator", "value": "J1", "parentId": "component-1"}, "ref-1"),
        pad(net),
    ]


class CheckPcbPinsTest(unittest.TestCase):
    def invoke(self, lines, *args, archive=False, contract='{"J1":{"1":"GND"}}'):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            content = "\n".join(lines)
            if archive:
                source = root / "snapshot.zip"
                with ZipFile(source, "w") as bundle:
                    bundle.writestr("nested/pcb.epru", content)
            else:
                source = root / "snapshot.epru"
                source.write_text(content, encoding="utf-8")
            expected = root / "contract.json"
            expected.write_text(contract, encoding="utf-8")
            return subprocess.run(
                [sys.executable, "-I", str(CHECKER), str(source), str(expected), *args],
                cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=15, check=False,
            )

    def verdict(self, result, exit_code):
        self.assertEqual(result.returncode, exit_code, result.stderr or result.stdout)
        report = json.loads(result.stdout)
        self.assertIs(report["passed"], exit_code == 0)
        return report

    def assert_input_error(self, result):
        self.assertEqual(result.returncode, 2, result.stdout or result.stderr)
        self.assertTrue(result.stderr.strip(), "input errors must provide a diagnostic")
        self.assertFalse(result.stdout.strip(), "input errors must not publish a verdict")

    def test_zipped_export_selects_requested_uuid_and_returns_matching_pad(self):
        # Both boards use the same internal component ID, ref and pad.
        for selection in ("pcb-a", "Main"):
            with self.subTest(selection=selection):
                report = self.verdict(self.invoke(
                    board() + board("pcb-b", "Other", "VCC"), "--pcb", selection, archive=True,
                ), 0)
                self.assertEqual(report["pcb"], "pcb-a")
                self.assertEqual(report["pins"], [
                    {"ref": "J1", "pad": "1", "expected": "GND", "actual": ["GND"], "result": "match"},
                ])

    def test_wrong_net_reports_observed_assignment_and_exit_one(self):
        report = self.verdict(self.invoke(board(net="VCC")), 1)
        self.assertEqual(report["pins"], [
            {"ref": "J1", "pad": "1", "expected": "GND", "actual": ["VCC"], "result": "wrong-net"},
        ])

    def test_bind_file_bytes_even_when_the_target_pins_are_identical(self):
        original = board()
        raw = self.verdict(self.invoke(original), 0)
        self.assertFalse(raw["input_pinned"])
        digest = raw["input_sha256"]
        self.assertEqual(len(digest), 64)
        pinned = self.verdict(self.invoke(original, "--expect-sha256", digest.upper()), 0)
        self.assertTrue(pinned["input_pinned"])
        for bad in ("", digest[:12], "x" * 64, digest + " ", "0" * 64):
            self.assert_input_error(self.invoke(original, "--expect-sha256", bad))
        other = original + board("extra", "Panel")
        result = self.invoke(other, "--pcb", "pcb-a", "--expect-sha256", digest)
        self.assert_input_error(result)
        self.assertIn("SHA-256 mismatch", result.stderr)
        inner = hashlib.sha256("\n".join(original).encode()).hexdigest()
        self.assert_input_error(self.invoke(original, "--expect-sha256", inner, archive=True))

    def test_wrong_missing_or_ambiguous_board_selection_is_an_input_error(self):
        lines = board() + board("pcb-b", "Main", "VCC")
        for args in [(), ("--pcb", "Main"), ("--pcb", "unknown-uuid")]:
            with self.subTest(args=args):
                self.assert_input_error(self.invoke(lines, *args))

    def test_duplicate_designator_cannot_pass_even_if_one_matches(self):
        extra = [
            record("COMPONENT", {}, "component-2"),
            record("ATTR", {"key": "Designator", "value": "J1", "parentId": "component-2"}, "ref-2"),
            pad("VCC", parent="component-2"),
        ]
        report = self.verdict(self.invoke(board() + extra), 1)
        self.assertEqual(report["pins"][0]["result"], "ambiguous-designator")

    def test_highest_pad_revision_wins_over_later_lower_ticket(self):
        report = self.verdict(self.invoke(board(net="VCC") + [pad("GND", 3), pad("VCC", 2)]), 0)
        self.assertEqual(report["pins"][0]["actual"], ["GND"])

    def test_tombstone_does_not_resurrect_a_stale_pad(self):
        report = self.verdict(self.invoke(board() + [pad(None, 3), pad("GND", 2)]), 1)
        self.assertEqual(report["pins"][0]["result"], "missing-pad-assignment")
        self.assertEqual(report["pins"][0]["actual"], [])

    def test_deleted_board_does_not_participate_in_selection(self):
        lines = board() + board("pcb-b", "Main", "VCC") + [record("DELETE_DOC", {"isDelete": True})]
        self.assertEqual(self.verdict(self.invoke(lines), 0)["pcb"], "pcb-a")
        self.assert_input_error(self.invoke(lines, "--pcb", "pcb-b"))

    def test_contradictory_same_ticket_is_an_input_error(self):
        self.assert_input_error(self.invoke(board() + [pad("VCC", 1)]))

    def test_different_type_can_supersede_an_earlier_component_id(self):
        lines = board() + [record("STRING", {"text": "not a component"}, "component-1", 5)]
        self.assertEqual(self.verdict(self.invoke(lines), 1)["pins"][0]["result"], "missing-designator")

    def test_client_tie_breaker_uses_document_header_not_file_order(self):
        def log(client, net):
            head = record("DOCHEAD", {"docType": "PCB", "uuid": "pcb-a", "client": client})
            return [head] + board(net=net)[1:]
        newer = log("eeeeeeeeeeeeeeee", "VCC")
        older = log("1111111111111111", "GND")
        for lines in [older + newer, newer + older]:
            self.assertEqual(self.verdict(self.invoke(lines), 1)["pins"][0]["actual"], ["VCC"])

    def test_unresolved_history_or_invalid_document_deletion_cannot_pass(self):
        for extra in [record("DELETE_DOC", {}, "DELETE_DOC"), record("META", None, "META", 2),
                      pad("GND", 3).replace('"ticket": 3', '"ticket": 3, "pend": true'),
                      pad("GND", 3).replace('"ticket": 3', '"ticket": 3, "revoke": true'),
                      pad("GND", 3).replace('"padNet":', '"padNet":"wrong","padNet":')]:
            with self.subTest(record=extra):
                self.assert_input_error(self.invoke(board() + [extra]))

    def test_compact_json_id_tombstone_does_not_resurrect_old_pad(self):
        key = json.dumps(["PAD_NET", "component-1", "1", 0], separators=(",", ":"))
        removed = record("PAD_NET", None, key, 2)
        self.assertEqual(self.verdict(self.invoke(board() + [removed]), 1)["pins"][0]["actual"], [])

    def test_cross_document_pad_does_not_create_a_match(self):
        lines = board(net="VCC") + board("pcb-b", "Other")
        self.assertEqual(self.verdict(self.invoke(lines, "--pcb", "Main"), 1)["pins"][0]["actual"], ["VCC"])

    def test_native_display_config_with_null_key_is_not_a_pad(self):
        lines = board() + [record("PRIMITIVE", {"display": True}, json.dumps(["PRIMITIVE", None]))]
        lines.append(record("RULE_SELECTOR", {}, json.dumps(["RULE_SELECTOR", ["NET", ""]])))
        self.verdict(self.invoke(lines), 0)

    def test_invalid_record_and_duplicate_contract_pin_are_input_errors(self):
        self.assert_input_error(self.invoke(["broken record"]))
        self.assert_input_error(self.invoke(board(), contract='{"J1":{"1":"VCC","1":"GND"}}'))

    def test_truncated_record_and_nonsettled_header_are_not_fresh_evidence(self):
        # Both a V3 EPRU and a V4 file saved by the desktop omit the last separator.
        self.verdict(self.invoke(board()[:-1] + [pad("GND")[:-1]]), 0)
        self.assert_input_error(self.invoke(board()[:-1] + [pad("GND")[:-1], pad("GND", 2)]))
        self.assert_input_error(self.invoke(board()[:-1] + [pad("GND")[:-2]]))
        head, *rest = board()
        self.assert_input_error(self.invoke([head.replace('"ticket": 1', '"ticket": 1,"pend":true'), *rest]))

    def test_malformed_assignment_and_key_cannot_disappear(self):
        self.assert_input_error(self.invoke(board() + [record("PAD_NET", {"padNet": "wrong"},
                                                             '["PAD_NET","component-1",{},"p"]')]))
        self.assert_input_error(self.invoke(board() + [record("NET", {}, '["NET",{"x":1,"x":2}]')]))


if __name__ == "__main__":
    unittest.main()
