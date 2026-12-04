"""Small, dependency-free text-generation adapters for Prompt Forge's harness.

The ``base_url`` argument is an API prefix: OpenAI-compatible providers append
``/chat/completions`` (so include ``/v1`` or a provider-specific prefix), while
Anthropic appends ``/v1/messages``. Ollama defaults to its local ``/api/chat``.
"""

from __future__ import annotations

import ipaddress
import http.client
import json
import math
import os
import socket
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

_MAX_REQUEST_BYTES = 1_000_000
_MAX_RESPONSE_BYTES = 2_000_000
_MAX_TEXT_CHARS = 1_000_000
_MAX_TIMEOUT = 600.0
_ANTHROPIC_VERSION = "2023-06-01"


class _NoRedirect(HTTPRedirectHandler):
    """Refuse redirects so credentials and prompts cannot move to another host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


def _is_loopback(host: str) -> bool:
    normalized = host.rstrip(".").lower()
    if normalized == "localhost":
        return True
    try:
        return ipaddress.ip_address(normalized.split("%", 1)[0]).is_loopback
    except ValueError:
        return False


def _validate_url(url: str, *, allow_remote: bool) -> str:
    if not isinstance(url, str) or not url or len(url) > 4096:
        raise ValueError("Invalid provider URL")
    try:
        parts = urlsplit(url)
        host = parts.hostname
        port = parts.port
    except ValueError as exc:
        raise ValueError("Invalid provider URL") from exc
    if (parts.scheme not in ("http", "https") or not host or parts.username is not None
            or parts.password is not None or parts.query or parts.fragment):
        raise ValueError("Provider URL must be an HTTP(S) URL without credentials, query, or fragment")
    loopback = _is_loopback(host)
    if not loopback and not allow_remote:
        raise ValueError("Remote provider access requires allow_remote=True")
    if not loopback and parts.scheme != "https":
        raise ValueError("Remote provider URLs must use HTTPS")
    # Force evaluation of port validation above and normalize an absent path.
    del port
    path = parts.path.rstrip("/")
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def _endpoint(base_url: str, suffix: str) -> str:
    return base_url.rstrip("/") + "/" + suffix.lstrip("/")


def _opener_for(url: str):
    host = urlsplit(url).hostname or ""
    # Local calls must ignore ambient proxy settings, including for ::1/localhost.
    proxy_handler = ProxyHandler({}) if _is_loopback(host) else ProxyHandler()
    return build_opener(proxy_handler, _NoRedirect)


def _openai_payload(base_url: str, model: str, request: str) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "user", "content": request}],
        "stream": False,
    }
    # OpenAI now deprecates max_tokens and excludes it for reasoning models.
    # Other compatible servers commonly implement the legacy field instead.
    host = (urlsplit(base_url).hostname or "").lower()
    payload["max_completion_tokens" if host == "api.openai.com" else "max_tokens"] = 4096
    return payload


def _api_key(api_key_env: str | None) -> str | None:
    if api_key_env is None:
        return None
    if not isinstance(api_key_env, str) or not api_key_env.isidentifier():
        raise ValueError("api_key_env must be an environment variable name")
    value = os.environ.get(api_key_env)
    if not value:
        raise ValueError("The configured API key environment variable is unset or empty")
    if "\r" in value or "\n" in value or len(value) > 16_384:
        raise ValueError("The configured API key has an invalid value")
    return value


def _extract_text(provider: str, data: dict[str, Any]) -> str:
    try:
        if provider == "ollama":
            text = data["message"]["content"]
        elif provider == "anthropic":
            blocks = data["content"]
            if not isinstance(blocks, list):
                raise TypeError
            text = "".join(block["text"] for block in blocks
                           if isinstance(block, dict) and block.get("type") == "text")
        else:
            text = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError("Provider returned an unexpected response shape") from exc
    if not isinstance(text, str):
        raise RuntimeError("Provider returned no text; verify the selected model supports text chat")
    if not text.strip():
        raise RuntimeError("Provider returned empty text; verify the selected model and try again")
    if len(text) > _MAX_TEXT_CHARS:
        raise RuntimeError("Provider response text exceeds the configured size limit")
    return text


def _post(url: str, payload: dict[str, Any], headers: dict[str, str], timeout: float,
          provider: str) -> dict[str, Any]:
    try:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ValueError("Request could not be encoded") from exc
    if len(body) > _MAX_REQUEST_BYTES:
        raise ValueError("Request exceeds the configured size limit")
    request_headers = {"Content-Type": "application/json", "Accept": "application/json",
                       "User-Agent": "prompt-forge-harness/1"}
    request_headers.update(headers)
    req = Request(url, data=body, headers=request_headers, method="POST")
    opener = _opener_for(url)
    try:
        with opener.open(req, timeout=timeout) as response:
            content_type = response.headers.get_content_type()
            if content_type != "application/json" and not content_type.endswith("+json"):
                raise RuntimeError("Provider returned a non-JSON response")
            raw = response.read(_MAX_RESPONSE_BYTES + 1)
    except HTTPError as exc:
        # Avoid exposing provider bodies, URLs (which may contain private host data), or keys.
        code = exc.code
        exc.close()
        if 300 <= code < 400:
            raise RuntimeError("Provider redirects are not followed") from None
        raise RuntimeError("Provider request failed with HTTP " + str(code)) from None
    except (URLError, TimeoutError, socket.timeout, OSError, http.client.HTTPException) as exc:
        if isinstance(exc, (TimeoutError, socket.timeout)):
            raise RuntimeError("Provider request timed out") from None
        raise RuntimeError("Could not reach provider") from None
    if len(raw) > _MAX_RESPONSE_BYTES:
        raise RuntimeError("Provider response exceeds the configured size limit")
    try:
        data = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("Provider returned invalid JSON") from None
    if not isinstance(data, dict):
        raise RuntimeError("Provider returned an unexpected response shape")
    if provider == "ollama" and "error" in data:
        raise RuntimeError("Provider returned an error response")
    if provider == "anthropic" and data.get("type") == "error":
        raise RuntimeError("Provider returned an error response")
    if provider == "openai-compatible" and "error" in data:
        raise RuntimeError("Provider returned an error response")
    return data


def generate(provider: str, model: str, request: str, *, base_url: str | None = None,
             api_key_env: str | None = None, allow_remote: bool = False,
             timeout: float = 90) -> str:
    """Generate one text response through a local or explicitly allowed API.

    ``provider`` is ``ollama``, ``openai-compatible`` (also ``openai``), or
    ``anthropic``. A key is read only when ``api_key_env`` names its environment
    variable. Remote calls require ``allow_remote=True`` and HTTPS. Redirects are
    refused and response bodies are size-limited.
    """
    if not isinstance(provider, str):
        raise ValueError("Unknown provider")
    provider = provider.strip().lower()
    if provider == "openai":
        provider = "openai-compatible"
    if provider not in ("ollama", "openai-compatible", "anthropic"):
        raise ValueError("Unsupported provider; use ollama, openai-compatible, or anthropic")
    if not isinstance(model, str) or not model.strip() or len(model) > 512:
        raise ValueError("Model must be a non-empty string of at most 512 characters")
    if not isinstance(request, str) or not request.strip():
        raise ValueError("Request must be non-empty text")
    if len(request.encode("utf-8")) > _MAX_REQUEST_BYTES - 4096:
        raise ValueError("Request exceeds the configured size limit")
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
        raise ValueError("timeout must be greater than 0 and at most 600 seconds")
    if timeout <= 0 or timeout > _MAX_TIMEOUT:
        raise ValueError("timeout must be greater than 0 and at most 600 seconds")
    try:
        finite_timeout = math.isfinite(timeout)
    except OverflowError:
        finite_timeout = False
    if not finite_timeout:
        raise ValueError("timeout must be greater than 0 and at most 600 seconds")
    if not isinstance(allow_remote, bool):
        raise ValueError("allow_remote must be a boolean")

    key = _api_key(api_key_env)
    if provider == "ollama":
        base = _validate_url(base_url or "http://127.0.0.1:11434", allow_remote=allow_remote)
        url = _endpoint(base, "api/chat")
        payload = {"model": model.strip(), "messages": [{"role": "user", "content": request}],
                   "stream": False}
        headers = {"Authorization": "Bearer " + key} if key else {}
    elif provider == "openai-compatible":
        if not base_url:
            raise ValueError("openai-compatible requires base_url with its API prefix, such as /v1")
        base = _validate_url(base_url, allow_remote=allow_remote)
        url = _endpoint(base, "chat/completions")
        payload = _openai_payload(base, model.strip(), request)
        headers = {"Authorization": "Bearer " + key} if key else {}
    else:
        base = _validate_url(base_url or "https://api.anthropic.com", allow_remote=allow_remote)
        url = _endpoint(base, "v1/messages")
        payload = {"model": model.strip(), "max_tokens": 4096,
                   "messages": [{"role": "user", "content": request}]}
        headers = {"anthropic-version": _ANTHROPIC_VERSION}
        if key:
            headers["x-api-key"] = key

    data = _post(url, payload, headers, float(timeout), provider)
    return _extract_text(provider, data)


__all__ = ["generate"]
