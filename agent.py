"""Shop Order Helper - a small AI agent using the think -> act -> observe loop.

Run:  python agent.py
"""
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Callable, Generator

from dotenv import load_dotenv
from openai import APITimeoutError, OpenAI

from inbox_store import list_pending_messages, mark_completed
from tools import TOOLS

load_dotenv()  # reads LLM_API_KEY etc. from .env (never hard-code keys)

MAX_STEPS = 10          # hard limit: the agent can never loop forever
STEP_LIMIT_REACHED = "step limit reached"
REQUEST_TIMED_OUT = "request timed out"
INCOMPLETE_RESULTS = {STEP_LIMIT_REACHED, REQUEST_TIMED_OUT}
LOG_FILE = Path(__file__).parent / "run_log.txt"

SYSTEM_PROMPT = """You are an order assistant for a small grocery shop in Pakistan.
Customers send WhatsApp messages (English, Urdu or Roman Urdu). For each message:
1. Work out what the customer wants. Use find_item to map words to catalogue items.
2. Use check_stock for every item and quantity.
3. If everything is available: save_order, then update_stock (negative change) for each item,
   then draft_reply confirming the items and the total in PKR.
4. If something is missing, out of stock, or the request is unclear: do NOT save an order for
   the missing part. Only order what is available if the customer clearly wants it, and use
   draft_reply to explain the problem and offer alternatives or ask a clarifying question.
5. Never invent prices or stock numbers; only use tool results.
6. Reply drafts should be short, polite and in the customer's language style.

Tools:
{tools}

Respond with ONLY one JSON object, nothing else. Either call a tool:
{{"thought": "why I do this", "tool": "tool_name", "args": {{...}}}}
or finish when the message is fully handled:
{{"thought": "why I'm done", "final": "one-line summary of what was done"}}
"""

LLM_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "find_item",
            "description": "Search the catalogue by item name or alias.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_stock",
            "description": "Check availability and price for an exact catalogue item.",
            "parameters": {
                "type": "object",
                "properties": {
                    "item": {"type": "string"},
                    "qty": {"type": "integer"},
                },
                "required": ["item"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_stock",
            "description": "Adjust stock quantity; use a negative change after a sale.",
            "parameters": {
                "type": "object",
                "properties": {
                    "item": {"type": "string"},
                    "change": {"type": "integer"},
                },
                "required": ["item", "change"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_order",
            "description": "Record a confirmed customer order.",
            "parameters": {
                "type": "object",
                "properties": {
                    "customer": {"type": "string"},
                    "items": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "item": {"type": "string"},
                                "qty": {"type": "integer"},
                            },
                            "required": ["item", "qty"],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["customer", "items"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "draft_reply",
            "description": "Save a reply draft for the shop owner to send manually.",
            "parameters": {
                "type": "object",
                "properties": {
                    "customer": {"type": "string"},
                    "message": {"type": "string"},
                },
                "required": ["customer", "message"],
                "additionalProperties": False,
            },
        },
    },
]


# ---------------------------------------------------------------- LLM
def api_key_configured() -> bool:
    return bool(os.getenv("LLM_API_KEY") or os.getenv("GROQ_API_KEY"))


def call_llm(messages: list) -> str:
    """The 'brain'. Any OpenAI-compatible API works (Groq, Gemini, OpenAI...)."""
    api_key = os.getenv("LLM_API_KEY") or os.getenv("GROQ_API_KEY")
    if not api_key:
        raise RuntimeError("Missing LLM_API_KEY (or GROQ_API_KEY) in the environment.")
    client = OpenAI(
        api_key=api_key,
        base_url=os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1"),
        timeout=float(os.getenv("LLM_TIMEOUT_SECONDS", "120")),
        max_retries=int(os.getenv("LLM_MAX_RETRIES", "3")),
    )
    resp = client.chat.completions.create(
        model=os.getenv("LLM_MODEL", "openai/gpt-oss-20b"),
        messages=messages,
        tools=LLM_TOOLS,
        tool_choice="auto",
        parallel_tool_calls=False,
        temperature=0,
    )
    message = resp.choices[0].message
    if message.tool_calls:
        tool_call = message.tool_calls[0]
        decision = {
            "thought": message.content or "Use the selected shop tool.",
            "tool": tool_call.function.name,
            "args": json.loads(tool_call.function.arguments),
        }
        return json.dumps(decision, ensure_ascii=False)
    return message.content or ""


def parse_json(text: str):
    """Pull the first {...} block out of the LLM reply. Returns dict or None."""
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


# ---------------------------------------------------------------- logging
def log(text: str = "", on_log: Callable[[str], None] | None = None):
    print(text)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(text + "\n")
    if on_log is not None:
        on_log(text)


# ---------------------------------------------------------------- human approval
def ask_human(tool: str, args: dict):
    """Returns (decision, args). decision is 'yes' or 'no'. Human may edit the args."""
    log(f"   >> APPROVAL NEEDED: {tool}({json.dumps(args, ensure_ascii=False)})")
    while True:
        ans = input("   >> Approve? [y]es / [n]o / [e]dit args: ").strip().lower()
        if ans in ("y", "yes"):
            return "yes", args
        if ans in ("n", "no"):
            return "no", args
        if ans in ("e", "edit"):
            raw = input("   >> New args as JSON: ")
            try:
                args = json.loads(raw)
                log(f"   >> Human edited args to: {json.dumps(args, ensure_ascii=False)}")
                return "yes", args
            except json.JSONDecodeError:
                print("   >> Invalid JSON, try again.")


# ---------------------------------------------------------------- the loop
def run_agent_session(
    task: str,
    max_steps: int = MAX_STEPS,
    on_log: Callable[[str], None] | None = None,
) -> Generator[dict, tuple[str, dict] | str, str]:
    """Run until a risky action needs approval, then pause for the owner's decision."""
    tool_text = "\n".join(f"- {d}" + ("  [needs human approval]" if risky else "")
                          for _, risky, d in TOOLS.values())
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT.format(tools=tool_text)},
        {"role": "user", "content": task},
    ]

    step = 1
    while step <= max_steps:
        # ---- THINK: ask the LLM what to do next
        try:
            raw = call_llm(messages)
        except APITimeoutError as error:
            log(f"[Step {step}] LLM request timed out: {error}", on_log)
            retry = yield {"type": "timeout", "error": str(error)}
            if retry == "retry":
                continue
            return REQUEST_TIMED_OUT

        decision = parse_json(raw)
        if decision is None:
            log(f"[Step {step}] LLM gave invalid JSON, asking it to retry.", on_log)
            messages += [{"role": "assistant", "content": raw},
                         {"role": "user", "content": "Invalid. Reply with ONE JSON object only."}]
            step += 1
            continue

        log(f"[Step {step}] THINK : {decision.get('thought', '')}", on_log)

        if "final" in decision:
            log(f"[Step {step}] DONE  : {decision['final']}", on_log)
            return decision["final"]

        # ---- ACT: run the tool the LLM picked
        name, args = decision.get("tool"), decision.get("args", {})
        log(f"[Step {step}] ACT   : {name}({json.dumps(args, ensure_ascii=False)})", on_log)

        if name not in TOOLS:
            result = {"error": f"Unknown tool '{name}'. Available: {list(TOOLS)}"}
        else:
            func, risky, _ = TOOLS[name]
            approved = True
            if risky:
                verdict, args = yield {"tool": name, "args": args}
                approved = verdict == "yes"
            if not approved:
                result = {"error": "The shop owner REJECTED this action. Do not retry it; "
                                   "finish or choose another approach."}
            else:
                try:
                    result = func(**args)
                except Exception as e:  # bad args etc. -> tell the LLM so it can fix them
                    result = {"error": f"{type(e).__name__}: {e}"}

        # ---- OBSERVE: feed the result back to the LLM
        log(f"[Step {step}] OBSERVE: {json.dumps(result, ensure_ascii=False)}", on_log)
        messages += [{"role": "assistant", "content": raw},
                     {"role": "user", "content": f"OBSERVATION: {json.dumps(result, ensure_ascii=False)}"}]
        step += 1

    log(f"[STOP] Step limit ({max_steps}) reached. Needs a human to finish this one.", on_log)
    return STEP_LIMIT_REACHED


def run_agent(task: str, max_steps: int = MAX_STEPS) -> str:
    """Run the agent in a terminal, pausing for typed approval when needed."""
    session = run_agent_session(task, max_steps)
    try:
        request = next(session)
        while True:
            if request.get("type") == "timeout":
                retry = input("   >> LLM timed out. Retry? [y]es / [n]o: ").strip().lower()
                request = session.send("retry" if retry in ("y", "yes") else "stop")
            else:
                verdict, args = ask_human(request["tool"], request["args"])
                request = session.send((verdict, args))
    except StopIteration as result:
        return result.value


# ---------------------------------------------------------------- main
def main():
    inbox = list_pending_messages()
    log(f"\n===== Run started {datetime.now():%Y-%m-%d %H:%M:%S} - {len(inbox)} messages =====")
    for message in inbox:
        log(f"\n######## New message from {message['customer']}: \"{message['message']}\"")
        result = run_agent(
            f"Customer: {message['customer']}\nMessage: {message['message']}"
        )
        if result in INCOMPLETE_RESULTS:
            log("[INFO] Message remains in the pending inbox.")
        elif not mark_completed(message["id"]):
            log("[WARN] Message was no longer pending and was not moved to history.")
    log("\nRun finished. Review pending messages and completed history in the dashboard.")


if __name__ == "__main__":
    if not api_key_configured():
        sys.exit("Missing LLM_API_KEY. Copy .env.example to .env and add your key.")
    main()
