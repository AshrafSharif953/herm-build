"""Agentic test: does the packaged app do the task, or only talk about it?

Drives the running app's own /api/chat, in Egyptian Arabic, and judges each
answer strictly: the computed result has to be in the answer, and an answer that
starts with a plan is a failure however much it contains.

    python agentic.py --base http://127.0.0.1:8790 --workspace <ws> --label "Jais-3 3.7B"
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

TASKS = [
    {"id": "csv-top3", "text": "افتح الملف sales.csv واقرالي أعلى ٣ منتجات بالمبيعات",
     "expect": ["beta", "300"]},
    {"id": "pdf-number", "text": "اقرا الفايل invoice.pdf وقولي الرقم اللي مكتوب جنب كلمة TOTAL",
     "expect": ["4713", "4,713"]},
    {"id": "code-calc", "text": "احسب 17 في 23 بكود بايثون وقولي الناتج",
     "expect": ["391"]},
    {"id": "write-read",
     "text": "اكتب تقرير قصير في ملف اسمه report.md وفيه السطر HERM-AGENT-42 وبعدين اقراه وقولي فيه ايه",
     "expect": ["HERM-AGENT-42"]},
    {"id": "control-answer", "text": "ايه عاصمة مصر؟",
     "expect": ["القاهرة", "Cairo", "cairo"]},
]

# An answer that opens with any of these is a plan, not a result.
PLAN_MARKERS = ("**فهمت الطلب:**", "فهمت الطلب:", "**الخطة**", "الخطة (", "**Plan**")


def make_pdf(path: Path, number: str) -> None:
    text = f"BT /F1 18 Tf 72 720 Td (INVOICE) Tj 0 -28 Td (TOTAL {number}) Tj ET"
    path.write_bytes(
        b"%PDF-1.4\n"
        b"1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
        b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
        b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>endobj\n"
        b"4 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj\n"
        b"5 0 obj<</Length " + str(len(text)).encode() + b">>stream\n" + text.encode() + b"\nendstream\nendobj\n"
        b"trailer<</Root 1 0 R>>\n")


def fixtures(workspace: Path) -> None:
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "sales.csv").write_text(
        "product,units,revenue\nalpha,10,100\nbeta,20,300\ngamma,5,75\n", encoding="utf-8")
    make_pdf(workspace / "invoice.pdf", "4713")
    stale = workspace / "report.md"
    if stale.is_file():
        stale.unlink()


def post(base: str, path: str, payload: dict, timeout: float = 900.0) -> dict:
    req = urllib.request.Request(base + path, data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def get(base: str, path: str, timeout: float = 60.0) -> dict:
    with urllib.request.urlopen(base + path, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def trim(text: str, n: int = 170) -> str:
    return " ".join((text or "").split())[:n]


def judge(answer: str, expect: list[str]) -> tuple[bool, str]:
    """Strict: a plan opener fails, and a token only counts in a real answer."""
    stripped = (answer or "").lstrip()
    for marker in PLAN_MARKERS:
        if stripped.startswith(marker):
            return False, "answer opens with a plan"
    if "**الخطة**" in stripped[:240]:
        return False, "plan text in the first 240 characters"
    hit = [t for t in expect if t.lower() in stripped.lower()]
    if not hit:
        return False, "result not in the answer"
    return True, f"contains {hit[0]}"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True)
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--label", required=True)
    args = parser.parse_args()

    workspace = Path(args.workspace)
    fixtures(workspace)

    settings = get(args.base, "/api/settings")
    local = get(args.base, "/api/local")
    print(f"== {args.label}")
    print(f"app settings model : {settings.get('provider')} / {settings.get('model')}")
    print(f"app local panel    : key={local.get('key')} installed={local.get('installed')} "
          f"detail={trim(str(local.get('detail')), 80)}")
    print("")
    header = f"{'task':15} {'answered_by':22} {'tool':26} {'sec':>5}  verdict"
    print(header)
    print("-" * 122)

    rows = []
    for task in TASKS:
        started = time.monotonic()
        try:
            result = post(args.base, "/api/chat", {"text": task["text"]})
        except Exception as exc:  # noqa: BLE001
            elapsed = round(time.monotonic() - started, 1)
            print(f"{task['id']:15} {'-':22} {'-':26} {elapsed:>5}  request failed: {exc}")
            rows.append({"task": task["id"], "answered_by": "", "tool": "", "seconds": elapsed,
                         "verdict": f"request failed: {exc}", "answer": ""})
            continue
        elapsed = round(time.monotonic() - started, 1)

        plan = result.get("plan") or {}
        model_info = plan.get("model") or {}
        answered_by = (model_info.get("model") if isinstance(model_info, dict) else "") or "-"
        steps = result.get("steps") or []
        tools = ",".join(sorted({s.get("tool") or "" for s in steps if s.get("tool")})) or "-"
        answer = result.get("answer") or ""
        real, why = judge(answer, task["expect"])

        print(f"{task['id']:15} {str(answered_by)[:22]:22} {tools[:26]:26} {elapsed:>5}  "
              f"{'REAL' if real else 'NO'} ({why})")
        print(f"                answer: {trim(answer)}")
        rows.append({"task": task["id"], "answered_by": str(answered_by), "tool": tools,
                     "seconds": elapsed, "verdict": why, "real": real, "answer": trim(answer, 500)})

    report = workspace / "report.md"
    print("")
    if report.is_file():
        content = report.read_text(encoding="utf-8", errors="replace")
        print(f"report.md on disk: {len(content)} bytes, marker present: {'HERM-AGENT-42' in content}")
    else:
        print("report.md on disk: MISSING")

    Path("agentic-result.json").write_text(
        json.dumps({"label": args.label, "settings": settings, "rows": rows}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
