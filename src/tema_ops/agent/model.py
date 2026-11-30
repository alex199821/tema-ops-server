import os
import sqlite3
import subprocess
from contextlib import closing
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from google.oauth2.credentials import Credentials
from langchain.chat_models import init_chat_model

load_dotenv()

PRIORITY_HEADERS = {
    "X-Vertex-AI-LLM-Request-Type": "shared",
    "X-Vertex-AI-LLM-Shared-Request-Type": "priority",
}

GCLOUD_TOKENS = Path.home() / ".config" / "gcloud" / "access_tokens.db"


def gcloud_expiry(account):
    # When gcloud's token for this account runs out (UTC), minus a minute. gcloud hands out the
    # token it got earlier, up to 1 hour before, so "valid for 1 hour from now" was wrong: on
    # 30 Nov a run assumed 45 minutes, the token ran out after 16, and every call got 401.
    try:
        with closing(sqlite3.connect(GCLOUD_TOKENS)) as db:
            (expiry,) = db.execute("SELECT token_expiry FROM access_tokens WHERE account_id = ?",
                                   (account,)).fetchone()
        return datetime.fromisoformat(expiry) - timedelta(minutes=1)
    except Exception:  # gcloud keeps its tokens elsewhere: ask it again in 5 minutes
        return datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(minutes=5)


@lru_cache  # one login per account, shared by every model that uses it
def gcloud_credentials(account):
    # A model can run in another Google Cloud project under another login than the usual one
    # (CLAUDE_ACCOUNT, GEMINI_ACCOUNT: one of `gcloud auth list`). Its token comes from gcloud and
    # is renewed a minute before it runs out.
    def renew(request, scopes):
        got = subprocess.run(["gcloud", "auth", "print-access-token", f"--account={account}"],
                             capture_output=True, text=True)
        if got.returncode:
            raise RuntimeError(f"gcloud gave no token for {account}: {got.stderr.strip()}")
        return got.stdout.strip(), gcloud_expiry(account)

    token, expiry = renew(None, None)  # a login problem shows up now, before any question is asked
    return Credentials(token=token, expiry=expiry, refresh_handler=renew)


def get_claude(name, timeout=None, tries=2, effort=None):
    # Claude on Vertex AI (Model Garden), for evals only; the bot runs on Gemini.
    # Needs: uv run --with langchain-google-vertexai. CLAUDE_PROJECT: the project where Claude is
    # enabled (default GOOGLE_CLOUD_PROJECT); CLAUDE_LOCATION: default global.
    # effort (or CLAUDE_EFFORT): how much it may think: low, medium (Opus 5.5's default), high, xhigh, max.
    from langchain_google_vertexai.model_garden import ChatAnthropicVertex
    account, effort = os.environ.get("CLAUDE_ACCOUNT"), effort or os.environ.get("CLAUDE_EFFORT")
    return ChatAnthropicVertex(
        model=name,
        project=os.environ.get("CLAUDE_PROJECT") or os.environ["GOOGLE_CLOUD_PROJECT"],
        location=os.environ.get("CLAUDE_LOCATION") or "global",
        credentials=gcloud_credentials(account) if account else None,  # None: the usual login
        max_tokens=16000,
        max_retries=tries,
        timeout=timeout,
        model_kwargs={
            # Summaries of its thinking come back readable (in LangSmith); by default they're hidden
            "thinking": {"type": "adaptive", "display": "summarized"},
            **({"output_config": {"effort": effort}} if effort else {}),
        },
    )


def get_model(priority=False, timeout=None, name=None, tries=2):
    # name: which model, e.g. "google_genai:gemini-3.5-flash-lite" (default: AI_MODEL from .env);
    #   a Claude id (e.g. "claude-opus-5-5") goes to get_claude
    # tries: how many times one call is sent before it counts as failed
    # timeout: seconds to wait for one answer (None = wait forever). Some Gemini calls hang
    # for 2-3 minutes; after the timeout the call counts as failed and is sent again.
    # max_retries=2 means 2 tries in total (the first one + 1 re-send). If both fail, the
    # agent's backup model takes over (agent.py, ModelFallbackMiddleware).
    # GEMINI_ACCOUNT (not set on the server): Gemini under another login, e.g. to test it in another
    #   project: GOOGLE_CLOUD_PROJECT=sasha-ops GEMINI_ACCOUNT=… uv run python evals/run_evals.py …
    if (name or "").startswith("claude"):
        return get_claude(name, timeout=timeout, tries=tries)
    account = os.environ.get("GEMINI_ACCOUNT")
    return init_chat_model(
        name or os.environ["AI_MODEL"],
        vertexai=True,                                  # go through Vertex AI, not an API key
        project=os.environ["GOOGLE_CLOUD_PROJECT"],
        location=os.environ["GOOGLE_CLOUD_LOCATION"],
        credentials=gcloud_credentials(account) if account else None,  # None: the usual login
        additional_headers=PRIORITY_HEADERS if priority else None,
        max_retries=tries,
        timeout=timeout,
    )

if __name__ == "__main__":
    reply = get_model().invoke("How do you say 'good morning' in Georgian?")
    print(reply.text)
    print(reply.usage_metadata)