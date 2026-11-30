"""Asks the eval questions one by one to the WhatsApp agent and times every answer.

Usage: uv run python evals/run_evals.py <run name> [dataset] [--model NAME] [--times N] [--only 16,4]
  dataset: tema-ops-eval-fixed (default: fixed dates, right answers in evals/facts.py)
           or tema-ops-eval (the owner's original wording, with "yesterday" etc.)
  --model  another model than the bot's (AI_MODEL), e.g. claude-opus-5-5 or gemini-4-neon. Claude
           runs in CLAUDE_PROJECT with CLAUDE_ACCOUNT (.env) and needs:
           uv run --with langchain-google-vertexai --with "anthropic[vertex]" python evals/run_evals.py ...
  --effort for Claude: how much it may think (low, medium = Opus 5.5's default, high, xhigh, max)
  --times  ask every question N times (default 1), all in one LangSmith experiment
  --only   ask only these questions (their numbers), e.g. to try a new model on one question first
  --no-judge  skip the AI grader
On the fixed-date set every answer gets two scores in LangSmith:
  right_answer      1 = all required numbers are there (the same check as check_run.py; empty for
                    open-ended questions)
  right_conclusion  the AI grader (evals/judge.py), for questions with a checklist: 1 = it says what a
                    right answer must say and nothing it must not. Needs the two --with packages above.
Afterwards: uv run python evals/check_run.py <run name> compares the answers with the facts.
"""
import os
import sys

from langsmith import Client, evaluate

import check_run  # the right numbers per question (evals/facts.py → data/eval_facts.json)
import judge  # the AI grader
from tema_ops.agent.agent import build_agent
from tema_ops.whatsapp import app  # the same agent and answer rules the WhatsApp bot uses

FIXED = "tema-ops-eval-fixed"


def option(flag, default=None):
    return sys.argv[sys.argv.index(flag) + 1] if flag in sys.argv else default


def model_id(name):
    # "gemini-4-neon" → "google_genai:gemini-4-neon"; Claude ids and ids with a provider stay as they are
    return name if name.startswith("claude") or ":" in name else f"google_genai:{name}"


MODEL = option("--model")
if EFFORT := option("--effort"):
    os.environ["CLAUDE_EFFORT"] = EFFORT  # read by tema_ops/agent/model.py when the agent is built
agent =build_agent(app.WHATSAPP_RULES, remember=False, model_name=model_id(MODEL)) if MODEL else app.agent


def ask(inputs):
    # LangSmith calls this once per question and times it
    result = agent.invoke({"messages": [{"role": "user", "content": inputs["question"]}]})
    return {"answer": result["messages"][-1].text}


def right_answer(outputs, example):
    # The score in LangSmith: 1 = every required number is in the answer (check_run.py), 0 = not
    n = example.metadata["n"]
    status, detail = check_run.check(n, check_run.normalize((outputs or {}).get("answer")))
    return {"key": "right_answer", "score": None if status == "read" else int(status == "ok"),
            "comment": status + (f": {'; '.join(detail)}" if detail else "")}


def right_conclusion(outputs, example):
    # The AI grader's score in LangSmith, for questions with a checklist (evals/judge.py)
    n = example.metadata["n"]
    if n not in judge.CHECKLISTS:
        return {"key": "right_conclusion", "score": None, "comment": "no checklist for this question"}
    got = judge.grade(n, example.inputs["question"], (outputs or {}).get("answer"))
    return {"key": "right_conclusion", "score": int(got["passed"]),
            "comment": "ok" if got["passed"] else "; ".join(got["failed"])[:1000]}


if __name__ == "__main__":
    flags = {"--model", "--times", "--only", "--effort"}
    words = [a for i, a in enumerate(sys.argv[1:], 1) if not a.startswith("--") and sys.argv[i - 1] not in flags]
    name = words[0] if words else "baseline"  # name of this run in LangSmith, e.g. "fix-1a-…"
    dataset = words[1] if len(words) > 1 else FIXED  # the questions in LangSmith
    data = dataset
    if only := option("--only"):
        wanted = {int(n) for n in only.split(",")}
        data = [e for e in Client().list_examples(dataset_name=dataset) if e.metadata["n"] in wanted]
    results = evaluate(
        ask,                          # the function above
        data=data,
        evaluators=([right_answer] + ([] if "--no-judge" in sys.argv else [right_conclusion])
                    if dataset == FIXED else []),
        experiment_prefix=name,
        num_repetitions=int(option("--times", 1)),
        max_concurrency=0,            # one question at a time, like a real person
        metadata={"model": MODEL or "bot (AI_MODEL)", "effort": EFFORT or "default"},
    )

    # How long each answer took: when it ended minus when it started
    times = [(row["run"].end_time - row["run"].start_time).total_seconds() for row in results]
    print(f"Average reply time: {sum(times) / len(times):.1f} s over {len(times)} answers")
