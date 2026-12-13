"""Bounded, read-only JLCEDA Pro CLI and stdio MCP diagnostics."""

import ctypes
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import threading
import time


MIN = (4, 1, 70)


def version(banner):
    match = re.search(r"(?im)^\s*(?:J?LCEDA|EasyEDA) Pro\s+v?(\d+)\.(\d+)\.(\d+)\b", banner)
    result = tuple(map(int, match.groups())) if match else ()
    if result < MIN:
        raise ValueError("requires an official CLI-capable desktop client >= 4.1.70")
    return result


def value_of(envelope):
    if isinstance(envelope, dict) and envelope.get("ok") is False and "REQUEST_TIMEOUT" in str(envelope.get("error")):
        raise TimeoutError("CLI execution may still be running; do not replay")
    if not isinstance(envelope, dict) or envelope.get("ok") is not True or "value" not in envelope:
        raise ValueError("CLI transport or command failed")
    result = envelope["value"]
    if isinstance(result, dict) and "ok" in result and result["ok"] is not True:
        raise ValueError("operation failed inside a successful CLI call")
    return result


def drc_passed(result):
    return isinstance(result, dict) and result.get("gate") is True and result.get("details") == []


def win_version(exe):
    """Read the PE version without running an old GUI even once."""
    lib = ctypes.windll.version
    path = ctypes.c_wchar_p(str(exe))
    size = lib.GetFileVersionInfoSizeW(path, None)
    if not 0 < size < 16_777_216:
        raise ValueError("missing Windows version resource")
    buf = ctypes.create_string_buffer(size)
    data = ctypes.POINTER(ctypes.c_uint32)()
    length = ctypes.c_uint()
    if (not lib.GetFileVersionInfoW(path, 0, size, buf)
            or not lib.VerQueryValueW(buf, ctypes.c_wchar_p("\\"), ctypes.byref(data), ctypes.byref(length))
            or length.value < 16 or data[0] != 0xFEEF04BD):
        raise ValueError("invalid Windows version resource")
    return data[2] >> 16, data[2] & 65535, data[3] >> 16


def resolve_exe(path, sha256=None):
    if path is None:
        # Never auto-execute a path found in a project, CWD, PATH, or a --tools-dir.
        manifest = Path.home() / ".codex/easyeda-tools/client.json"
        if not manifest.is_file():
            raise ValueError("pass --exe with the trusted absolute path of the V4 desktop executable")
        pin = json.loads(manifest.read_text(encoding="utf-8-sig"))
        path, sha256 = Path(pin["exe"]), pin["sha256"]
        if not isinstance(sha256, str) or not re.fullmatch("[0-9a-fA-F]{64}", sha256):
            raise ValueError("local client manifest requires a SHA-256 digest")
    if not path.is_absolute():
        raise ValueError("provide an absolute executable path")
    path = path.resolve(strict=True)
    if not path.is_file() or path.stem.lower() not in {"easyeda-pro", "lceda-pro"} or path.suffix.lower() not in {"", ".exe"}:
        raise ValueError("expected the official Pro executable, not an installer or a wrapper")
    if sha256 is not None:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1 << 20), b""):
                digest.update(chunk)
        if digest.hexdigest() != sha256.lower():
            raise ValueError("pinned client SHA-256 mismatch")
    if os.name == "nt" and win_version(path) < MIN:
        raise ValueError("refusing to launch a pre-4.1.70 GUI; V3 uses the Gateway")
    return path


class Client:
    def __init__(self, path):
        self.exe = resolve_exe(path)
        self.version = version(self.raw("--help"))

    def raw(self, *args):
        result = subprocess.run([str(self.exe), *map(str, args)], shell=False, cwd=self.exe.parent,
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=75)
        if result.returncode != 0:
            detail = (result.stderr or result.stdout).decode("utf-8", "replace").strip()
            if "REQUEST_TIMEOUT" in detail:
                raise TimeoutError("CLI execution may still be running; do not replay")
            raise ValueError(f"CLI {args[0]} failed (exit {result.returncode}): {detail[:280]}")
        return result.stdout.decode("utf-8-sig").strip()

    def call(self, *args):
        return value_of(json.loads(self.raw(*args)))

    def validate(self, path):
        raw = json.loads(self.raw("format", "validate", "--file", path.resolve(strict=True)))
        if raw.get("ok") is not True or not isinstance(raw.get("value"), dict):
            raise ValueError("format validation did not run")
        detail = raw["value"]
        return {"ok": detail.get("ok") is True and detail["summary"]["error"] == 0,
                "summary": detail["summary"], "problems": [
                    {k: p.get(k) for k in ("severity", "code", "fileLine", "field", "type")}
                    for p in detail.get("problems", [])[:25]]}


def status(client):
    doc = client.call("doctor")
    if type(doc.get("connected")) is not bool:
        raise ValueError("unexpected doctor connectivity flag")
    connected = doc["connected"] is True
    ready = connected and doc.get("versionMatch") is True and bool(doc.get("bridgeVersion"))
    if ready:
        ready = version("JLCEDA Pro " + doc["bridgeVersion"]) == client.version
    s = {"connected": connected, "ready": ready, "bridge_version": doc.get("bridgeVersion"),
         "endpoint": doc.get("endpoint"), "version_match": doc.get("versionMatch"), "sessions": []}
    if ready:
        s["mode"] = client.call("mode", "query")["mode"]
        s["sessions"] = client.call("session", "list")
        if not isinstance(s["sessions"], list):
            raise ValueError("unexpected session list")
    return s


def select(rows, session, project, owned=False):
    if not session or not project.is_absolute() or not project.is_file():
        raise ValueError("need session ID and an existing absolute project file")
    matches = [s for s in rows if s.get("sessionId") == session and s.get("status") == "alive"]
    if len(matches) != 1:
        raise ValueError("session missing, duplicated or no longer alive")
    row = matches[0]
    actual = Path(row.get("path") or "")
    if not actual.is_absolute() or not actual.is_file() or actual.resolve(strict=True) != project.resolve(strict=True):
        raise ValueError("session does not match project")
    if owned and (row.get("origin") != "cli" or row.get("headless") is not True):
        raise ValueError("not a headless CLI session")
    return row


def mcp_doctor_tool(tools):
    names = [t["name"] for t in tools if t["name"].endswith(".call")]
    if len(names) != 1 or names[0] not in {"lceda-pro.call", "easyeda-pro.call"}:
        raise ValueError("unsupported native MCP dialect")
    return names[0]


def mcp_doctor_result(result):
    blocks = result.get("content", [])
    if result.get("isError", False) is not False or len(blocks) != 1 or blocks[0].get("type") != "text":
        raise ValueError("unexpected MCP tools/call response")
    msg = json.loads(blocks[0]["text"])
    if msg.get("ok") is not True or msg.get("path") != "doctor" or type(msg.get("data", {}).get("connected")) is not bool:
        raise ValueError("MCP doctor did not confirm bridge state")
    return msg["data"]


def probe_mcp(client):
    """Exercise the actual server, not just codex mcp get or --mcp --help."""
    child = subprocess.Popen([str(client.exe), "--mcp", "stdio"], cwd=client.exe.parent,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    incoming = queue.Queue()
    deadline = time.monotonic() + 25

    def reader():
        # The official Windows binary emits an initial blank line.
        for _ in range(128):
            line = child.stdout.readline(1_048_577)
            if not line or len(line) > 1_048_576:
                break
            if line.strip():
                incoming.put(line)
        incoming.put(None)

    def rpc(method, params, number=None):
        msg = {"jsonrpc": "2.0", "method": method, "params": params}
        if number is not None:
            msg["id"] = number
        child.stdin.write(json.dumps(msg).encode("ascii") + b"\n")
        child.stdin.flush()
        if number is None:
            return
        while True:
            line = incoming.get(timeout=max(0.0, deadline - time.monotonic()))
            if line is None:
                raise ValueError("MCP stream ended or exceeded the probe limit")
            reply = json.loads(line)
            if reply.get("jsonrpc") != "2.0":
                raise ValueError("invalid JSON-RPC version")
            if "method" in reply and "id" not in reply:
                continue  # unrelated server notification
            if reply.get("id") != number or "error" in reply or not isinstance(reply.get("result"), dict):
                raise ValueError(f"unexpected MCP reply to {method}")
            return reply["result"]

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    try:
        hello = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                  "clientInfo": {"name": "pcb-workbench", "version": "1.0"}}, 1)
        rpc("notifications/initialized", {})
        catalogue = rpc("tools/list", {}, 2)
        if catalogue.get("nextCursor"):
            raise ValueError("unexpected paginated native tool catalogue")
        tools = catalogue["tools"]
        name = mcp_doctor_tool(tools)
        doc = mcp_doctor_result(rpc("tools/call", {"name": name, "arguments": {
            "path": "doctor", "input": {}}}, 3))
        if version(hello["serverInfo"]["name"] + " " + hello["serverInfo"]["version"]) != client.version:
            raise ValueError("MCP and CLI versions differ")
        return {"protocol": hello["protocolVersion"], "server": hello["serverInfo"],
                "tools": [t["name"] for t in tools], "doctor": doc}
    except queue.Empty:
        raise ValueError("MCP probe timed out") from None
    finally:
        try:
            child.stdin.close()
        except BrokenPipeError:
            pass
        try:
            child.wait(timeout=4)
        except subprocess.TimeoutExpired:
            child.kill()  # only the stdio subprocess created here; never the desktop bridge
            child.wait(timeout=4)
        thread.join(timeout=1)
        child.stdout.close()


def inspect_current(client, sid, project, kind=None, document=None):
    if client.version != (4, 1, 128):
        raise ValueError("current-tab probe validated only with desktop 4.1.128")
    if bool(kind) != bool(document) or (document and not document.strip()):
        raise ValueError("pair --drc pcb|sch with --document UUID")
    select(client.call("session", "list"), sid, project)
    params = {"path": project.resolve(strict=True).as_posix()}
    if kind:
        params.update(document=document, type={"pcb": 3, "sch": 1}[kind])
    info = client.call("invoke", "--session", sid, "--code-file",
                       Path(__file__).resolve().with_name("current-document.js"),
                       "--args", json.dumps(params, separators=(",", ":")), "--timeout", "55000")
    select(client.call("session", "list"), sid, project)
    if (not all(isinstance(info.get(k), str) and info[k] for k in ("project", "document", "tab"))
            or type(info.get("type")) is not int):
        raise ValueError("missing document identity")
    if kind and (info["document"] != document or info["type"] != params["type"]
                 or type(info["drc"].get("gate")) is not bool or not isinstance(info["drc"]["details"], list)):
        raise ValueError("unconfirmed target or strict DRC result")
    return info


def diagnose(args):
    if bool(args.project) != bool(args.session):
        raise ValueError("use --session and --project together")
    if args.inspect or args.drc or args.document is not None:
        if not args.session or bool(args.drc) != (args.document is not None) or args.document == "":
            raise ValueError("need --session and --project; --drc also requires --document")
    client = Client(args.exe)
    report = status(client)
    report.update(version=".".join(map(str, client.version)), session_matched=False,
                  scope="read-only diagnostics; no document activation, save or release decision")
    passed = report["ready"] or (not args.require_connected and not report["connected"])
    if args.session:
        select(report["sessions"], args.session, args.project)
        report["session_matched"] = True
        if args.inspect or args.drc:
            doc = inspect_current(client, args.session, args.project, args.drc, args.document)
            report["focused"] = doc
            if args.drc:
                passed = passed and drc_passed(doc["drc"])
                report["details_scope"] = "PCB categories, not issue count" if args.drc == "pcb" else "schematic entries"
    if not args.show_paths:
        report["sessions"] = [{k: s[k] for k in ("sessionId", "origin", "headless", "status") if k in s}
                              for s in report["sessions"]]
    if args.mcp:
        mcp = probe_mcp(client)
        doc = mcp.pop("doctor")
        mcp["same_bridge"] = (doc.get("connected") is report["connected"]
                              and doc.get("endpoint") == report["endpoint"]
                              and doc.get("bridgeVersion") == report["bridge_version"]
                              and doc.get("versionMatch") == report["version_match"])
        report["mcp"] = mcp
        passed = passed and mcp["same_bridge"]
    if args.source:
        report["format"] = [client.validate(p) for p in args.source]
        passed = passed and all(f["ok"] for f in report["format"])
    report["requested_checks_passed"] = passed
    print(json.dumps(report, indent=2))
    return 0 if passed else 1
