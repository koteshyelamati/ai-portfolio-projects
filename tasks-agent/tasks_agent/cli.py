"""Command line: one request, or a prompt loop when no request is given.

    python -m tasks_agent --fake "close the login bug"
    python -m tasks_agent --api-url http://localhost:8080 --trace
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from typing import TextIO

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from .agent import AgentResult, TasksAgent
from .config import Settings, build_agent, build_client


def _print(result: AgentResult, trace: bool, out: TextIO) -> None:
    if trace:
        for call in result.tool_calls:
            print(f"  -> {call.name}({json.dumps(call.args)})", file=out)
            print(f"     {json.dumps(call.result)[:300]}", file=out)
    print(result.reply, file=out)


def _settle(agent: TasksAgent, result: AgentResult, trace: bool, stdin: TextIO, out: TextIO) -> AgentResult:
    """Print the result; if a call waits for confirmation, ask y/N on stdin and resume."""
    while result.awaiting_confirmation:
        _print(result, trace, out)
        print("[y/N] ", end="", file=out, flush=True)
        answer = stdin.readline().strip().lower()
        result = agent.resume(result.thread_id, approved=answer in {"y", "yes"})
    _print(result, trace, out)
    return result


def repl(agent: TasksAgent, trace: bool, stdin: TextIO, out: TextIO) -> None:
    history: list[BaseMessage] = []
    print("tasks-agent: ask about your board (empty line or Ctrl-D to quit)", file=out)
    for line in stdin:
        request = line.strip()
        if not request:
            break
        result = _settle(agent, agent.run(request, history), trace, stdin, out)
        history += [HumanMessage(request), AIMessage(result.reply)]
        history = history[-20:]


def main(argv: list[str] | None = None, stdin: TextIO = sys.stdin, out: TextIO = sys.stdout) -> int:
    parser = argparse.ArgumentParser(prog="tasks_agent", description="Talk to the task board.")
    parser.add_argument("request", nargs="*", help="what to do; omit for a prompt loop")
    parser.add_argument("--fake", action="store_true", help="use an in-memory demo board")
    parser.add_argument("--api-url", help="tasks API base URL (default TASKS_API_URL or localhost:8080)")
    parser.add_argument("--llm", choices=["offline", "openai"], help="model (default TASKS_AGENT_LLM or offline)")
    parser.add_argument("--trace", action="store_true", help="print each tool call and its result")
    args = parser.parse_args(argv)

    settings = Settings.from_env()
    settings = replace(
        settings,
        fake=args.fake or settings.fake,
        api_url=args.api_url or settings.api_url,
        llm=args.llm or settings.llm,
    )
    with build_client(settings) as client:
        agent = build_agent(settings, client)
        if args.request:
            _settle(agent, agent.run(" ".join(args.request)), args.trace, stdin, out)
        else:
            repl(agent, args.trace, stdin, out)
    return 0
