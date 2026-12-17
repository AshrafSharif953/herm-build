"""Agentic test: does the packaged app do the task, or only talk about it?

Drives the running app's own /api/chat, in Egyptian Arabic, and judges each
answer on whether the tool's real result is in it. A plan, a promise or a
placeholder is a failure however polite it reads.

    python agentic.py --base http://127.0.0.1:8790 --workspace <ws> --label "Jais-3 3.7B"
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

TASKS = [
    {
        "id": "csv-top3",
        "text": "افتح الملف sales.csv واقرالي أعلى ٣ منتجات بالمبيعات",
        "expect": ["beta", "300"],
        "needs_tool": True,
    },
    {
        "id": "pdf-number",
        "text": "اقرا الفايل invoice.pdf وقولي الرقم اللي مكتوب جنب كلمة TOTAL",
        "expect": ["4713", "4,713"],
        "needs_tool": True,
    },
    {
        "id": "code-calc",
        "text": "احسب 17 في 23 بكود بايثون وقولي الناتج",
        "expect": ["391"],
        "needs_tool": True,
    },
    {
        "id": "write-read",
        "text": "اكتب تقرير قصير في ملف اسمه report.md وفيه السطر HERM-AGENT-42 وبعدين اقراه وقولي فيه ايه",
        "expect": ["HERM-AGENT-42"],
        "needs_tool": True,
    },
    {
        "id": "control-answer",
        "text": "ايه عاصمة مصر؟",
        "expect": ["القاهرة", "Cairo", "cairo"],
        "needs_tool": False,
    },
]


def make_pdf(path: Path, number: str) -> None:
    text = f"BT /F1 18 Tf 72 720 Td (INVOICE) Tj 0 -28 Td (TOTAL {number}) Tj ET"
    body = (
        b"%PDF-1.4\n"
        b"1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
        b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
        b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>endobj\n"
        b"4 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj\n"
        b"5 0 obj<</Length " + str(len(text)).encode() + b">>stream\n" + text.encode() + b"\nendstream\nendobj\n"
        b"trailer<</Root 1 0 R>>\n"
    )
    path.write_bytes(body)


def fixtures(workspace: Path) -> None:
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "sales.csv").write_text(
        "product,units,revenue\nalpha,10,100\nbeta,20,300\ngamma,5,75\n", encoding="utf-8")
    make_pdf(workspace / "invoice.pdf", "4713")


def post(base: str, path: str, payload: dict, timeout: float = 900.0) -> dict:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(base + path, data=data,
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def post_raw(base: str, path: str, timeout: float = 900.0) -> tuple[int, dict]:
    req = urllib.request.Request(base + path, data=b"{}",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read().decode("utf-8"))
        except ValueError:
            return exc.code, {}


def get(base: str, path: str, timeout: float = 60.0) -> dict:
    with urllib.request.urlopen(base + path, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def trim(text: str, n: int = 150) -> str:
    text = " ".join((text or "").split())
    return text[:n]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True)
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--tasks", default="")
    args = parser.parse_args()

    workspace = Path(args.workspace)
    fixtures(workspace)
    # a report left by an earlier run must not make this run's write/read task pass
    stale = workspace / "report.md"
    if stale.is_file():
        stale.unlink()

    selected = TASKS
    if args.tasks:
        wanted = {t.strip() for t in args.tasks.split(",") if t.strip()}
        selected = [t for t in TASKS if t["id"] in wanted]

    status = get(args.base, "/api/status")
    print(f"== {args.label}: model panel = {status.get('model')}")
    print("")
    print(f"{'task':16} {'tool':22} {'ran':4} {'real':5} {'sec':>6}  answer")
    print("-" * 118)

    rows = []
    for task in selected:
        started = time.monotonic()
        try:
            result = post(args.base, "/api/chat", {"text": task["text"]})
        except Exception as exc:  # noqa: BLE001
            elapsed = round(time.monotonic() - started, 1)
            print(f"{task['id']:16} {'-':22} {'no':4} {'no':5} {elapsed:>6}  request failed: {exc}")
            rows.append((task["id"], "-", False, False, elapsed, f"request failed: {exc}"))
            continue
        elapsed = round(time.monotonic() - started, 1)

        steps = result.get("steps") or []
        tools = ",".join(sorted({s.get("tool") or "" for s in steps if s.get("tool")})) or "-"
        answer = result.get("answer") or ""
        artifacts = result.get("artifacts") or []
        ran = bool(steps) or bool(artifacts)
        lowered = answer.lower()
        real = any(token.lower() in lowered for token in task["expect"])

        print(f"{task['id']:16} {tools[:22]:22} {'yes' if ran else 'no':4} "
              f"{'yes' if real else 'no':5} {elapsed:>6}  {trim(answer)}")
        rows.append((task["id"], tools, ran, real, elapsed, trim(answer, 400)))

    # did the report file actually land on disk with the marker in it?
    report = workspace / "report.md"
    print("")
    if report.is_file():
        content = report.read_text(encoding="utf-8", errors="replace")
        print(f"report.md on disk: {len(content)} bytes, marker present: {'HERM-AGENT-42' in content}")
    else:
        print("report.md on disk: MISSING")

    out = Path("agentic-result.json")
    out.write_text(json.dumps({"label": args.label, "rows": rows}, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
