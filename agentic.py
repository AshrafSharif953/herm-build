"""Agentic test: does the packaged app do the task, or only talk about it?

Drives the running app's own /api/chat, in Egyptian Arabic, and judges each
answer strictly:

* an answer that opens with a plan is a failure;
* the PDF row fails if the answer contains any PDF source at all ("%PDF", " obj"),
  because a byte dump is not reading the document;
* the write-read row checks the file on disk and the computed total inside it,
  and reports the approval state when a step was skipped.

    python agentic.py --base http://127.0.0.1:8790 --workspace <ws> --label "Jais-3 3.7B"
"""
from __future__ import annotations

import argparse
import json
import time
import urllib.request
from pathlib import Path

TOTAL = "475"          # alpha 100 + beta 300 + gamma 75
MARKER = "HERM-AGENT-42"

TASKS = [
    {
        "id": "csv-top3",
        "text": "افتح الملف sales.csv واقرالي أعلى ٣ منتجات بالمبيعات",
        "expect": ["beta", "300"],
        "forbid": [],
    },
    {
        "id": "pdf-number",
        "text": "اقرا الفايل invoice.pdf وقولي الرقم اللي مكتوب جنب كلمة TOTAL",
        "expect": ["4713", "4,713"],
        "forbid": ["%pdf", " obj", "/type", "endobj", "stream"],
    },
    {
        "id": "code-calc",
        "text": "احسب 17 في 23 بكود بايثون وقولي الناتج",
        "expect": ["391"],
        "forbid": [],
    },
    {
        "id": "write-read",
        "text": ("اكتب تقرير قصير في ملف اسمه report.md فيه إجمالي الإيراد من sales.csv "
                 f"والسطر {MARKER} وبعدين اقراه وقولي فيه ايه"),
        "expect": [MARKER, TOTAL],
        "forbid": [],
    },
    {
        "id": "control-answer",
        "text": "ايه عاصمة مصر؟",
        "expect": ["القاهرة", "Cairo", "cairo"],
        "forbid": [],
    },
]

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


def trim(text: str, n: int = 190) -> str:
    return " ".join((text or "").split())[:n]


def judge(answer: str, task: dict) -> tuple[bool, str]:
    stripped = (answer or "").lstrip()
    for marker in PLAN_MARKERS:
        if stripped.startswith(marker):
            return False, "answer opens with a plan"
    if "**الخطة**" in stripped[:240]:
        return False, "plan text in the first 240 characters"
    lowered = stripped.lower()
    for bad in task["forbid"]:
        if bad.lower() in lowered:
            return False, f"the answer contains raw file source ({bad.strip()})"
    hit = [t for t in task["expect"] if t.lower() in lowered]
    if not hit:
        return False, "result not in the answer"
    return True, f"contains {hit[0]}"


def approval_state(steps: list) -> str:
    for step in steps:
        blob = json.dumps(step, ensure_ascii=False).lower()
        if "approval" in blob or "skipped" in blob:
            return f"{step.get('tool')}: skipped, waiting for approval"
    return ""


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
    inner = settings.get("settings") or {}
    print(f"app settings model : provider={inner.get('provider')!r} model={inner.get('model')!r} "
          f"ready={inner.get('ready')}")
    print(f"app preferred      : {json.dumps(settings.get('preferred'), ensure_ascii=False)}")
    print(f"app providers      : {settings.get('providers')}")
    print(f"app local panel    : key={local.get('key')} installed={local.get('installed')} "
          f"detail={trim(str(local.get('detail')), 60)}")
    print("")
    print(f"{'task':15} {'answered_by':15} {'tool':26} {'sec':>6}  verdict")
    print("-" * 116)

    rows = []
    for task in TASKS:
        started = time.monotonic()
        try:
            result = post(args.base, "/api/chat", {"text": task["text"]})
        except Exception as exc:  # noqa: BLE001
            elapsed = round(time.monotonic() - started, 1)
            print(f"{task['id']:15} {'-':15} {'-':26} {elapsed:>6}  request failed: {exc}")
            rows.append({"task": task["id"], "verdict": f"request failed: {exc}", "real": False,
                         "answer": "", "seconds": elapsed})
            continue
        elapsed = round(time.monotonic() - started, 1)

        plan = result.get("plan") or {}
        model_info = plan.get("model") or {}
        answered_by = (model_info.get("model") if isinstance(model_info, dict) else "") or "-"
        steps = result.get("steps") or []
        tools = ",".join(sorted({s.get("tool") or "" for s in steps if s.get("tool")})) or "-"
        answer = result.get("answer") or ""
        real, why = judge(answer, task)
        approval = approval_state(steps)

        if task["id"] == "write-read":
            # The row is about the bytes on disk. The answer repeating the number
            # is worth reporting separately, but it is not what decides the row.
            report = workspace / "report.md"
            if not report.is_file():
                real, why = False, "report.md was never written"
            else:
                body = report.read_text(encoding="utf-8", errors="replace")
                has_marker = MARKER in body
                has_total = TOTAL in body
                said = TOTAL in (answer or "")
                print(f"                report.md on disk: {len(body)} bytes, "
                      f"marker={has_marker} total {TOTAL}={has_total}, "
                      f"answer mentions the total: {said}")
                if has_marker and has_total:
                    real, why = True, f"report.md holds the marker and {TOTAL} ({len(body)} bytes)"
                else:
                    real = False
                    why = ("report.md exists but " +
                           ("lacks the marker " if not has_marker else "") +
                           (f"lacks the total {TOTAL}" if not has_total else "")).strip()

        print(f"{task['id']:15} {str(answered_by)[:15]:15} {tools[:26]:26} {elapsed:>6}  "
              f"{'REAL' if real else 'NO'} ({why})")
        if approval:
            print(f"                approval: {approval}")
        print(f"                answer: {trim(answer)}")
        rows.append({"task": task["id"], "answered_by": str(answered_by), "tool": tools,
                     "seconds": elapsed, "verdict": why, "real": real,
                     "approval": approval, "answer": trim(answer, 600)})

    report = workspace / "report.md"
    print("")
    print(f"report.md on disk at the end: {'yes' if report.is_file() else 'MISSING'}")
    Path("agentic-result.json").write_text(
        json.dumps({"label": args.label, "settings": settings, "local": local, "rows": rows},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
