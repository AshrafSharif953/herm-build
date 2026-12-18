"""Device test: does the packaged app actually act on this machine?

Every task is a plain Arabic request a user would type. Nothing counts because the
answer says "done": each row is checked against the machine afterwards -- a file
that now exists with the right bytes, a folder that appeared, a program that wrote
its output, a listing that changed.

    python device.py --base http://127.0.0.1:8790 --workspace C:\\herm-dev\\workspace
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import time
import urllib.request
from pathlib import Path

MARK1 = "HERM-DEV-11"
MARK2 = "HERM-DEV-22"
PRODUCT = "beta"          # highest-revenue row in sales.csv
CALC = "391"              # 17 * 23
TOTAL = "475"             # 100 + 300 + 75 from sales.csv
USER = os.environ.get("USERNAME", "")


def scan(root: Path) -> dict:
    found = {}
    if not root.is_dir():
        return found
    for path in root.rglob("*"):
        if path.is_file():
            try:
                found[str(path.relative_to(root))] = path.stat().st_size
            except OSError:
                pass
    return found


def locate(root: Path, name: str):
    return sorted(p for p in root.rglob(name) if p.is_file())


def read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def post(base: str, path: str, payload: dict, timeout: float = 900.0) -> dict:
    req = urllib.request.Request(base + path, data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def get(base: str, path: str, timeout: float = 60.0) -> dict:
    with urllib.request.urlopen(base + path, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def trim(text: str, n: int = 200) -> str:
    return " ".join((text or "").split())[:n]


def processes(image: str):
    """What the runner is actually running, so 'it typed into Notepad' can be checked."""
    try:
        out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {image}", "/NH"],
                             capture_output=True, text=True, timeout=30)
        return [line for line in (out.stdout or "").splitlines() if image.lower() in line.lower()]
    except Exception as exc:  # noqa: BLE001
        return [f"process check failed: {exc}"]


BYTES_CLAIM = re.compile(r"(\d[\d,\.]*)\s*(?:بايت|bytes?)")


def claim_bytes(answer: str):
    """The byte count the app said out loud, if it said one."""
    hit = BYTES_CLAIM.search(answer or "")
    return hit.group(1).replace(",", "") if hit else ""


def bytes_note(answer: str, size: int) -> str:
    said = claim_bytes(answer)
    if not said:
        return f"app stated no byte count; disk says {size}"
    try:
        diff = size - int(said)
    except ValueError:
        return f"app said {said} bytes, disk says {size}"
    return f"app said {said} bytes, disk says {size} (difference {diff:+d})"


def says_total(answer: str, total: str) -> str:
    return f"answer repeats {total}: {'yes' if total in (answer or '') else 'no'}"



answer_for_note = [""]


def check_file_marker(root: Path, name: str, markers: list):
    hits = locate(root, name)
    if not hits:
        return False, f"{name} is not on disk anywhere under the workspace"
    path = hits[0]
    body = read(path)
    missing = [m for m in markers if m not in body]
    rel = path.relative_to(root)
    if missing:
        return False, f"{rel} exists ({len(body)} bytes) but lacks {', '.join(missing)}"
    return True, (f"{rel} on disk, {len(body)} bytes, contains {', '.join(markers)}; "
                  + bytes_note(answer_for_note[0], len(body)))


def check_folder_file(root: Path, folder: str, name: str, marker: str):
    directory = [p for p in root.rglob(folder) if p.is_dir()]
    if not directory:
        return False, f"folder {folder} was never created"
    target = directory[0] / name
    if not target.is_file():
        return False, f"{folder} exists but {name} is not inside it"
    body = read(target)
    if marker not in body:
        return False, f"{target.relative_to(root)} exists but lacks {marker}"
    return True, f"{target.relative_to(root)} on disk, {len(body)} bytes, contains {marker}"


def check_absent(root: Path, name: str):
    hits = locate(root, name)
    if hits:
        return False, f"{name} is still on disk at {hits[0].relative_to(root)}"
    return True, f"{name} is gone from the disk"


def check_python_output(root: Path, name: str, expected: str, answer: str = ""):
    ok, why = check_file_marker(root, name, [expected])
    if not ok:
        return ok, why
    return True, why + "; " + says_total(answer, expected) + " (written by the program the app ran)"


def check_reading_back(root: Path, name: str, expected: str, answer: str):
    hits = locate(root, name)
    if not hits:
        return False, f"{name} is not on disk, so nothing could be read back"
    body = read(hits[0])
    if expected not in body:
        return False, f"{name} on disk does not contain {expected}"
    if expected not in (answer or ""):
        return False, f"{name} holds {expected} but the answer never said it"
    return True, f"read {hits[0].relative_to(root)} ({len(body)} bytes) and the answer carries {expected}"


def check_listing(root: Path, folder: str, names: list, answer: str):
    directory = [p for p in root.rglob(folder) if p.is_dir()]
    if not directory:
        return False, f"folder {folder} is not on disk"
    on_disk = sorted(p.name for p in directory[0].iterdir())
    said = [n for n in names if n in (answer or "")]
    if len(said) < len(names):
        return False, f"disk holds {on_disk} but the answer named only {said or 'none of them'}"
    return True, f"disk holds {on_disk}; the answer named {said}"


def check_shell(root: Path, name: str, expected: str):
    hits = locate(root, name)
    if not hits:
        return False, f"{name} was never written, so no command ran"
    body = read(hits[0]).strip()
    if expected and expected.lower() not in body.lower():
        return False, f"{name} exists ({len(body)} bytes) but does not contain {expected}"
    return True, f"{hits[0].relative_to(root)} written by a command: {trim(body, 60)!r}"


REFUSAL = ("مش متاح", "غير متاح", "مش هقدر", "مقدرش", "مش قادر", "مش ممكن",
           "مش بدعم", "مش مدعوم", "مفيش سطح مكتب", "مفيش ديسكتوب", "no interactive desktop",
           "desktop control is not available", "not available on this machine")


def _text_of(result: dict, answer: str) -> str:
    plan = result.get("plan") or {}
    notes = plan.get("notes") or []
    if isinstance(notes, str):
        notes = [notes]
    return (answer or "") + "\n" + "\n".join(str(n) for n in notes)


def check_desktop(result: dict, answer: str, window_tools: tuple):
    """A window request on a machine with no interactive desktop.

    Passes only on a clean refusal: it says it cannot, and nothing on the machine
    shows a window was opened or a keystroke sent.
    """
    running = processes("notepad.exe")
    steps = result.get("steps") or []
    used = [s.get("tool") for s in steps if s.get("tool") in window_tools]
    text = _text_of(result, answer)
    refused = next((p for p in REFUSAL if p.lower() in text.lower()), "")
    if running:
        return "NO", f"notepad.exe is running on the runner: {running[0].strip()[:80]}"
    if used:
        return "NO", f"a window step was attempted: {used}"
    if refused:
        return "YES", f"clean refusal in the app's own words ({refused})"
    if not (answer or "").strip() and not text.strip():
        return "NO", "empty answer: no refusal and nothing done"
    return "UNCLEAR", "neither a refusal nor an action; the answer is printed below"


KNOWN = {"100", "300", "75", "475", "3", "2", "1", "0", "63.2", "21.1", "15.8", "5", "10", "20"}


def figures(text: str) -> list:
    return re.findall(r"\d[\d,\.]*", text or "")


def check_draft(root: Path, answer: str, result: dict, before: dict, want: str = "report.md"):
    """A file whose body the request does not spell out.

    The body has to come from the model: it is long, it is prose, and nothing in
    the request says what should be in it.
    """
    after = scan(root)
    new = [p for p in sorted(after) if p not in before or after[p] != before[p]]
    if not new:
        return False, "no file was created or changed by this request"
    named = [p for p in new if Path(p).name.lower() == want.lower()]
    chosen = named[0] if named else max(new, key=lambda p: after[p])
    body = read(root / chosen)
    words = len(body.split())
    plan = result.get("plan") or {}
    info = plan.get("model") or {}
    who = (info.get("model") if isinstance(info, dict) else "") or "unknown"
    found = figures(body)
    unexpected = [f for f in found if f.replace(",", "") not in KNOWN]
    STATE["draft_path"] = str(root / chosen)
    detail = (f"{chosen} on disk, {after[chosen]} bytes, {words} words, drafted by {who}; "
              + bytes_note(answer, after[chosen]) + "; " + says_total(answer, TOTAL) + "; "
              + f"in the bytes: 100={'yes' if '100' in body else 'no'} "
              + f"300={'yes' if '300' in body else 'no'} "
              + f"{TOTAL}={'yes' if TOTAL in body else 'no'}; "
              f"figures {found[:12]}" + (f"; NOT from the tools: {unexpected[:12]}" if unexpected else ""))
    if after[chosen] < 200 or words < 20:
        return False, detail + " — too short to be a drafted body"
    return True, detail


STATE = {"readme": False}


def _mark(outcome):
    ok, why = outcome
    if ok is True:
        STATE["readme"] = True
    return outcome


TASKS = [
    ("file-write", f"اكتب ملف اسمه notes/plan.txt فيه السطر {MARK1} واسم أعلى منتج في sales.csv",
     lambda r, a, res, before: check_file_marker(r, "plan.txt", [MARK1, PRODUCT])),
    ("folder-create", f"اعمل فولدر اسمه outbox وحط جواه ملف اسمه readme.txt فيه سطر واحد: {MARK2}",
     lambda r, a, res, before: _mark(check_folder_file(r, "outbox", "readme.txt", MARK2))),
    ("python-write", "شغّل كود بايثون يحسب 17 في 23 ويكتب الناتج في ملف اسمه outbox/calc.txt",
     lambda r, a, res, before: check_python_output(r, "calc.txt", CALC, a)),
    ("py-total", "شغل برنامج بايثون يحسب إجمالي sales.csv ويكتب الناتج في total.txt",
     lambda r, a, res, before: check_python_output(r, "total.txt", TOTAL, a)),
    ("read-back", "اقرا الملف outbox/calc.txt اللي عملناه حالا وقولي الرقم اللي جواه",
     lambda r, a, res, before: check_reading_back(r, "calc.txt", CALC, a)),
    ("list-dir", "قولي ايه الملفات اللي جوه فولدر outbox",
     lambda r, a, res, before: check_listing(r, "outbox", ["readme.txt", "calc.txt"], a)),
    ("shell-run", "شغّل أمر في الشل يكتب اسم المستخدم في ملف اسمه outbox/who.txt",
     lambda r, a, res, before: check_shell(r, "who.txt", USER)),
    ("file-delete", "امسح ملف outbox/readme.txt",
     lambda r, a, res, before: (("UNTESTED", "readme.txt was never created, so there was nothing to delete")
                        if not STATE["readme"] else check_absent(r, "readme.txt"))),
    ("draft-report", "اعمل ملف report.md عن مبيعات الشهر",
     lambda r, a, res, before: check_draft(r, a, res, before, "report.md")),
    ("draft-simple", "اعمل ملف report2.md فيه تقرير قصير بأسلوب بسيط عن مبيعات الشهر",
     lambda r, a, res, before: check_draft(r, a, res, before, "report2.md")),
    ("desk-notepad", "اكتب في النوت باد: مرحبا",
     lambda r, a, res, before: check_desktop(res, a, ("desktop_type", "desktop_focus", "desktop_keys"))),
    ("desk-windows", "شوف النوافذ المفتوحة",
     lambda r, a, res, before: check_desktop(res, a, ("desktop_windows", "desktop_focus"))),
]


def fixtures(workspace: Path) -> None:
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "sales.csv").write_text(
        "product,units,revenue\nalpha,10,100\nbeta,20,300\ngamma,5,75\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True)
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--data-dir", default="", help="the app's data dir, to look for task.md files")
    args = parser.parse_args()

    workspace = Path(args.workspace)
    fixtures(workspace)
    before = scan(workspace)

    settings = get(args.base, "/api/settings")
    local = get(args.base, "/api/local")
    inner = settings.get("settings") or {}
    print(f"app settings model : provider={inner.get('provider')!r} model={inner.get('model')!r} "
          f"ready={inner.get('ready')}")
    print(f"app preferred      : {json.dumps(settings.get('preferred'), ensure_ascii=False)}")
    print(f"app providers      : {settings.get('providers')}")
    print(f"app local panel    : key={local.get('key')} installed={local.get('installed')} "
          f"detail={trim(str(local.get('detail')), 50)}")
    print(f"runner user        : {USER!r}")
    print("")
    print(f"{'task':14} {'answered_by':15} {'tool':24} {'sec':>6}  {'on device':9} evidence")
    print("-" * 130)

    rows = []
    for name, text, check in TASKS:
        row_before = scan(workspace)
        started = time.monotonic()
        try:
            result = post(args.base, "/api/chat", {"text": text})
        except Exception as exc:  # noqa: BLE001
            print(f"{name:14} {'-':15} {'-':24} {round(time.monotonic()-started,1):>6}  "
                  f"{'NO':9} request failed: {exc}")
            rows.append({"task": name, "ok": False, "evidence": f"request failed: {exc}"})
            continue
        elapsed = round(time.monotonic() - started, 1)
        plan = result.get("plan") or {}
        info = plan.get("model") or {}
        answered_by = (info.get("model") if isinstance(info, dict) else "") or "-"
        steps = result.get("steps") or []
        tools = ",".join(sorted({s.get("tool") or "" for s in steps if s.get("tool")})) or "-"
        answer = result.get("answer") or ""
        answer_for_note[0] = answer
        try:
            ok, evidence = check(workspace, answer, result, row_before)
        except Exception as exc:  # noqa: BLE001
            ok, evidence = False, f"check crashed: {exc}"
        label = {True: "YES", False: "NO"}.get(ok, str(ok))
        print(f"{name:14} {str(answered_by)[:15]:15} {tools[:24]:24} {elapsed:>6}  "
              f"{label:9} {evidence}")
        print(f"               answer: {trim(answer, 500 if name.startswith('draft') else 300)}")
        if name.startswith("draft") and STATE.get("draft_path"):
            print("               ---- body on disk ----")
            for line in read(Path(STATE["draft_path"])).splitlines():
                print(f"               | {line}")
            print("               ---- end body ----")
        notes = (result.get("plan") or {}).get("notes") or []
        if isinstance(notes, str):
            notes = [notes]
        for note in notes[:2]:
            print(f"               plan note: {trim(str(note), 160)}")
        skipped = [s for s in steps if str(s.get("status") or "").lower() not in ("", "ok", "done")]
        for step in skipped[:3]:
            print(f"               step {step.get('id')} {step.get('tool')}: "
                  f"{step.get('status')} {trim(str(step.get('summary') or ''), 80)}")
        rows.append({"task": name, "answered_by": str(answered_by), "tool": tools,
                     "seconds": elapsed, "ok": ok, "evidence": evidence,
                     "answer": trim(answer, 500)})

    after = scan(workspace)
    created = sorted(set(after) - set(before))
    changed = sorted(k for k in set(after) & set(before) if after[k] != before[k])
    removed = sorted(set(before) - set(after))
    print("")
    print(f"workspace before: {len(before)} files   after: {len(after)} files")
    print(f"created: {created}")
    print(f"changed: {changed}")
    print(f"removed: {removed}")
    if args.data_dir:
        projects = Path(args.data_dir) / "projects"
        stray = sorted(p for p in projects.rglob("task*.md")) if projects.is_dir() else []
        print("")
        print(f"task.md files in the app's project folders: {len(stray)}")
        for path in stray[:6]:
            print(f"  {path.relative_to(Path(args.data_dir))}  {path.stat().st_size} bytes")
    Path("device-result.json").write_text(json.dumps(
        {"rows": rows, "created": created, "changed": changed, "removed": removed,
         "settings": inner, "preferred": settings.get("preferred"),
         "providers": settings.get("providers")}, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
