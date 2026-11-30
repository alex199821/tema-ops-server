"""Replays the last step of a real chat with other models: same instructions, same question, same SQL
results. Only the model that writes the answer changes.

The chat of 29 Nov 2026 (trace 01a22469…, "another video on 29 June, same analysis"): Gemini 3.8 Flash ran
5 queries, then wrote an answer without the chicken sandwich's week-2 jump and the double's drop next to it.
Here each model gets exactly what Flash had before writing that answer, and writes it --times times.
If a model asks for one more query, it runs (read-only, needs the DB tunnel) and the model goes on.
Every answer is scored like eval #16 (run evals/facts.py first, so #16 has its right answers).

In LangSmith, under Datasets & Experiments: the dataset tema-ops-replay holds one example per replayed
chat (its trace and eval number; made on the first run). Each model is one experiment on it, named
replay-<model>-…, with --times answers and the score right_answer (1 = ok, 0 = not; the comment says
what's missing). Select several experiments there to compare them side by side.

Usage:
  uv run --with "anthropic[vertex]" python evals/replay_final.py MODEL [MODEL ...] [--times 3] [--dry]
    MODEL   a Gemini id (e.g. gemini-3.8-flash) or a Claude id (e.g. claude-opus-5-5); all go through
            Vertex AI. Claude has to be enabled in Model Garden first.
    --dry   only load the trace and show what the models would get (no model is called, free)
    --new-rules  add the glossary lines written after the chat to its instructions, to test a new
            rule on an old chat (the experiment is then named replay-<model>-new-rules-…)
    --fresh  leave out the chat's own SQL steps: the model starts the last question from scratch
            and runs its own queries (needs the DB tunnel; experiment replay-<model>-fresh-…)
Claude can run in another Google Cloud project than Gemini (.env):
    CLAUDE_PROJECT    the project where Claude is enabled (default: GOOGLE_CLOUD_PROJECT)
    CLAUDE_LOCATION   default global
    CLAUDE_ACCOUNT    a gcloud login (gcloud auth list) that may use CLAUDE_PROJECT; without it,
                      Claude uses the same login as Gemini
A copy of the answers also goes to data/replays/ (git-ignored: they hold real sales numbers).
"""
import json
import os
import sys
from datetime import datetime
from functools import cache
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

import check_run  # scores like the evals (evals/check_run.py)
from langchain_core.load import load
from langchain_core.messages import SystemMessage, ToolMessage, convert_to_messages
from langchain_core.utils.function_calling import convert_to_openai_tool
from langsmith import Client, evaluate

from tema_ops.agent.model import gcloud_credentials, get_model
from tema_ops.agent.tools import get_wolt_report, run_sql

DATASET = "tema-ops-replay"
CASES = {"01a22469-aa36-71eb-99d1-908df07295d4": 16}  # replayed chat (its trace) → its eval question
TOOLS = {t.name: t for t in (run_sql, get_wolt_report)}
MAX_EXTRA_ROUNDS = 5  # extra queries a model may run before it has to answer
FRESH_ROUNDS = 12  # --fresh: the model does the whole analysis itself (the bot took 5 queries)
OUT = Path("data/replays")


def to_message(m):
    # LangSmith keeps LangChain messages in their saved form ({"lc": 1, ...}) or as plain dicts.
    # allowed_objects: rebuild chat messages only, nothing else that may be in the saved data
    if isinstance(m, dict) and "lc" in m:
        return load(m, allowed_objects="messages")
    return convert_to_messages([m])[0]


@cache  # each chat is read from LangSmith once per run
def what_flash_had(trace):
    # The inputs of the last model call in the trace: the call that wrote the answer
    runs = Client().list_runs(project_name="tema-ops", trace_id=trace, run_type="llm")
    last = max(runs, key=lambda r: r.start_time)
    messages = last.inputs["messages"]
    if messages and isinstance(messages[0], list):  # one list per prompt; there was one prompt
        messages = messages[0]
    return [to_message(m) for m in messages], last


def new_rules(messages):
    # Glossary lines the chat's instructions didn't have yet (written after it)
    system = "".join(m.text for m in messages if m.type == "system")
    lines = "\n".join(f.read_text(encoding="utf-8") for f in sorted(Path("src/tema_ops").glob("*/glossary.md")))
    return [line for line in lines.splitlines() if line.strip() and line.strip() not in system]


def with_new_rules(messages):
    added = "\n".join(new_rules(messages))
    return [SystemMessage(m.text + "\n\n" + added) if m.type == "system" else m for m in messages]


def run_tool(name, args):
    if name == "get_wolt_report":
        return "The Wolt report file can't be made in this test."
    return TOOLS[name].invoke(args)


def ask_gemini(name, messages, rounds=MAX_EXTRA_ROUNDS):
    model = get_model(name=name if ":" in name else f"google_genai:{name}", timeout=180, tries=1)
    model = model.bind_tools(list(TOOLS.values()))
    messages, used, extra_sql = list(messages), {"input": 0, "output": 0}, []
    for _ in range(rounds + 1):
        reply = model.invoke(messages)
        tokens = reply.usage_metadata or {}
        used["input"] += tokens.get("input_tokens", 0)
        used["output"] += tokens.get("output_tokens", 0)
        if not reply.tool_calls:
            return reply.text, used, extra_sql
        messages.append(reply)
        for call in reply.tool_calls:
            extra_sql.append(call["args"].get("query", call["name"]))
            messages.append(ToolMessage(run_tool(call["name"], call["args"]), tool_call_id=call["id"]))
    return "", used, extra_sql


def claude_messages(messages):
    # LangChain messages → Claude's format. The system prompt goes separately.
    system, chat = "", []
    for m in messages:
        if m.type == "system":
            system += m.text
        elif m.type == "human":
            chat.append({"role": "user", "content": m.text})
        elif m.type == "ai":
            blocks = [{"type": "text", "text": m.text}] if m.text else []
            blocks += [{"type": "tool_use", "id": c["id"], "name": c["name"], "input": c["args"]}
                       for c in m.tool_calls]
            if blocks:
                chat.append({"role": "assistant", "content": blocks})
        elif m.type == "tool":
            chat.append({"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": m.tool_call_id, "content": m.text}]})
    return system, chat


def claude_tools():
    functions = [convert_to_openai_tool(t)["function"] for t in TOOLS.values()]
    return [{"name": f["name"], "description": f["description"], "input_schema": f["parameters"]}
            for f in functions]


def claude_project():
    return (os.environ.get("CLAUDE_PROJECT") or os.environ["GOOGLE_CLOUD_PROJECT"],
            os.environ.get("CLAUDE_LOCATION") or "global")


@cache  # one client for the whole run
def claude_client():
    from anthropic import AnthropicVertex  # only for this test: uv run --with "anthropic[vertex]"
    from langsmith.wrappers import wrap_anthropic
    credentials = None  # None: the usual login
    if account := os.environ.get("CLAUDE_ACCOUNT"):
        # The other login is used for Claude only; Gemini keeps the usual login. Renewed before
        # its token runs out (tema_ops/agent/model.py)
        try:
            credentials = gcloud_credentials(account)
        except RuntimeError as e:
            sys.exit(f"CLAUDE_ACCOUNT: {e}")
    project, location = claude_project()
    return wrap_anthropic(AnthropicVertex(project_id=project, region=location, credentials=credentials))


def ask_claude(name, messages, rounds=MAX_EXTRA_ROUNDS):
    client = claude_client()
    system, chat = claude_messages(messages)
    used, extra_sql = {"input": 0, "output": 0}, []
    for _ in range(rounds + 1):
        # No refusal fallback on purpose: the answer must come from the model under test
        reply = client.messages.create(model=name, max_tokens=16000, system=system, messages=chat,
                                       tools=claude_tools())
        used["input"] += reply.usage.input_tokens
        used["output"] += reply.usage.output_tokens
        if reply.stop_reason != "tool_use":
            text = "".join(b.text for b in reply.content if b.type == "text")
            return (text if reply.stop_reason != "refusal" else ""), used, extra_sql
        chat.append({"role": "assistant", "content": reply.content})  # unchanged, thinking blocks too
        results = []
        for b in reply.content:
            if b.type == "tool_use":
                extra_sql.append(b.input.get("query", b.name))
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": run_tool(b.name, b.input)})
        chat.append({"role": "user", "content": results})
    return "", used, extra_sql


def dataset(client):
    # The dataset with one example per replayed chat; made or completed on first use
    if client.has_dataset(dataset_name=DATASET):
        ds = client.read_dataset(dataset_name=DATASET)
    else:
        ds = client.create_dataset(DATASET, description="The final answer step of real chats that went wrong, "
                                   "replayed with other models (evals/replay_final.py)")
    have = {e.inputs.get("trace") for e in client.list_examples(dataset_id=ds.id)}
    for trace, n in CASES.items():
        if trace not in have:
            messages, _ = what_flash_had(trace)
            question = next(m.text for m in reversed(messages) if m.type == "human")
            client.create_example(inputs={"trace": trace, "n": n, "question": question}, dataset_id=ds.id)
    return ds


def fresh_start(messages):
    # The chat up to its last question: earlier questions and answers stay, the SQL steps go
    last = max(i for i, m in enumerate(messages) if m.type == "human")
    return messages[:last + 1]


def answer_with(name, add_rules=False, fresh=False):
    ask = ask_claude if name.startswith("claude") else ask_gemini

    def replay(inputs):
        # One row of the experiment: this model writes the final answer of this chat
        messages = what_flash_had(inputs["trace"])[0]
        messages = fresh_start(messages) if fresh else messages
        messages = with_new_rules(messages) if add_rules else messages
        text, used, extra_sql = ask(name, messages, FRESH_ROUNDS if fresh else MAX_EXTRA_ROUNDS)
        return {"answer": text, "tokens": used, "extra_sql": extra_sql}
    return replay


def right_answer(inputs, outputs):
    # The score in LangSmith: the same check as evals/check_run.py, against data/eval_facts.json
    n = inputs["n"]
    if n not in check_run.FACTS:
        return {"key": "right_answer", "score": None, "comment": f"no right answers for #{n} (run evals/facts.py)"}
    status, missing = check_run.check(n, check_run.normalize((outputs or {}).get("answer") or ""))
    return {"key": "right_answer", "score": int(status == "ok"),
            "comment": status + (f": missing {'; '.join(missing)}" if missing else "")}


def rows(name, results):
    # Each answer of one experiment, for the screen and data/replays/
    for i, row in enumerate(results, 1):
        run, scores = row["run"], row["evaluation_results"]["results"]
        out = run.outputs or {}
        used = out.get("tokens") or {}
        comment = scores[0].comment if scores else ""
        yield {"model": name, "try": i, "case": row["example"].inputs.get("n"),
               "status": comment.split(":")[0] if comment else "FAILED", "score": scores[0].score if scores else None,
               "seconds": round((run.end_time - run.start_time).total_seconds(), 1), "tokens": used,
               "extra_sql": out.get("extra_sql") or [], "comment": comment, "error": (run.error or "").strip().split("\n")[0][:300],
               "answer": out.get("answer") or ""}


def show(messages, run):
    kinds = [m.type for m in messages]
    print(f"Trace call {run.id} ({run.start_time:%d %b %H:%M} UTC): {len(messages)} messages "
          f"({kinds.count('human')} questions, {kinds.count('ai')} AI turns, {kinds.count('tool')} SQL results)")
    print(f"System prompt: {sum(len(m.text) for m in messages if m.type == 'system')} characters")
    print(f"Last question: {next(m.text for m in reversed(messages) if m.type == 'human')[:100]}")
    system, chat = claude_messages(messages)
    print("As Claude gets it:", " ".join(f"{c['role'][0]}{'*' if isinstance(c['content'], list) else ''}"
                                         for c in chat), "(u/a = user/assistant, * = tool blocks)")


def main():
    args = sys.argv[1:]
    times = int(args[args.index("--times") + 1]) if "--times" in args else 3
    models = [a for i, a in enumerate(args) if not a.startswith("--") and (i == 0 or args[i - 1] != "--times")]
    if not models and "--dry" not in args:
        sys.exit(__doc__)
    add_rules, fresh = "--new-rules" in args, "--fresh" in args
    for trace in CASES:
        show(*what_flash_had(trace))
        if add_rules:
            added = new_rules(what_flash_had(trace)[0])
            print(f"New rules added ({len(added)} lines):", *added, sep="\n  ")
        if fresh:
            kept = fresh_start(what_flash_had(trace)[0])
            print(f"Fresh: the model gets {len(kept)} messages (up to the last question) and runs its own SQL")
    project, location = claude_project()
    print(f"Claude would run in project {project} ({location}), "
          f"{'with CLAUDE_ACCOUNT' if os.environ.get('CLAUDE_ACCOUNT') else 'with the usual login'}")
    if "--dry" in args:
        return
    if any(name.startswith("claude") for name in models):
        claude_client()  # a login problem stops here, before any model costs money
    client = Client()
    data = dataset(client).name
    stamp, saved = f"{datetime.now():%Y-%m-%d_%H%M}", []
    for name in models:
        # One experiment per model; LangSmith times every answer and keeps its calls and score
        results = evaluate(answer_with(name, add_rules, fresh), data=data, evaluators=[right_answer],
                           client=client, num_repetitions=times, max_concurrency=0,
                           experiment_prefix=f"replay-{name}{'-fresh' if fresh else ''}"
                                             f"{'-new-rules' if add_rules else ''}",
                           description=f"{name} {'answers the last question from scratch' if fresh else 'writes the final answer'}"
                                       f" of replayed chats"
                                       f"{' (with the glossary lines written after them)' if add_rules else ''}",
                           metadata={"model": name, "replay": stamp, "new_rules": add_rules, "fresh": fresh})
        for r in rows(name, results):  # a failed answer shows up here, the others go on
            saved.append(r)
            used = r["tokens"]
            print(f"{name:26} #{r['try']}  {r['status']:10} {r['seconds']:6.1f} s  {used.get('input', 0):>6} in "
                  f"{used.get('output', 0):>5} out  {len(r['extra_sql'])} extra SQL  {r['comment']} {r['error']}")
        print(f"  → LangSmith experiment: {results.experiment_name}")
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"replay_{stamp}.json"
    path.write_text(json.dumps(saved, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nAnswers saved to {path}")
    for name in models:
        mine = [r for r in saved if r["model"] == name]
        ok = sum(r["status"] == "ok" for r in mine)
        print(f"{name:26} {ok}/{len(mine)} ok · avg {sum(r['seconds'] for r in mine) / len(mine):.1f} s")


if __name__ == "__main__":
    main()
