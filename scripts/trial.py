"""Apply a placement proposal on a new local copy and verify independently."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import sys

from jlc import HERE, emit, read, require, session


def files(root):
    hashes = {}
    for dirpath, folders, names in os.walk(root):
        for item in folders + names:
            path = Path(dirpath) / item
            require(not path.is_symlink() and not (getattr(path.lstat(), "st_file_attributes", 0) & 1024),
                    "Links or junctions are not supported in project copies")
            if path.is_file():
                hashes[str(path.relative_to(root))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


def trial(index, folder, plan, page, design, profile):
    index, folder = index.resolve(strict=True), folder.resolve()
    root = index.parent
    require(index.is_file() and index.suffix.lower() == ".eprj3" and len(list(root.glob("*.eprj3"))) == 1,
            "Expected a dedicated local eprj3 directory with one project")
    require(not folder.exists() and not folder.is_relative_to(root), "Choose a new directory outside the original")
    require(plan["action"] == "place" and plan["write"] is False and plan["baseline"] and plan["placements"],
            "Use the optimizer's unmodified place.json")
    pcb = plan["pcbId"]
    require(profile.get("pcbId") == pcb and page and design.get("nets"), "Need matching profile and design")
    initial = files(root)
    folder.mkdir(parents=True)
    copied = folder / root.name
    shutil.copytree(root, copied)
    require(files(copied) == initial, "Snapshot verification failed")
    project = copied / index.name
    inspect = dict(action="inspect", pcbId=pcb, pads=True, copper=True)
    verify = dict(action="check", pageId=page, pcbId=pcb, design=design)
    def run(name, args, rules=None):
        return session(project, None, HERE / name, args, 300, rules)
    baseline = run("board.js", inspect)
    emit(baseline, folder / "before.json")
    result = run("board.js", dict(plan, write=True))
    emit(result, folder / "moves.json")
    observed = run("board.js", inspect)
    emit(observed, folder / "after.json")
    actual = {c["ref"]: c for c in observed["components"]}
    expected = {c["ref"]: dict(c) for c in plan["baseline"]}
    for move in plan["placements"]:
        expected[move["ref"]].update(move)
    require(set(actual)==set(expected) and len(actual)==len(observed["components"]), "Component list changed")
    for ref, item in expected.items():
        require(all(abs(actual[ref][key]-item[key])<.001 for key in ("x","y"))
                and abs((actual[ref]["rotation"]-item["rotation"]+180)%360-180)<.001
                and all(actual[ref][k]==item[k] for k in ("locked","layer")), "Pose mismatch "+ref)
    check = run("verify.js", verify, profile)
    require(files(root) == initial, "Original changed during trial")
    check.update(originalUnchanged=True, candidate=project.as_posix(), appliedToOriginal=False)
    emit(check, folder / "trial.json")
    return check


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("project", "plan", "design", "profile", "out"):
        parser.add_argument("--"+arg, type=Path, required=True)
    parser.add_argument("--page", required=True)
    ns = parser.parse_args()
    try:
        r = trial(ns.project, ns.out, read(ns.plan), ns.page, read(ns.design), read(ns.profile))
        print("Original unchanged. Candidate check:", r["pass"], r["issues"])
        sys.exit(int(not r["pass"]))
    except Exception as exc:
        print(f"Trial incomplete: {exc}", file=sys.stderr)
        sys.exit(2)
