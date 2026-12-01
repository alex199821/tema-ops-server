"""The AI grader: a second model reads an answer and checks it against the question's checklist
(the "checklist" of the question in evals/facts.py), with the right numbers filled in from
data/eval_facts.json.

It catches what the number check (check_run.py) can't: a wrong conclusion built on the right numbers
(#13: "Friday was normal" while the old branches fell 9%), or the right point said in another way
(a % against a longer average instead of the raw numbers).

The grader is Claude Opus 5.5 at medium effort, in CLAUDE_PROJECT with CLAUDE_ACCOUNT; JUDGE_MODEL changes
it. Opus is also one of the tested models, so check it against hand grades before trusting it on Opus's
own answers. One call per answer.
Grades are kept in data/judge_cache.json (git-ignored), so the same answer is never graded twice.
"""
import hashlib
import json
import os
from pathlib import Path

import check_run
from facts import QUESTIONS

from tema_ops.agent.model import get_claude, get_model

CHECKLISTS = {q["n"]: q["checklist"] for q in QUESTIONS if "checklist" in q}
JUDGE_MODEL = os.environ.get("JUDGE_MODEL", "claude-opus-5-5")
CACHE = Path("data/judge_cache.json")

INSTRUCTIONS = """You grade one answer of a sales bot for a café chain against a checklist.
The checklist says what a right answer must contain and what it must not do; the right numbers are filled in.
Judge only what the answer says. Numbers may be rounded, written differently (16 377, 16,377, 16.4k) or given as a %
instead of raw numbers: a point is met if the answer clearly says the same thing, in any words or language.
A fair method other than the checklist's (another fair baseline, the same days of both periods, per day instead of
totals) also meets a point if it shows the same thing, even when its numbers differ.
Be strict about conclusions: a point about a conclusion is met only if the answer draws it itself, not if the reader
would have to work it out from the numbers.
For each point, write the reason first, then decide; the decision must agree with the reason.
Reply with JSON only, one entry per checklist point, in the same order, each "why" one short sentence:
{"must": [{"why": "...", "met": true}], "must_not": [{"why": "...", "broken": false}]}"""


class Filled(dict):
    def __missing__(self, key):  # a number not computed yet stays visible as {name}
        return "{" + key + "}"


def checklist_for(n):
    values = Filled({k: int(v) if isinstance(v, float) and v.is_integer() else v  # 254.0 → 254
                     for k, v in check_run.FACTS.get(n, {}).get("values", {}).items()})
    c = CHECKLISTS[n]
    return [p.format_map(values) for p in c["must"]], [p.format_map(values) for p in c["must_not"]]


def ask_judge(prompt):
    if JUDGE_MODEL.startswith("claude"):
        model = get_claude(JUDGE_MODEL, timeout=120, effort="medium")
    else:
        model = get_model(name=JUDGE_MODEL if ":" in JUDGE_MODEL else f"google_genai:{JUDGE_MODEL}", timeout=120)
    return model.invoke([("system", INSTRUCTIONS), ("human", prompt)]).text


def read_json(text):
    return json.loads(text[text.index("{"): text.rindex("}") + 1])


def load_cache():
    try:
        return json.loads(CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def grade(n, question, answer):
    # → {"passed": bool, "failed": [points not met or broken], "points": the grader's reasons}
    must, must_not = checklist_for(n)
    prompt = (f"Question: {question}\n\nChecklist, MUST:\n" + "\n".join(f"{i}. {p}" for i, p in enumerate(must, 1))
              + "\n\nChecklist, MUST NOT:\n" + ("\n".join(f"{i}. {p}" for i, p in enumerate(must_not, 1)) or "(none)")
              + f"\n\nThe answer:\n{answer or '(no answer)'}")
    # The instructions are in the key too: when they change, every answer is graded again
    key = hashlib.sha256(f"{JUDGE_MODEL}\n{INSTRUCTIONS}\n{prompt}".encode()).hexdigest()
    cache = load_cache()
    if key not in cache:
        cache[key] = read_json(ask_judge(prompt))
        CACHE.parent.mkdir(exist_ok=True)
        CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
    got = cache[key]
    failed = [f"missing: {p}" for p, g in zip(must, got.get("must", [])) if not g.get("met")]
    failed += [f"wrong: {p}" for p, g in zip(must_not, got.get("must_not", [])) if g.get("broken")]
    if len(got.get("must", [])) != len(must) or len(got.get("must_not", [])) != len(must_not):
        failed.append("the grader didn't answer every point")
    return {"passed": not failed and bool(answer), "failed": failed, "points": got}
