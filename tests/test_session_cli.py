"""Exercise the CLI and reopen its state across operations."""
import contextlib
import io
import json
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from prompt_forge_harness import session
from prompt_forge_harness.__main__ import main


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "plan.sqlite3"

    def cli(self, *args, ok=True):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = main(["--session", str(self.path), *args])
        self.assertEqual(status, 0 if ok else 1, err.getvalue() + out.getvalue())
        return out.getvalue() if ok else err.getvalue()

    def response(self, kind, **fields):
        ident, _ = session.pending(self.path)
        return json.dumps({"request_id": ident, "kind": kind, **fields})

    def accept(self, message, ok=True):
        with patch("sys.stdin", io.StringIO(message)):
            return self.cli("import", "-", ok=ok)

    def test_new_session_and_clarification(self):
        msg = self.cli("start", "Improve handovers.")
        self.assertEqual(msg, self.cli("request"))
        self.cli("start", "Another idea", ok=False)
        self.accept(self.response("clarify", missing="The handover problem is unspecified.", question="What goes wrong?"))
        self.assertIn("What goes wrong?", self.cli("show"))
        self.assertIn("awaiting_user", self.cli("status"))

    def test_correction_supersedes_pending_reply_and_export(self):
        self.cli("start", "--draft", "Make a PDF for the manager.")
        old = self.response("prompt", prompt="Create a PDF for the manager.")
        self.assertIn("PDF", self.accept(old))
        self.assertIn("PDF", self.cli("export"))
        self.cli("reply", "Actually create Shift.xlsx for the shift lead. Draft now.")
        self.assertEqual(session.snapshot(self.path)[0]["mode"], "draft")
        self.cli("export", ok=False)
        self.accept(old, ok=False)
        self.accept(self.response("clarify", missing="Details", question="Which font?"), ok=False)
        final = self.response("prompt", prompt="Create Shift.xlsx for the incoming shift lead.")
        self.accept(final)
        self.assertEqual(self.cli("export").strip(), "Create Shift.xlsx for the incoming shift lead.")
        self.accept(final, ok=False)
        self.assertIn("manager", self.cli("brief"))  # Historical user input remains attributable.

    def test_copy_pending_turn_and_export_utf8(self):
        self.cli("start", "Revise le café.")
        self.cli("finalize", "Save as café.txt.")
        message = self.response("prompt", prompt="Save the memo as café.txt.")
        copy = self.path.with_name("copy.sqlite3")
        shutil.copyfile(self.path, copy)
        self.assertEqual(session.pending(self.path), session.pending(copy))
        session.accept(copy, message)
        self.assertEqual(session.export_prompt(copy), "Save the memo as café.txt.")
        self.assertEqual(session.snapshot(self.path)[0]["phase"], "awaiting_model")
        self.accept(message)
        target = self.path.with_name("export.txt")
        self.cli("export", "--out", str(target))
        self.assertEqual(target.read_text(encoding="utf-8"), "Save the memo as café.txt.\n")
        self.cli("export", "--out", str(self.path), ok=False)
        self.assertIn("café.txt", self.cli("export"))

    def test_dropped_idea_cannot_be_built_by_delayed_response(self):
        self.cli("start", "--draft", "Create a tool catalog.")
        old = self.response("prompt", prompt="Build a catalog.")
        self.cli("decide", "drop", "The handoff trial solved it.")
        self.accept(old, ok=False)
        self.cli("draft", ok=False)
        self.cli("run", "--provider", "ollama", "--model", "unused", ok=False)
        self.assertIn("The handoff trial solved it.", self.cli("brief"))
        self.cli("export", ok=False)

    def test_concurrent_call_cannot_overwrite_correction(self):
        self.cli("start", "A catalog app")
        old, _ = session.claim_run(self.path)
        with self.assertRaises(session.SessionError):
            session.claim_run(self.path)
        self.cli("finalize", "Use a shared shelf.")
        new, _ = session.claim_run(self.path)
        self.assertNotEqual(old, new)
        session.release_run(self.path, old)
        self.assertEqual(session.snapshot(self.path)[0]["phase"], "sending")
        with self.assertRaises(session.SessionError):
            session.accept(self.path, "invalid", expected_id=old)
        session.release_run(self.path, new)
        self.assertEqual(session.snapshot(self.path)[0]["phase"], "awaiting_model")

    def test_provider_failure_preserves_exact_request(self):
        before = self.cli("start", "Improve handovers.")
        with patch("prompt_forge_harness.__main__.generate", side_effect=RuntimeError("offline")) as call:
            self.cli("run", "--provider", "ollama", "--model", "example", ok=False)
        self.assertEqual(call.call_count, 1)
        self.assertEqual(before, self.cli("request"))

    def test_unrelated_database_and_missing_session(self):
        self.cli("status", ok=False)
        self.assertFalse(self.path.exists())
        with contextlib.closing(sqlite3.connect(self.path)) as db:
            db.execute("CREATE TABLE other_project (x)")
        before = self.path.read_bytes()
        self.cli("status", ok=False)
        self.cli("start", "Test", ok=False)
        self.assertEqual(before, self.path.read_bytes())

    def test_interactive_to_finalized(self):
        def respond(provider, model, message, **kwargs):
            state, _ = session.snapshot(self.path)
            if state["mode"] == "finalize":
                return self.response("prompt", prompt="Prepare one test plan.")
            return self.response("clarify", missing="Need the outcome.", question="What is the problem?")
        with patch("builtins.input", side_effect=["Improve shifts.", "/finalize"]), patch(
            "prompt_forge_harness.__main__.generate", side_effect=respond
        ):
            self.assertIn("Final prompt saved.", self.cli("chat", "--provider", "ollama", "--model", "fixture"))
        self.assertEqual(self.cli("export").strip(), "Prepare one test plan.")
