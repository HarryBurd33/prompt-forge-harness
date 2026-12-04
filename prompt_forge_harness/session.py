"""Keep human decisions, model replies, and pending turns in one local session."""
from __future__ import annotations

import json
import os
import re
import sqlite3
import uuid
from contextlib import closing, contextmanager
from pathlib import Path

from .protocol import make_request, parse_reply, render_reply


class SessionError(ValueError):
    """A user action cannot be applied to the current session."""


APPLICATION_ID = 0x50464831
MAX_INPUT = 100_000


def clean_text(value: str) -> str:
    value = value.strip()
    if not value:
        raise SessionError("Enter an idea, correction, or decision.")
    if len(value) > MAX_INPUT:
        raise SessionError(f"Use at most {MAX_INPUT:,} characters in one turn.")
    return value


def requested_mode(text: str, default: str) -> str:
    # Only a complete command in the last sentence changes mode. Quoted examples
    # or a sentence such as "We should not draft now" are ordinary feedback.
    tail = re.split(r"[.!?\n]+", text.strip().rstrip(".! "))[-1].strip().casefold()
    if tail in {"draft now", "please draft now"}:
        return "draft"
    if tail in {"finalize", "please finalize", "prompt only", "finalize, prompt only"}:
        return "finalize"
    return default


def _open(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise SessionError(f"No session at {path}. Use start to create one.")
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=rw", uri=True, isolation_level=None)
    db.row_factory = sqlite3.Row
    try:
        if db.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID:
            raise SessionError("This file is not a Prompt Forge Harness session.")
        if db.execute("PRAGMA user_version").fetchone()[0] != 1:
            raise SessionError("This session needs a compatible version of the harness.")
    except BaseException:
        db.close()
        raise
    return db


@contextmanager
def _transaction(path: Path, *, write: bool = False):
    with closing(_open(path)) as db:
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        with db:
            yield db


def _state(db):
    return dict(db.execute("SELECT phase, mode, request_id, last_prompt FROM session").fetchone())


def _history(db):
    return [dict(row) for row in db.execute("SELECT role, text FROM events ORDER BY number")]


def _append(db, role, text):
    db.execute("INSERT INTO events(role, text) VALUES (?, ?)", (role, text))


def _begin_turn(db, text, mode):
    request_id = uuid.uuid4().hex
    _append(db, "user", text)
    db.execute(
        "UPDATE session SET phase='awaiting_model', mode=?, request_id=?, last_prompt=NULL",
        (mode, request_id),
    )
    return make_request(request_id, mode, _history(db))


def start(path: Path, idea: str, *, draft: bool = False) -> str:
    idea = clean_text(idea)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise SessionError(f"{path} already exists. Use status or choose another session path.") from exc
    os.close(fd)
    try:
        with closing(sqlite3.connect(path, isolation_level=None)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN IMMEDIATE")
            with db:
                db.execute(f"PRAGMA application_id={APPLICATION_ID}")
                db.execute("PRAGMA user_version=1")
                db.execute("CREATE TABLE session (phase TEXT, mode TEXT, request_id TEXT, last_prompt TEXT)")
                db.execute("CREATE TABLE events (number INTEGER PRIMARY KEY, role TEXT NOT NULL, text TEXT NOT NULL)")
                db.execute("INSERT INTO session VALUES ('new', NULL, NULL, NULL)")
                mode = "draft" if draft else requested_mode(idea, "review")
                return _begin_turn(db, idea, mode)
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def advance(path: Path, text: str, mode: str | None = None) -> str:
    text = clean_text(text)
    with _transaction(path, write=True) as db:
        state = _state(db)
        if state["phase"] == "stopped":
            raise SessionError("This idea was stopped. Its brief is available. Use start in a new session for another idea.")
        # Feedback can replace an unanswered request. Keep its original purpose
        # unless the user specifically changes it with draft/finalize.
        default = state["mode"] if state["phase"] in {"awaiting_model", "sending"} else "refine"
        return _begin_turn(db, text, mode or requested_mode(text, default))


def stop(path: Path, reason: str) -> str:
    with _transaction(path, write=True) as db:
        if _state(db)["phase"] != "stopped":
            decision = "Decision: drop this idea."
            if reason.strip():
                decision += " " + clean_text(reason)
            _append(db, "user", decision)
            db.execute("UPDATE session SET phase='stopped', request_id=NULL, mode=NULL, last_prompt=NULL")
    return "Idea stopped. The transcript and decision are available with brief."


def snapshot(path: Path):
    with _transaction(path) as db:
        return _state(db), _history(db)


def pending(path: Path):
    state, history = snapshot(path)
    if state["phase"] not in {"awaiting_model", "sending"}:
        raise SessionError("There is no pending model turn. Use reply, draft, or finalize to create one.")
    return state["request_id"], make_request(state["request_id"], state["mode"], history)


def claim_run(path: Path):
    with _transaction(path, write=True) as db:
        state = _state(db)
        if state["phase"] == "sending":
            raise SessionError("A provider request is already in progress. If interrupted, use request to recover it or reply to start a new turn.")
        if state["phase"] != "awaiting_model":
            raise SessionError("There is no pending turn to send.")
        request = make_request(state["request_id"], state["mode"], _history(db))
        db.execute("UPDATE session SET phase='sending'")
        return state["request_id"], request


def release_run(path: Path, request_id: str):
    with _transaction(path, write=True) as db:
        db.execute("UPDATE session SET phase='awaiting_model' WHERE phase='sending' AND request_id=?", (request_id,))


def accept(path: Path, raw: str, *, expected_id: str | None = None) -> str:
    with _transaction(path, write=True) as db:
        state = _state(db)
        if state["phase"] not in {"awaiting_model", "sending"} or (expected_id is not None and expected_id != state["request_id"]):
            raise SessionError("That turn is no longer pending. Use status to see the current state.")
        reply = parse_reply(raw, state["request_id"], state["mode"])
        rendered = render_reply(reply)
        _append(db, "assistant", rendered)
        prompt = reply.get("prompt")
        phase = "awaiting_user"
        if reply["kind"] == "prompt":
            phase = "finalized" if state["mode"] == "finalize" else "drafted"
        db.execute("UPDATE session SET phase=?, request_id=NULL, last_prompt=?", (phase, prompt))
    return rendered


def export_prompt(path: Path) -> str:
    state, _ = snapshot(path)
    if not state["last_prompt"]:
        raise SessionError("There is no current standalone prompt to export. Complete a draft or finalization first.")
    return state["last_prompt"]


def brief(path: Path) -> str:
    state, history = snapshot(path)
    data = {"phase": state["phase"], "mode": state["mode"], "conversation": history}
    return ("Prompt Forge handoff. Apply the user's latest corrections and decisions. "
            "Assistant suggestions are proposals.\n" + json.dumps(data, ensure_ascii=False, indent=2))
