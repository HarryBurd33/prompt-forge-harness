"""Command-line entry point for the Prompt Forge Harness."""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path
from unicodedata import normalize

from . import __version__, session
from .providers import generate


def provider_options(command):
    command.add_argument("--provider", required=True, choices=["ollama", "openai-compatible", "anthropic"])
    command.add_argument("--model", required=True)
    command.add_argument("--base-url")
    command.add_argument("--api-key-env", help="name of the environment variable containing this provider's key")
    command.add_argument("--allow-remote", action="store_true", help="allow this request to go to a remote HTTPS service")
    command.add_argument("--timeout", type=float, default=90)


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(prog="prompt-forge", description="Refine and challenge an idea, then export one prompt.")
    cli.add_argument("--version", action="version", version=__version__)
    cli.add_argument("--session", type=Path, default=Path(".prompt-forge/session.sqlite3"),
                     help="local session file (default: .prompt-forge/session.sqlite3)")
    sub = cli.add_subparsers(dest="action", required=True)
    start = sub.add_parser("start", help="start an idea and print the first message to give a model")
    start.add_argument("idea")
    start.add_argument("--draft", action="store_true", help="request the standalone prompt on the first turn")
    reply = sub.add_parser("reply", help="record a correction, answer, or other feedback")
    reply.add_argument("text")
    decision = sub.add_parser("decide", help="record your choice after considering an objection")
    decision.add_argument("choice", choices=["keep", "revise", "test", "drop"])
    decision.add_argument("reason", nargs="?", default="")
    for cmd in ("draft", "finalize"):
        p = sub.add_parser(cmd, help="request one standalone prompt immediately")
        p.add_argument("correction", nargs="?", default="", help="latest correction to apply before drafting")
    stop = sub.add_parser("stop", help="drop this idea immediately and keep its history")
    stop.add_argument("reason", nargs="?", default="")
    sub.add_parser("request", help="reprint the pending message for any model").add_argument("--out", type=Path, help="create a new UTF-8 text file")
    imp = sub.add_parser("import", help="validate a model reply from a UTF-8 file or stdin")
    imp.add_argument("file", nargs="?", default="-", help="JSON reply filename, or - for stdin")
    run = sub.add_parser("run", help="send the pending message to a named API and import its reply")
    provider_options(run)
    chat = sub.add_parser("chat", help="interview interactively with a local or explicitly selected remote model")
    provider_options(chat)
    sub.add_parser("status", help="show the phase and pending turn")
    sub.add_parser("show", help="show the latest accepted model reply")
    sub.add_parser("brief", help="print a copyable handoff with the decisions and conversation").add_argument("--out", type=Path, help="create a new UTF-8 text file")
    sub.add_parser("export", help="print only the current standalone prompt").add_argument("--out", type=Path, help="create a new UTF-8 text file")
    return cli


def call_provider(path, args):
    request_id, request = session.claim_run(path)
    try:
        reply = generate(args.provider, args.model, request, base_url=args.base_url,
                         api_key_env=args.api_key_env, allow_remote=args.allow_remote, timeout=args.timeout)
        return session.accept(path, reply, expected_id=request_id)
    finally:
        session.release_run(path, request_id)


def interactive(path, args):
    print("Type /draft, /finalize, /drop, or /quit at any turn.")
    try:
        if not path.exists():
            idea = input("What idea would you like to refine? ").strip()
            if idea in {"/quit", "/drop"}:
                return "No session started."
            session.start(path, idea)
        state, history = session.snapshot(path)
        if state["phase"] == "stopped":
            return "This idea is stopped. Read the saved conversation with brief."
        if state["phase"] == "sending":
            raise session.SessionError("A provider call was already started. Use status and request to recover the pending turn.")
        if state["phase"] == "awaiting_model":
            print(call_provider(path, args))
        elif history:
            print(history[-1]["text"])
        while True:
            text = input("\nYou> ").strip()
            if not text:
                continue
            action = text.casefold()
            if action == "/quit":
                return "Session saved."
            if action in {"/drop", "drop it", "drop this idea", "stop"}:
                return session.stop(path, text)
            if action in {"/draft", "/finalize"}:
                mode = action[1:]
                session.advance(path, "Draft now." if mode == "draft" else "Finalize. Prompt only.", mode)
            else:
                session.advance(path, text)
            print(call_provider(path, args))
            if session.snapshot(path)[0]["phase"] == "finalized":
                return "Final prompt saved. Use export to copy it."
    except (KeyboardInterrupt, EOFError):
        return "Chat closed. Use status to see the saved state."


def run_command(args):
    path = args.session
    action = args.action
    if action == "start":
        return session.start(path, args.idea, draft=args.draft)
    if action == "reply":
        if args.text.strip().rstrip(".!").casefold() in {"stop", "drop it", "drop the idea", "drop this idea"}:
            return session.stop(path, args.text)
        return session.advance(path, args.text)
    if action == "decide":
        if args.choice == "drop":
            return session.stop(path, args.reason)
        if args.choice == "revise" and not args.reason.strip():
            raise session.SessionError("Describe what you want to revise.")
        text = "My decision is to " + args.choice + " the approach."
        return session.advance(path, (text + " " + args.reason).strip(), "refine")
    if action in {"draft", "finalize"}:
        instruction = "Draft now." if action == "draft" else "Finalize. Prompt only."
        return session.advance(path, (args.correction + "\n" + instruction).strip(), action)
    if action == "stop":
        return session.stop(path, args.reason)
    if action == "request":
        return session.pending(path)[1]
    if action == "import":
        if args.file == "-":
            raw = sys.stdin.read(1_000_001)
        else:
            with Path(args.file).open(encoding="utf-8-sig") as supplied:
                raw = supplied.read(1_000_001)
        if len(raw) > 1_000_000:
            raise session.SessionError("Reply exceeds one million characters. Export a shorter model reply.")
        return session.accept(path, raw)
    if action == "run":
        return call_provider(path, args)
    if action == "chat":
        return interactive(path, args)
    if action == "brief":
        return session.brief(path)
    if action == "export":
        return session.export_prompt(path)
    state, history = session.snapshot(path)
    if action == "show":
        for event in reversed(history):
            if event["role"] == "assistant":
                return event["text"]
        raise session.SessionError("This session has no accepted model reply yet.")
    return json.dumps({"phase": state["phase"], "mode": state["mode"], "request_id": state["request_id"],
                       "messages": len(history)}, indent=2)


def write_output(session_path: Path, output: Path, text: str) -> None:
    database = session_path.resolve()
    database_name = normalize("NFC", database.name).casefold()
    filename = output.name.rstrip(" .") if sys.platform == "win32" else output.name
    if (normalize("NFC", filename).casefold() in
            {database_name + suffix for suffix in ("-journal", "-wal", "-shm")}
            and output.parent.samefile(database.parent)):
        raise session.SessionError(f"{output} is reserved for SQLite session files. Choose a new output path.")
    try:
        if sys.platform == "win32":
            # Windows exclusive opens can follow a dangling final link. A
            # same-directory rename refuses to replace any directory entry.
            if os.path.lexists(output):
                raise FileExistsError(output)
            stream = tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=output.parent, delete=False
            )
            pending = Path(stream.name)
            try:
                with stream:
                    stream.write(text + "\n")
                pending.rename(output)
            except BaseException:
                pending.unlink(missing_ok=True)
                raise
        else:
            with output.open("x", encoding="utf-8") as stream:
                stream.write(text + "\n")
    except FileExistsError as exc:
        raise session.SessionError(f"{output} already exists. Choose a new output path.") from exc


def main(argv=None) -> int:
    args = parser().parse_args(argv)
    try:
        result = run_command(args)
        output = getattr(args, "out", None)
        if output is None:
            print(result)
        else:
            write_output(args.session, output, result)
    except (ValueError, OSError, sqlite3.Error, RuntimeError) as exc:
        print(f"prompt-forge: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
