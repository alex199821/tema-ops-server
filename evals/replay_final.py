"""Replays the last step of a real chat with other models: same instructions, same question, same SQL
results. Only the model that writes the answer changes.

The chat of 29 Nov 2026 (trace 01a22469…, "another video on 29 June, same analysis"): Gemini 3.8 Flash ran
5 queries, then wrote an answer without the chicken sandwich's week-2 jump and the double's drop next to it.
Here each model gets exactly what Flash had before writing that answer, and writes it --times times.
If a model asks for one more query, it runs (read-only, needs the DB tunnel) and the model goes on.
Every answer is scored like eval #16 (run evals/facts.py first, so #16 has its right answers).

Usage:
  uv run --with "anthropic[vertex]" python evals/replay_final.py MODEL [MODEL ...] [--times 3] [--dry]
    MODEL   a Gemini id (e.g. gemini-3.8-flash) or a Claude id (e.g. claude-opus-5-5); all go through
            Vertex AI. Claude has to be enabled in Model Garden first.
    --dry   only load the trace and show what the models would get (no model is called, free)
Answers go to data/replays/ (git-ignored: they hold real sales numbers).
The calls are traced in LangSmith under the project tema-ops-replay, apart from the real chats.
"""
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

os.environ["LANGSMITH_PROJECT"] = "tema-ops-replay"  # keep test calls out of the real chat traces

from dotenv import load_dotenv

load_dotenv()

import check_run  # scores like eval #16 (evals/check_run.py)
from langchain_core.load import load
from langchain_core.messages import ToolMessage, convert_to_messages
from langchain_core.utils.function_calling import convert_to_openai_tool
from langsmith import Client

from tema_ops.agent.model import get_model
from tema_ops.agent.tools import get_wolt_report, run_sql

TRACE = "01a22469-aa36-71eb-99d1-908df07295d4"
TOOLS = {t.name: t for t in (run_sql, get_wolt_report)}
MAX_EXTRA_ROUNDS = 5  # extra queries a model may run before it has to answer
OUT = Path("data/replays")


def to_message(m):
    # LangSmith keeps LangChain messages in their saved form ({"lc": 1, ...}) or as plain dicts.
    # allowed_objects: rebuild chat messages only, nothing else that may be in the saved data
    if isinstance(m, dict) and "lc" in m:
        return load(m, allowed_objects="messages")
    return convert_to_messages([m])[0]


def what_flash_had():
    # The inputs of the last model call in the trace: the call that wrote the answer
    runs = Client().list_runs(project_name="tema-ops", trace_id=TRACE, run_type="llm")
    last = max(runs, key=lambda r: r.start_time)
    messages = last.inputs["messages"]
    if messages and isinstance(messages[0], list):  # one list per prompt; there was one prompt
        messages = messages[0]
    return [to_message(m) for m in messages], last


def run_tool(name, args):
    if name == "get_wolt_report":
        return "The Wolt report file can't be made in this test."
    return TOOLS[name].invoke(args)


def ask_gemini(name, messages):
    model = get_model(name=name if ":" in name else f"google_genai:{name}", timeout=180, tries=1)
    model = model.bind_tools(list(TOOLS.values()))
    messages, used, extra_sql = list(messages), {"input": 0, "output": 0}, []
    for _ in range(MAX_EXTRA_ROUNDS + 1):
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


def ask_claude(name, messages):
    from anthropic import AnthropicVertex  # only for this test: uv run --with "anthropic[vertex]"
    from langsmith.wrappers import wrap_anthropic
    client = wrap_anthropic(AnthropicVertex(project_id=os.environ["GOOGLE_CLOUD_PROJECT"],
                                            region=os.environ["GOOGLE_CLOUD_LOCATION"]))
    system, chat = claude_messages(messages)
    used, extra_sql = {"input": 0, "output": 0}, []
    for _ in range(MAX_EXTRA_ROUNDS + 1):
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
    messages, run = what_flash_had()
    show(messages, run)
    if "--dry" in args:
        return
    scored = 16 in check_run.FACTS
    if not scored:
        print("No right answers for #16 yet (run evals/facts.py): answers are saved, not scored")
    results = []
    for name in models:
        ask = ask_claude if name.startswith("claude") else ask_gemini
        for i in range(1, times + 1):
            start, error = time.time(), None
            try:
                text, used, extra_sql = ask(name, messages)
            except Exception as e:  # one failed call shouldn't stop the others
                text, used, extra_sql, error = "", {}, [], str(e)[:300]
            seconds = round(time.time() - start, 1)
            status, missing = check_run.check(16, check_run.normalize(text)) if scored else ("not scored", [])
            results.append({"model": name, "try": i, "status": status, "missing": missing, "seconds": seconds,
                            "tokens": used, "extra_sql": extra_sql, "error": error, "answer": text})
            print(f"{name:26} #{i}  {status:10} {seconds:6.1f} s  {used.get('input', 0):>6} in "
                  f"{used.get('output', 0):>5} out  {len(extra_sql)} extra SQL  {'; '.join(missing)}{error or ''}")
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"replay_{datetime.now():%Y-%m-%d_%H%M}.json"
    path.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nAnswers saved to {path}")
    for name in models:
        mine = [r for r in results if r["model"] == name]
        ok = sum(r["status"] == "ok" for r in mine)
        print(f"{name:26} {ok}/{len(mine)} ok · avg {sum(r['seconds'] for r in mine) / len(mine):.1f} s")


if __name__ == "__main__":
    main()
