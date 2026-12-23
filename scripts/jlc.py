"""Headless JLCEDA Pro runner. Python 3.10+, standard library only."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

HERE = Path(__file__).resolve().parent
VERSION = "7.0.0"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    def unique(items):
        obj = dict(items)
        require(len(items) == len(obj), f"Duplicate keys in {path}")
        return obj
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=unique)


def emit(data, path=None):
    text = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)
    if path:
        with Path(path).open("x", encoding="utf-8") as f:
            f.write(text + "\n")
    else:
        print(text)


def cli(*argv):
    exe = os.environ.get("JLCEDA_CLI") or shutil.which("lceda-pro") or shutil.which("easyeda-pro")
    require(exe, "Put lceda-pro on PATH or set JLCEDA_CLI to its absolute executable path")
    p = subprocess.run([exe, *argv], capture_output=True)
    try:
        result = json.loads(p.stdout)
    except ValueError as exc:
        raise RuntimeError((p.stderr or p.stdout).decode(errors="replace")[:800] or "CLI returned no JSON") from exc
    if p.returncode or result.get("ok") is not True:
        raise RuntimeError(json.dumps(result.get("error", result), ensure_ascii=False)[:2000])
    return result.get("value")


def invoke(sid, code, args, seconds):
    # Pass the data as a literal in a temporary script to avoid Windows argv limits.
    # Deliberately expose only args as __CLI__ to these async bodies.
    data = json.dumps(args, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    source = "return await (async (__CLI__)=>{\n" + code + "\n})({args:JSON.parse(" + json.dumps(data) + ")});"
    with tempfile.TemporaryDirectory(prefix="jlceda-run-") as tmp:
        file = Path(tmp) / "invoke.js"
        file.write_text(source, encoding="utf-8")
        return cli("invoke", "--session", sid, "--code-file", file.as_posix(), "--timeout", str(seconds * 1000))


def evaluate(check, board, profile):
    import circuit
    import integrity
    import trace_model
    import power
    require(profile.get("pcbId") == check.get("pcbId") == board["pcbId"] and board["pcbId"],
            "Profile and target PCB must match")
    require(set(profile) <= {"pcbId", "circuit", "integrity", "loads","impedance","coverage","mesh","avl","stackRules","signalPairs","powerBudget"} and len(profile)>1,
            "Unknown or empty review profile")
    audits = {}
    import advanced, engineering
    for key in ("stackRules","signalPairs","powerBudget"):
        if key in profile:
            audits[key]=engineering.audit(board,check,key,profile[key])
    for key in ("impedance","coverage","mesh"):
        if key in profile:
            audits[key]=advanced.analyze(board,key,profile[key])
    if "avl" in profile:
        audits["avl"]=advanced.approved(check,profile["avl"])
    if "circuit" in profile:
        audits["circuit"] = circuit.audit(check, profile["circuit"])
    if "integrity" in profile:
        audits["integrity"] = integrity.audit(board, profile["integrity"])
    if "loads" in profile:
        try:
            model = trace_model.convert(board, profile["loads"])
            cases = [power.analyze(x) for x in model["cases"]]
            audits["dc"] = {"pass": all(x["status"] == "computed" for x in cases),
                            "note": model["note"], "cases": cases}
        except (ValueError, KeyError, ArithmeticError, TypeError, AttributeError) as exc:
            audits["dc"] = {"pass": False, "incomplete": True, "issues": [str(exc)]}
    issues = [k + " review failed" for k,v in audits.items() if v["pass"] is not True]
    if board.get("stackupConsistent") is not True:
        issues.append("Active copper layers and physical stackup disagree")
    return {"version": VERSION, "reviews": audits, "issues": issues, "viaCount":len(board["vias"]),
            "layers": board["copperLayers"], "pass": not issues and check["pass"] is True}


def review_session(sid, code, args, timeout, profile):
    base = dict(args, action="check")
    check = invoke(sid, code, base, timeout)
    snapshot = (HERE / "board.js").read_text(encoding="utf-8")
    request = dict(action="inspect", pcbId=args["pcbId"], pads=True, copper=True, bbox=False)
    if set(profile).intersection(("coverage","mesh","stackRules","signalPairs")):
        request["geometry"]=True
    board = invoke(sid, snapshot, request, timeout)
    review = evaluate(check, board, profile)
    if args["action"] == "export" and review["pass"]:
        fresh = invoke(sid, snapshot, request, timeout)
        if fresh != board:
            review["issues"].append("PCB changed during review. Recheck on a stable copy")
            review["pass"] = False
    if args["action"] == "export" and review["pass"]:
        # Recheck the circuit and design in the actual export invocation.
        before = {k: check[k] for k in ("schematic", "pcb")}
        check = invoke(sid, code, dict(args, expected=before), timeout)
    if args.get("production") and args["action"]=="export" and review["pass"] and check["pass"]:
        check["_snapshot"] = board
    check["review"] = review
    check["issues"].extend(review["issues"])
    check["pass"] = check["pass"] and review["pass"]
    return check


def session(project, uuid, script, args, timeout, profile=None):
    path = project.as_posix() if project else None
    op = cli("open", "--headless", "true", *(["--path", path] if path else []))
    sid = op["sessionId"]
    require(op.get("headless") is True and sid, "Unexpected open result. Inspect session before proceeding")
    try:
        if path:
            require(Path(op["path"]).resolve() == project, "Unexpected project path")
        else:
            require(not op.get("path"), "Expected an empty session")
        if uuid:
            require(invoke(sid, "return await eda.dmt_Project.openProject(__CLI__.args.id);", {"id": uuid}, 90)
                    is True, "Cannot open requested project UUID")
        if path or uuid:
            end = time.monotonic() + 65
            while True:
                if invoke(sid, "return await eda.dmt_Project.waitForReady(__CLI__.args.id,5000);",
                          {"id": path or uuid}, 15) is True:
                    break
                require(time.monotonic() < end, "Project not ready. Check mode, path and editor logs")
                time.sleep(0.5)
        code = script.read_text(encoding="utf-8-sig")
        if profile is not None:
            return review_session(sid, code, args, timeout, profile)
        result = invoke(sid, code, args, timeout)
        require(result is not None and result is not False and
                not (isinstance(result, dict) and result.get("ok") is False), "Script returned failure or no result")
        return result
    finally:
        failed = sys.exc_info()[0] is not None
        try:
            closed = cli("session", "close", "--session", sid, "--destroy", "true")
            require(closed.get("status") == "closed", str(closed))
        except Exception as exc:
            print(f"Close failed for own session {sid}: {exc}", file=sys.stderr)
            if not failed:
                raise


def new_project(directory):
    directory = directory.resolve()
    require(not directory.exists(), "Use a new, non-existing project directory")
    directory.mkdir(parents=True)
    index = directory / (directory.name + ".eprj3")
    emit({"name": directory.name, "format": "folder",
          "profile": {"boards": {}, "schematics": {}, "sheets": {}, "pcbs": {}},
          "config": {"settings": {}, "defaultSheet": ""}}, index)
    # The editor initializes the blank index with Board1, PCB1 and a first page.
    previous = None
    for attempt in range(4):
        tree = session(index, None, HERE / "project.js", {}, 90)
        if (tree == previous and len(tree["boards"]) == 1 and tree["pages"] and tree["pcbs"]
                and any(directory.rglob("*.esch2")) and any(directory.rglob("*.epcb2"))):
            return {"project": index.as_posix(), "reads":attempt+1, **tree}
        previous = tree
        if attempt < 3:
            time.sleep(0.5)
    raise ValueError(f"Initialization not confirmed. Inspect {index}, do not recreate over it")


def validate_files(result, directory, action):
    expected = {"board.dsn"} if action == "dsn" else {"Gerber.zip", "BOM.xlsx", "Positions.xlsx"}
    require({f["name"] for f in result["files"]} == expected, "Incomplete export")
    for item in result["files"]:
        file = directory / item["name"]
        require(file.is_file() and file.stat().st_size == item["bytes"] > 0, f"Missing or truncated {file}")
        if file.suffix in (".zip", ".xlsx"):
            with zipfile.ZipFile(file) as z:
                names = [n for n in z.namelist() if z.getinfo(n).file_size]
                require(names and z.testzip() is None, f"Corrupt {file}")
                if file.suffix == ".xlsx":
                    require("xl/workbook.xml" in names and any(n.startswith("xl/worksheets/") for n in names),
                            f"Invalid workbook {file}")
                else:
                    require(any(n.lower().endswith((".gbr", ".gtl", ".gbl", ".ger", ".gko")) for n in names),
                            "No recognized Gerber layer")
                    layers = result.get("review", {}).get("layers", [])
                    if layers:
                        ext = {Path(n).suffix.lower() for n in names}
                        needed = {".gtl", ".gbl", ".gko"} | {f".g{i}" for i in range(1,len(layers)-1)}
                        require(not needed-ext, f"Missing or unknown JLC copper/outline layer extensions: {needed-ext}")
                        if result["review"].get("viaCount"):
                            require(".drl" in ext, "Vias present but no drill file")
                    item["layers"] = names
        else:
            require(b"(pcb" in file.read_bytes()[:1024].lower(), "Unrecognized DSN")
        item["sha256"] = hashlib.sha256(file.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=VERSION)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("new", "list", "run", "check", "export", "dsn", "ses"):
        cmd = commands.add_parser(action)
        cmd.add_argument("--report", type=Path, help="Write JSON to a new file instead of stdout")
        if action == "new":
            cmd.add_argument("--dir", type=Path, required=True, help="New local project directory")
            continue
        target = cmd.add_mutually_exclusive_group(required=action != "run")
        target.add_argument("--project", type=Path, help="Local .eprj3/.eprj2 index file")
        target.add_argument("--uuid", help="Explicit online project UUID, opened in a new session")
        cmd.add_argument("--timeout", type=int, default=300, help="Per-invoke seconds")
        if action == "run":
            cmd.add_argument("--script", required=True, type=Path, help="Trusted JS async body")
            cmd.add_argument("--args", type=Path, help="JSON object file")
        if action in ("check", "export", "dsn", "ses"):
            cmd.add_argument("--pcb", required=action != "check")
        if action in ("check", "export"):
            cmd.add_argument("--page", required=action == "export")
            cmd.add_argument("--design", type=Path, help="Intended nets, noConnects, stacked")
            cmd.add_argument("--profile", type=Path, help="Design, routing, SI and power rules on fresh data")
        if action in ("export", "dsn"):
            cmd.add_argument("--out", required=True, type=Path, help="New directory only")
        if action == "export":
            cmd.add_argument("--production",action="store_true",help="Check placement, BOM and CAM before verified.json")
        if action == "ses":
            cmd.add_argument("--file", required=True, type=Path)
            cmd.add_argument("--write", action="store_true", required=True)
    ns = parser.parse_args()
    if ns.report:
        require(ns.report.parent.is_dir() and not ns.report.exists(), "Use a fresh report path in an existing folder")
    if ns.action == "new":
        emit(new_project(ns.dir), ns.report)
        return 0
    require(1 <= ns.timeout <= 86400, "Invalid timeout")
    project = ns.project.resolve(strict=True) if ns.project else None
    if project:
        require(project.is_file() and project.suffix.lower() in (".eprj2", ".eprj3"), "Expected a local project file")
    if ns.uuid is not None:
        require(ns.uuid.strip() and not any(x in ns.uuid for x in "/\\:"), "Expected a project UUID")
    action = ns.action
    profile = None
    script = HERE / "verify.js"
    args = {"action": action, "pageId": getattr(ns, "page", None), "pcbId": getattr(ns, "pcb", None)}
    if action == "list":
        script = HERE / "project.js"
    elif action == "run":
        script = ns.script.resolve(strict=True)
        args = read(ns.args) if ns.args else {}
        require(isinstance(args, dict), "Expected JSON object")
        require(script not in (HERE / "verify.js", HERE / "project.js"),
                "Use list, check, export, dsn or ses instead")
        require(project or ns.uuid or (not args.get("write") and args.get("action") in ("search", "geometry", "libraries")),
                "Specify a project except for library queries")
        if args.get("action") == "autoroute":
            require(ns.timeout * 1000 > args.get("timeoutMs", 120000) + 60000, "Increase --timeout for routing")
    elif action == "ses":
        file = ns.file.resolve(strict=True)
        require(file.suffix.lower() == ".ses" and file.is_file() and file.stat().st_size, "Expected nonempty SES")
        args.update(file=file.as_posix(), write=True)
    if action in ("export", "check"):
        require(ns.page or ns.pcb, "Specify --page and/or --pcb")
        if ns.design:
            args["design"] = read(ns.design)
            require(isinstance(args["design"], dict), "Expected design object")
        if ns.profile:
            profile = read(ns.profile)
            require(isinstance(profile, dict) and ns.pcb and ns.page and ns.design,
                    "--profile requires a rules object, --page, --pcb and --design")
            require(profile.get("pcbId") == ns.pcb, "Wrong PCB profile")
    if action in ("export", "dsn"):
        if action=="export" and ns.production:
            require(profile is not None, "--production requires --profile and --design")
            args["production"]=True
        folder = ns.out.resolve()
        require(ns.report is None or ns.report.resolve() != folder, "Choose a separate report path")
        folder.mkdir(parents=True, exist_ok=False)
        args["output"] = folder.as_posix()
    result = session(project, ns.uuid, script, args, ns.timeout, profile)
    if action=="run" and script==HERE/"board.js" and (
            args.get("action")=="autoroute" or (args.get("action")=="route" and result.get("normalized"))):
        post=session(project, ns.uuid, HERE/"verify.js",dict(action="check",pcbId=args["pcbId"]),ns.timeout)
        result["needsIndependentCheck"]=False
        result["needsFullDesignCheck"]=True
        result["postRoute"]=post
        result["pass"]=post["pass"]
    if action in ("check", "export"):
        result.update(version=VERSION, profileApplied=profile is not None, designChecked=bool(ns.design))
    if action in ("export", "dsn") and result.get("pass", True):
        if action=="export" and ns.production:
            import production
            board=result.pop("_snapshot")
            try:
                validate_files(result,folder,action)
                result["production"]=production.verify(folder,result,board)
                if not result["production"]["pass"]:
                    raise ValueError("Silkscreen intersects mask openings. Inspect cam-review overlays")
            except Exception as exc:
                result["pass"]=False
                result["issues"].append("Production review: "+str(exc))
                emit(result,folder/"rejected.json")
        else:
            validate_files(result, folder, action)
        if result.get("pass",True):
            emit(result, folder / "verified.json")
    post=result.get("postRoute",result) if isinstance(result,dict) else {}
    if isinstance(post.get("pcb"),dict) and post["pcb"].get("details"):
        from diagnostics import routing
        post["routingDiagnostics"]=routing(post)
    emit(result, ns.report)
    return 1 if isinstance(result, dict) and result.get("pass") is False else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        sys.exit(main())
    except Exception as error:
        print(f"ERROR: {error}", file=sys.stderr)
        sys.exit(2)

