"""Provider HTTP contract tests use only an ephemeral loopback server."""

from __future__ import annotations

import json
import os
import socketserver
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from urllib.request import ProxyHandler

from prompt_forge_harness import providers


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.state = {"path": None, "headers": None, "body": None, "status": 200,
                      "response": b"{}", "content_type": "application/json"}
        state = self.state

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                state["path"] = self.path
                state["headers"] = self.headers
                state["body"] = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                self.send_response(state["status"])
                self.send_header("Content-Type", state["content_type"])
                self.send_header("Content-Length", str(len(state["response"])))
                self.end_headers()
                self.wfile.write(state["response"])

            def log_message(self, *_args):
                pass

        class LocalServer(ThreadingHTTPServer):
            def server_bind(self):
                socketserver.TCPServer.server_bind(self)
                self.server_name = "localhost"
                self.server_port = self.server_address[1]

        self.server = LocalServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = "http://127.0.0.1:" + str(self.server.server_port)
        self.addCleanup(self.close_server)

    def close_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def respond(self, data, *, status=200, content_type="application/json"):
        self.state["response"] = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.state["status"] = status
        self.state["content_type"] = content_type

    def sent_json(self):
        return json.loads(self.state["body"])

    def test_ollama_chat_contract(self):
        self.respond({"message": {"role": "assistant", "content": "Draft prompt"}, "done": True},
                     content_type="application/vnd.ollama+json; charset=utf-8")
        result = providers.generate("ollama", "qwen3:8b", "A rough idea", base_url=self.base)
        self.assertEqual(result, "Draft prompt")
        self.assertEqual(self.state["path"], "/api/chat")
        self.assertEqual(self.sent_json(), {
            "model": "qwen3:8b", "messages": [{"role": "user", "content": "A rough idea"}],
            "stream": False,
        })

    def test_openai_compatible_contract_and_explicit_key_only(self):
        self.respond({"choices": [{"message": {"role": "assistant", "content": "A standalone prompt"}}]})
        with patch.dict(os.environ, {"HARNESS_TEST_KEY": "test-secret"}):
            result = providers.generate("openai-compatible", "local-model", "Make a plan",
                                        base_url=self.base + "/v1", api_key_env="HARNESS_TEST_KEY")
        self.assertEqual(result, "A standalone prompt")
        self.assertEqual(self.state["path"], "/v1/chat/completions")
        self.assertEqual(self.state["headers"].get("Authorization"), "Bearer test-secret")
        self.assertEqual(self.sent_json()["max_tokens"], 4096)

        self.state["headers"] = None
        providers.generate("openai-compatible", "local-model", "Make a plan", base_url=self.base + "/v1")
        self.assertIsNone(self.state["headers"].get("Authorization"))

    def test_openai_token_limit_field_matches_official_and_compatible_hosts(self):
        first_party = providers._openai_payload("https://api.openai.com/v1", "reasoning-model", "hello")
        self.assertEqual(first_party["max_completion_tokens"], 4096)
        self.assertNotIn("max_tokens", first_party)
        gemini = providers._openai_payload(
            "https://generativelanguage.googleapis.com/v1beta/openai", "gemini-model", "hello")
        self.assertEqual(gemini["max_tokens"], 4096)
        self.assertNotIn("max_completion_tokens", gemini)

    def test_loopback_ignores_ambient_proxy_environment(self):
        self.respond({"message": {"content": "local response"}})
        proxy = "http://127.0.0.1:9"
        with patch.dict(os.environ, {"http_proxy": proxy, "HTTP_PROXY": proxy,
                                     "all_proxy": proxy, "ALL_PROXY": proxy,
                                     "no_proxy": "", "NO_PROXY": ""}):
            result = providers.generate("ollama", "local", "hello", base_url=self.base)
        self.assertEqual(result, "local response")
        ipv6_opener = providers._opener_for("http://[::1]:11434/api/chat")
        self.assertFalse(any(isinstance(h, ProxyHandler) for h in ipv6_opener.handlers))
        self.assertTrue(providers._is_loopback("::1"))

    def test_anthropic_messages_contract_and_key_header(self):
        self.respond({"content": [{"type": "text", "text": "First part"},
                                   {"type": "tool_use", "id": "ignored"},
                                   {"type": "text", "text": " second part"}]})
        with patch.dict(os.environ, {"HARNESS_TEST_KEY": "anthropic-test-secret"}):
            result = providers.generate("anthropic", "claude-test-model", "Refine this",
                                        base_url=self.base, api_key_env="HARNESS_TEST_KEY")
        self.assertEqual(result, "First part second part")
        self.assertEqual(self.state["path"], "/v1/messages")
        self.assertEqual(self.state["headers"].get("x-api-key"), "anthropic-test-secret")
        self.assertEqual(self.state["headers"].get("anthropic-version"), "2023-06-01")
        self.assertEqual(self.sent_json()["max_tokens"], 4096)

    def test_key_is_not_read_or_sent_without_explicit_environment_name(self):
        self.respond({"message": {"content": "ok"}})
        with patch.dict(os.environ, {"OPENAI_API_KEY": "must-not-be-read"}):
            providers.generate("ollama", "local", "hello", base_url=self.base)
        self.assertIsNone(self.state["headers"].get("Authorization"))

    def test_remote_requires_opt_in_and_https(self):
        with self.assertRaisesRegex(ValueError, "allow_remote"):
            providers.generate("openai-compatible", "model", "hello", base_url="https://api.example/v1")
        with self.assertRaisesRegex(ValueError, "HTTPS"):
            providers.generate("openai-compatible", "model", "hello", base_url="http://api.example/v1",
                              allow_remote=True)
        self.assertEqual(providers._validate_url("https://api.example/v1", allow_remote=True),
                         "https://api.example/v1")

    def test_rejects_redirects_and_does_not_follow_them(self):
        self.respond({"message": {"content": "unused"}}, status=302)
        with self.assertRaisesRegex(RuntimeError, "redirects are not followed"):
            providers.generate("ollama", "local", "hello", base_url=self.base)
        self.assertEqual(self.state["path"], "/api/chat")

    def test_provider_error_does_not_expose_body_or_credentials(self):
        self.respond(b'{"error":"test-secret private diagnostics"}', status=401)
        with patch.dict(os.environ, {"HARNESS_TEST_KEY": "test-secret"}):
            with self.assertRaises(RuntimeError) as caught:
                providers.generate("openai", "model", "hello", base_url=self.base + "/v1",
                                   api_key_env="HARNESS_TEST_KEY")
        message = str(caught.exception)
        self.assertIn("401", message)
        self.assertNotIn("test-secret", message)
        self.assertNotIn("private diagnostics", message)

    def test_rejects_invalid_response_and_oversize_response(self):
        self.respond({"choices": []})
        with self.assertRaisesRegex(RuntimeError, "unexpected response shape"):
            providers.generate("openai-compatible", "model", "hello", base_url=self.base + "/v1")
        self.respond(b"x" * (providers._MAX_RESPONSE_BYTES + 1))
        with self.assertRaisesRegex(RuntimeError, "size limit"):
            providers.generate("ollama", "model", "hello", base_url=self.base)

    def test_missing_or_empty_text_is_actionable(self):
        for content in (None, "", "   "):
            with self.subTest(content=content):
                self.respond({"choices": [{"message": {"content": content}}]})
                with self.assertRaisesRegex(RuntimeError, "text; verify the selected model"):
                    providers.generate("openai-compatible", "model", "hello", base_url=self.base + "/v1")

    def test_validates_provider_input_timeout_and_url_credentials(self):
        with self.assertRaisesRegex(ValueError, "Unsupported provider"):
            providers.generate("unknown", "model", "hello")
        with self.assertRaisesRegex(ValueError, "timeout"):
            providers.generate("ollama", "model", "hello", timeout=0)
        with self.assertRaisesRegex(ValueError, "credentials"):
            providers.generate("ollama", "model", "hello", base_url="http://user:pass@127.0.0.1")
        with self.assertRaisesRegex(ValueError, "base_url"):
            providers.generate("openai-compatible", "model", "hello")


if __name__ == "__main__":
    unittest.main()
