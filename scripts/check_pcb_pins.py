"""Read settled EasyEDA Pro PCB logs and compare selected pad-net assignments."""

import argparse
import hashlib
from io import BytesIO
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from zipfile import BadZipFile, ZipFile


MAX_SOURCE = 128 * 1024 * 1024
MAX_RECORDS = 400_000


def check_digest(actual, expected):
    if expected is not None:
        if not re.fullmatch("[0-9A-Fa-f]{64}", expected):
            raise ValueError("expected SHA-256 must be exactly 64 hexadecimal digits")
        if actual != expected.lower():
            raise ValueError("input SHA-256 mismatch; recheck the approved revision")


def source_snapshot(path, expected=None):
    """Pin the complete on-disk file, then parse those same bytes, not a reopened path."""
    ext = path.suffix.lower()
    if ext not in {".zip", ".epro2", ".epru", ".epcb2"}:
        raise ValueError("expected .epcb2, .epru or a ZIP/.epro2 with one EPRU; not a live project database")
    if not path.is_file() or path.stat().st_size > MAX_SOURCE:
        raise ValueError("need a regular PCB source file up to 128 MiB")
    with path.open("rb") as stream:
        raw = stream.read(MAX_SOURCE + 1)
    if len(raw) > MAX_SOURCE:
        raise ValueError("PCB source exceeds the 128 MiB input limit")
    actual = hashlib.sha256(raw).hexdigest()
    check_digest(actual, expected)
    if ext in {".zip", ".epro2"}:
        with ZipFile(BytesIO(raw)) as archive:
            entries = [i for i in archive.infolist() if not i.is_dir() and i.filename.lower().endswith(".epru")]
            if len(entries) != 1:
                raise ValueError("ZIP must contain exactly one .epru member")
            if entries[0].file_size > MAX_SOURCE:
                raise ValueError("EPRU exceeds the 128 MiB input limit")
            return archive.read(entries[0]).decode("utf-8-sig"), actual
    # Preserve the original text digest's universal newline convention.
    return raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n"), actual


def read_source(path):
    return source_snapshot(path)[0]


def strict_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate JSON key")
        obj[key] = value
    return obj


def invalid_number(number):
    raise ValueError(f"invalid JSON number {number}")


def normalized_id(head, kind, index):
    value = head.get("id", kind if kind in {"META", "DELETE_DOC"} else None)
    if isinstance(value, str) and value.startswith("["):
        value = json.loads(value, parse_constant=invalid_number, object_pairs_hook=strict_object)
    # Native keys can contain null (PRIMITIVE) and nested tuples (RULE_SELECTOR).
    if isinstance(value, list) and value and isinstance(value[0], str):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"unsupported PCB atom ID at line {index}")
    return value


def documents(text, doc_type):
    """Resolve revisions within each document; embedded footprints are separate namespaces."""
    boards = {}
    current = None
    decoder = json.JSONDecoder(object_pairs_hook=strict_object, parse_constant=invalid_number)
    client = ""
    lines = text.rstrip().split("\n")
    for index, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line:
            continue
        if index > MAX_RECORDS:
            raise ValueError("too many source records")
        head, end = decoder.raw_decode(line)
        tail = line[end:].lstrip()
        # A native save can omit the last separator. Still require complete JSON.
        if (not isinstance(head, dict) or not tail.startswith("||") or len(tail) < 3
                or not tail.endswith("|") and index != len(lines)):
            raise ValueError(f"invalid EPRU record at line {index}")
        kind = head.get("type")
        if not isinstance(kind, str) or not kind:
            raise ValueError(f"missing record type at line {index}")
        if kind != "DOCHEAD" and current is None:
            continue
        raw_body = tail[2:].removesuffix("|").strip()
        body = decoder.decode(raw_body) if raw_body else None
        if body == "":
            body = None
        if body is not None and not isinstance(body, dict):
            raise ValueError(f"unexpected record body at line {index}")
        if kind == "DOCHEAD":
            if not body or not body.get("docType"):
                raise ValueError(f"incomplete document header at line {index}")
            current = None
            if body["docType"] == doc_type:
                if any(head.get(k) for k in ("pend", "revoke", "pending", "revoked")):
                    raise ValueError("unsettled document header; export a settled snapshot")
                uuid = body.get("uuid")
                if not isinstance(uuid, str) or not uuid:
                    raise ValueError("PCB header is missing its UUID")
                current = boards.setdefault(uuid, {})
                client = body.get("client", "")
                if not isinstance(client, str):
                    raise ValueError("invalid PCB client")
            continue
        if any(head.get(k) for k in ("pend", "revoke", "pending", "revoked")) or kind in {"PEND", "REVOKE"}:
            raise ValueError("unsettled PCB revisions; export a settled snapshot")
        if kind == "DELETE_DOC" and (not body or type(body.get("isDelete")) is not bool):
            raise ValueError(f"invalid document deletion at line {index}")
        if kind == "META" and body is None:
            raise ValueError(f"empty document metadata at line {index}")
        key = normalized_id(head, kind, index)
        ticket = head.get("ticket")
        if type(ticket) is not int or ticket < 0:
            raise ValueError(f"invalid revision ticket at line {index}")
        # A record can change type. Do not let the old type survive in a second bucket.
        old = current.get(key)
        if old and ticket == old[0] and (kind, body) != old[2:]:
            if not old[1] or not client or client == old[1]:
                raise ValueError("ambiguous same-ticket PCB revisions; export a settled snapshot")
        if old is None or (ticket, client) > old[:2]:
            current[key] = ticket, client, kind, body
    result = {}
    for uuid, revisions in boards.items():
        live = {(kind, key): body for key, (_, _, kind, body) in revisions.items() if body is not None}
        if any(k == "DELETE_DOC" and b.get("isDelete") for (k, _), b in live.items()):
            continue
        result[uuid] = live
    return result


def select_board(text, selector):
    if selector is not None and not selector.strip():
        raise ValueError("empty board selector")
    matches = []
    for uuid, live in documents(text, "PCB").items():
        titles = {b.get("title") for (k, _), b in live.items() if k == "META"}
        if selector is None or selector == uuid or selector in titles:
            matches.append((uuid, live))
    if len(matches) != 1:
        raise ValueError(f"expected exactly one matching PCB; found {len(matches)} (select by UUID with --pcb)")
    return matches[0]


def compare(live, expected):
    if not isinstance(expected, dict) or not expected:
        raise ValueError("expected non-empty {designator: {pad: net}} JSON")
    components = {cid for kind, cid in live if kind == "COMPONENT"}
    names = defaultdict(set)
    refs = defaultdict(set)
    pads = defaultdict(set)
    for (kind, obj_id), body in live.items():
        if kind == "ATTR" and body.get("key") == "Designator":
            cid, ref = body.get("parentId"), body.get("value")
            if cid in components and isinstance(ref, str):
                names[cid].add(ref)
                refs[ref].add(cid)
        if kind == "PAD_NET":
            fields = json.loads(obj_id)
            if not isinstance(fields, list) or len(fields) != 4 or fields[0] != "PAD_NET":
                raise ValueError("unsupported PCB pad-net ID")
            _, cid, pad, _ = fields
            net = body.get("padNet")
            if (not isinstance(cid, str) or type(pad) not in (str, int) or type(fields[3]) not in (str, int)
                    or net is not None and not isinstance(net, str)):
                raise ValueError("unsupported PCB pad-net assignment")
            pads[cid, str(pad)].add(net or "")
    results = []
    for ref, wanted in expected.items():
        if not ref.strip() or not isinstance(wanted, dict) or not wanted:
            raise ValueError("each designator must have a non-empty pad contract")
        ids = refs[ref]
        for pin, net in wanted.items():
            if not pin.strip() or not isinstance(net, str) or not net.strip():
                raise ValueError("each expected pin and net must be a non-empty string")
            actual = set()
            if len(ids) == 1:
                cid = next(iter(ids))
                actual = pads[cid, pin]
                if len(names[cid]) != 1:
                    verdict = "ambiguous-designator"
                elif not actual:
                    verdict = "missing-pad-assignment"
                elif len(actual) > 1:
                    verdict = "conflicting-pad-assignments"
                else:
                    verdict = "match" if actual == {net} else "wrong-net"
            else:
                verdict = "ambiguous-designator" if ids else "missing-designator"
            results.append(dict(ref=ref, pad=pin, expected=net, actual=sorted(actual), result=verdict))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("contract", type=Path, help="UTF-8 JSON mapping designator to {pad: net}")
    parser.add_argument("--pcb", help="exact PCB UUID or unique title")
    parser.add_argument("--expect-sha256", help="approved digest of the entire input file")
    args = parser.parse_args()
    try:
        text, sha = source_snapshot(args.source, args.expect_sha256)
        raw = args.contract.read_bytes()
        expected = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=strict_object)
        uuid, live = select_board(text, args.pcb)
        results = compare(live, expected)
    except (OSError, ValueError, BadZipFile, RuntimeError, TypeError, AttributeError, OverflowError) as exc:
        print(f"Input error: {exc}", file=sys.stderr)
        return 2
    passed = all(row["result"] == "match" for row in results)
    print(json.dumps(dict(pcb=uuid, scope="requested PCB pad-net assignments", passed=passed, pins=results,
                          input_sha256=sha, input_pinned=args.expect_sha256 is not None,
                          contract_sha256=hashlib.sha256(raw).hexdigest()),
                     ensure_ascii=True, indent=2))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
