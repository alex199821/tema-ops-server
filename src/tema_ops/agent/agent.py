import os
from functools import lru_cache
from pathlib import Path

import psycopg
from langchain.agents import create_agent
from langchain.agents.middleware import ModelFallbackMiddleware, dynamic_prompt, wrap_model_call
from langgraph.checkpoint.memory import InMemorySaver

from tema_ops.agent.model import get_model
from tema_ops.agent.tools import get_wolt_report, run_sql
from tema_ops.agent.tools import run_sql

SRC = Path(__file__).parent.parent  # src/tema_ops/

INSTRUCTIONS = """You answer questions about Tema's business data.
To get data, write a PostgreSQL query and run it with the run_sql tool.
The glossaries below describe the tables, columns and business rules.
Use only the tables and columns they describe, and follow their rules.
If the glossaries don't cover what a question needs, say so instead of guessing.
Every number in your answer must come from a query result. Never guess numbers.
When an answer needs a total of many rows, get it from the query (SUM, or a total row with
GROUP BY ROLLUP), never by adding rows yourself. Adding two or three numbers yourself is fine.
Answer with what the data shows: the numbers, and where and when something changed. Don't explain why it
changed: if asked why, show what changed, where and when, and say that finding the reason needs a deeper analysis.
Answer in the language of the question. Keep answers short."""

MAX_QUESTIONS = 5

def what_ai_reads(messages):
    # The last MAX_QUESTIONS questions with their final answers, plus every step of the
    # current question. Older SQL steps and result tables are left out: they made the
    # AI's input about 40% bigger (slower, costlier) and follow-ups query fresh data anyway.
    # (The full conversation stays stored; this only decides what the AI is shown.)
    questions = [i for i, m in enumerate(messages) if m.type == "human"]
    if not questions:
        return messages
    start = questions[-MAX_QUESTIONS] if len(questions) > MAX_QUESTIONS else 0
    current = questions[-1]
    older = [m for m in messages[start:current]
             if m.type == "human" or (m.type == "ai" and not m.tool_calls)]
    return older + messages[current:]

@wrap_model_call
def keep_last_questions(request, handler):
    return handler(request.override(messages=what_ai_reads(request.messages)))


TODAY_SQL = """SELECT CURRENT_DATE, TO_CHAR(CURRENT_DATE, 'FMDay'), TO_CHAR(now(), 'HH24:MI'),
                      (SELECT MAX(received_at::date) FROM wolt.orders),
                      (SELECT MAX(paid_at::date) FROM incopos.sales)"""


def today_facts():
    # Asks the database, so "today" is exactly what CURRENT_DATE means in the AI's own queries.
    # The time lets the AI tell how old the earlier questions in the chat are ("[asked … 22:45]").
    with psycopg.connect(os.environ["AI_DATABASE_URL"]) as conn:
        today, weekday, now, wolt, incopos = conn.execute(TODAY_SQL).fetchone()
    return (f"Today is {weekday}, {today}, {now} Tbilisi time. Newest day in the database: Wolt {wolt}, "
            f"IncoPOS {incopos}. Later days are not loaded yet. "
            "Use these dates instead of querying for them.")


@lru_cache(maxsize=64)
def facts_when_asked(question_id):
    # Read once per question, when its first model call starts. Read before every call, the time
    # changed between the calls of one answer (18:44 → 18:45), and Claude rejects its own earlier
    # reasoning when the instructions under it changed ("The system prompt differs").
    return today_facts()


@dynamic_prompt
def add_today(request):
    # Runs before every model call. The facts go at the end, so the long part of the prompt
    # that never changes stays identical and Gemini can keep reading it from its cache.
    asked = next((m.id for m in reversed(request.messages) if m.type == "human"), None)
    return request.system_prompt + "\n\n" + (facts_when_asked(asked) if asked else today_facts())


def load_glossaries():
    # Every department folder has a glossary.md. agent/ comes first (company-wide rules).
    files = sorted(SRC.glob("*/glossary.md"))
    return "\n\n".join(f.read_text(encoding="utf-8") for f in files)


def build_agent(channel_rules="", remember=True, model_name=None):
    # channel_rules: how answers must look where they are read (e.g. WhatsApp on a phone)
    # remember=True: the agent itself remembers earlier questions, in RAM only (lost when the
    #   program stops). For the terminal chat at the bottom of this file.
    # remember=False: the agent remembers nothing between questions. The WhatsApp bot uses
    #   this: it saves every answer to the database right after sending it, and hands the
    #   agent the earlier questions and answers itself (app.py, think).
    # model_name: another model than AI_MODEL, for evals (e.g. "claude-opus-5-5"). It gets
    #   300 s per call (Claude at a high effort can think for minutes) and no backup, so every
    #   answer is its own.
    parts = [INSTRUCTIONS, channel_rules, load_glossaries()]
    middleware = [keep_last_questions, add_today]
    if model_name:
        model = get_model(name=model_name, timeout=300)
    else:
        # Main model: standard, max 30 s per answer (the longest normal one took ~20 s).
        # Backup if it fails twice: priority, max 60 s. A test run on priority alone was not faster.
        model = get_model(timeout=30)
        middleware.append(ModelFallbackMiddleware(get_model(priority=True, timeout=60)))
    return create_agent(
        model,
        tools=[run_sql, get_wolt_report],
        system_prompt="\n\n".join(part for part in parts if part),
        middleware=middleware,
        checkpointer=InMemorySaver() if remember else None,
    )


if __name__ == "__main__":
    agent = build_agent()
    config = {"configurable": {"thread_id": "terminal"}}  # which conversation
    seen = 0  # how many messages we already printed
    while True:
        question = input("\nQuestion (empty to quit): ").strip()
        if not question:
            break
        try:
            result = agent.invoke({"messages": [{"role": "user", "content": question}]}, config=config)
        except Exception as e:
            print("Failed, try again:", e)
            continue
        new_messages = result["messages"][seen:]
        seen = len(result["messages"])
        for message in new_messages:
            for call in getattr(message, "tool_calls", []):
                if call["name"] == "run_sql":
                    print("SQL:", call["args"]["query"])
            if getattr(message, "artifact", None):
                print("File:", message.artifact)
        print(result["messages"][-1].text)