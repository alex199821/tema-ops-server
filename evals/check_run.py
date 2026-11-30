"""Compares the answers of eval runs with the facts from evals/facts.py (read-only: it only reads LangSmith).

For every question it looks for the right numbers in the answer text:
  ok       every required number is there
  missing  a required number isn't there (shows the right value)
  wrong    a number that means a known mistake is there (e.g. orders + receipts added up)
  read     open-ended question: nothing is required, read the answer next to the facts
  FAILED   no answer at all (e.g. Google timed out)
Finding a number doesn't prove the whole answer is right, and a missing one can be a fair rounding:
it's a quick first check. Read the answers marked missing or wrong.

A run made with run_evals.py --times N has N answers per question: each is checked, "ok 2, missing 1"
means 2 of 3 had the numbers. The cost per answer is what LangSmith prices the model calls at.

Usage: uv run python evals/check_run.py <run name> [<run name> ...]
  e.g. uv run python evals/check_run.py flash-3.8 flash-3.7 gemini-4-hydrogen
  -v       also print every answer that isn't ok
  --judge  also let the AI grader (evals/judge.py) check the questions that have a checklist: costs one
           model call per answer (graded answers are cached). Needs:
           uv run --with langchain-google-vertexai --with "anthropic[vertex]" python evals/check_run.py …
"""
import json
import os
import re
import statistics
import sys
from collections import defaultdict
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from dotenv import load_dotenv
from langsmith import Client

load_dotenv()

FACTS = {int(n): f for n, f in json.loads(Path("data/eval_facts.json").read_text(encoding="utf-8")).items()}
# In the original dataset these say "yesterday" / "last N days": their facts only fit runs made on
# 25 Nov 2026 (Tbilisi), when "yesterday" was 24 Nov
RELATIVE = {1, 2, 3, 6, 7, 8, 9}


def rounded(v, places):
    # Rounds like people do (923.05 → 923.1), not like floats sometimes do
    return str(Decimal(str(v)).quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP))


def patterns(value):
    # The ways a number can appear in an answer: 2991.5 → "2991.5", "2991.50";
    # 982.02 → also "982.0" and "982"; 923.05 → also "923.1"
    v = abs(value)
    if v == int(v):
        return [rf"(?<![\d.]){int(v)}(?:\.0+)?(?!\d|\.\d)"]
    exact = f"{v:.2f}".rstrip("0")
    found = [rf"(?<![\d.]){re.escape(exact)}0*(?!\d)", rf"(?<![\d.]){re.escape(rounded(v, 1))}(?!\d)"]
    if v >= 100:  # big numbers are often rounded to whole numbers; small ones would match by chance
        found.append(rf"(?<![\d.]){rounded(v, 0)}(?!\d|\.\d)")
    return found


def has(answer, value):
    return value is not None and any(re.search(p, answer) for p in patterns(value))


def check(n, answer):
    facts = FACTS[n]
    values = facts["values"]
    if not answer:
        return "FAILED", []
    bad = [name for name in facts["wrong"] if has(answer, values[name])]
    if bad:
        return "wrong", [f"{name}={values[name]}" for name in bad]
    if not facts["required"]:
        return "read", []
    missing = [group for group in facts["required"] if not any(has(answer, values[name]) for name in group)]
    if missing:
        return "missing", [" or ".join(f"{name}={values[name]}" for name in group) for group in missing]
    return "ok", []


def normalize(text):
    # "2,991.50" / "2 991.50" → "2991.50"; then the Georgian decimal comma: "37 892,50" → "37892.50"
    text = re.sub(r"(?<=\d)[,\s ](?=\d{3}(?!\d))", "", text or "")
    return re.sub(r"(?<=\d),(?=\d{1,2}(?!\d))", ".", text)


def load_run(client, name):
    # The newest experiment whose name starts with this run name
    projects = [p for p in client.list_projects(name_contains=name) if p.name.startswith(name)]
    if not projects:
        sys.exit(f"No run called {name}")
    project = max(projects, key=lambda p: p.start_time)
    dataset = client.read_dataset(dataset_id=project.reference_dataset_id)
    n_of = {e.id: e.metadata["n"] for e in client.list_examples(dataset_id=dataset.id)}
    runs = list(client.list_runs(project_id=project.id))
    calls = defaultdict(int)
    for r in runs:
        if r.run_type == "llm":
            calls[r.trace_id] += 1
    answers = defaultdict(list)  # question number → its answers (several with run_evals.py --times)
    for r in runs:
        if r.parent_run_id is None and r.reference_example_id in n_of:
            seconds = (r.end_time - r.start_time).total_seconds() if r.end_time else None
            cost = getattr(r, "total_cost", None)  # USD, as LangSmith prices the model calls
            answers[n_of[r.reference_example_id]].append({
                "answer": normalize((r.outputs or {}).get("answer")), "seconds": seconds, "calls": calls[r.trace_id],
                "cost": float(cost) if cost is not None else None,
                "tbilisi_day": (r.start_time + timedelta(hours=4)).date().isoformat()})
    return project.name, dataset.name, answers


def main():
    names = [a for a in sys.argv[1:] if not a.startswith("-")]
    verbose = "-v" in sys.argv
    if not names:
        sys.exit(__doc__)
    judge = None
    if "--judge" in sys.argv:
        os.environ["LANGSMITH_PROJECT"] = "tema-ops-judge"  # the grader's calls, apart from the real chats
        import judge
    client = Client()
    table = {}
    for name in names:
        full, dataset, answers = load_run(client, name)
        print(f"\n=== {full}  (dataset {dataset})")
        results = {}  # question number → one (status, detail) per answer
        for n in sorted(FACTS):
            tries = answers.get(n, [])
            if not tries:
                results[n] = [("not run", [])]
            else:
                # "yesterday" wasn't 24 Nov for answers of the original set made on another day
                results[n] = [("other date", []) if dataset != "tema-ops-eval-fixed" and n in RELATIVE
                              and a["tbilisi_day"] != "2026-11-25" else check(n, a["answer"]) for a in tries]
            statuses = [s for s, _ in results[n]]
            status = statuses[0] if len(set(statuses)) == 1 else ", ".join(
                f"{s} {statuses.count(s)}" for s in dict.fromkeys(statuses))
            if len(tries) > 1:
                status += f" (of {len(tries)})"
            detail = list(dict.fromkeys(d for _, ds in results[n] for d in ds))
            timed = [a for a in tries if a["seconds"] is not None]
            time = (f"{statistics.mean(a['seconds'] for a in timed):5.1f} s, "
                    f"{statistics.mean(a['calls'] for a in timed):.0f} calls") if timed else ""
            print(f"  #{n:<2} {status:24} {time:20} {'; '.join(detail)}")
            if verbose:
                for a, (s, _) in zip(tries, results[n]):
                    if s in ("missing", "wrong"):
                        print(f"        answer: {a['answer'][:600]}")
        everything = [a for tries in answers.values() for a in tries]
        done = [a for a in everything if a["seconds"] is not None]
        statuses = [s for rs in results.values() for s, _ in rs]
        ok = statuses.count("ok")
        checked = sum(1 for s in statuses if s in ("ok", "missing", "wrong", "FAILED"))
        avg = statistics.mean(a["seconds"] for a in done) if done else 0
        med = statistics.median(a["seconds"] for a in done) if done else 0
        calls = statistics.mean(a["calls"] for a in done) if done else 0
        costs = [a["cost"] for a in everything if a["cost"] is not None]
        cost = statistics.mean(costs) if costs else None
        money = f" · ${cost:.3f}/answer (${sum(costs):.2f} in all)" if costs else ""
        print(f"  → {ok}/{checked} ok · avg {avg:.1f} s · median {med:.1f} s · {calls:.1f} calls/answer{money}")
        graded = None
        if judge:
            graded = [0, 0]
            for n in sorted(judge.CHECKLISTS):
                grades = [judge.grade(n, FACTS[n]["question"], a["answer"]) for a in answers.get(n, [])]
                graded[0] += sum(g["passed"] for g in grades)
                graded[1] += len(grades)
                print(f"  AI grader #{n:<2} {sum(g['passed'] for g in grades)}/{len(grades)} pass")
                for i, g in enumerate(grades, 1):
                    for why in g["failed"]:
                        print(f"        answer {i}: {why[:170]}")
            print(f"  → AI grader: {graded[0]}/{graded[1]} pass")
        table[full] = (ok, checked, avg, med, calls, cost, graded)
    if len(table) > 1:
        print("\nrun                              ok        avg     median  calls   $/answer  AI grader")
        for full, (ok, checked, avg, med, calls, cost, graded) in table.items():
            price = f"{cost:9.3f}" if cost is not None else "        ?"
            ai = f"{graded[0]:>5}/{graded[1]}" if graded else ""
            print(f"{full:32} {ok:>3}/{checked:<3}  {avg:6.1f} s {med:6.1f} s {calls:6.1f} {price}  {ai}")


if __name__ == "__main__":
    main()
