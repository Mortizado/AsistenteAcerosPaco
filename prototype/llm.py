"""Clientes LLM con streaming, *tool calling* y cancelación inmediata.

* ``OllamaBackend`` (por defecto, 100 % local): API nativa ``/api/chat``.
* ``OpenAIBackend``: cualquier API compatible con OpenAI
  (``/v1/chat/completions``). La clave se lee de la variable de entorno cuyo
  nombre indica la configuración; si no existe se vuelve a Ollama.
* ``ScriptedBackend``: respuestas programadas para la autocomprobación.

Solo se usa la biblioteca estándar (``http.client``) para no depender de SDKs
y poder abortar la petición cerrando el socket desde otro hilo (*barge-in*).
"""

from __future__ import annotations

import http.client
import json
import logging
import os
import socket
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable
from urllib.parse import urlparse

log = logging.getLogger("paco.llm")


@dataclass
class ToolCall:
    name: str
    arguments: dict[str, Any]


@dataclass
class LLMReply:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    cancelled: bool = False
    error: str | None = None
    t_first_token: float | None = None


class LLMError(RuntimeError):
    pass


class CancelToken:
    """Permite abortar una generación en curso desde cualquier hilo."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._conn: http.client.HTTPConnection | None = None
        self._lock = threading.Lock()

    def attach(self, conn: http.client.HTTPConnection) -> None:
        with self._lock:
            self._conn = conn
            if self._event.is_set():
                self._abort_socket()

    def cancel(self) -> None:
        with self._lock:
            self._event.set()
            self._abort_socket()

    def _abort_socket(self) -> None:
        conn = self._conn
        if conn is not None and conn.sock is not None:
            try:
                conn.sock.shutdown(socket.SHUT_RDWR)  # desbloquea el recv del otro hilo
            except OSError:
                pass

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()


def _parse_args(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


class _HTTPStreamBackend:
    def __init__(self, base_url: str, cfg) -> None:
        url = urlparse(base_url)
        self.scheme, self.host, self.port = url.scheme, url.hostname, url.port
        self.base_path = url.path.rstrip("/")
        self.connect_timeout = float(cfg.get("llm.connect_timeout_s", 3.0))
        self.first_token_timeout = float(cfg.get("llm.first_token_timeout_s", 15.0))
        self.total_timeout = float(cfg.get("llm.total_timeout_s", 30.0))
        self.temperature = float(cfg.get("llm.temperature", 0.1))
        self.max_tokens = int(cfg.get("llm.max_tokens", 160))

    def _open(self, path: str, body: dict, headers: dict[str, str], cancel: CancelToken):
        cls = http.client.HTTPSConnection if self.scheme == "https" else http.client.HTTPConnection
        conn = cls(self.host, self.port, timeout=self.connect_timeout)
        try:
            conn.connect()
        except OSError as exc:
            raise LLMError(f"No se puede conectar con el LLM en {self.host}:{self.port} ({exc})") from exc
        conn.sock.settimeout(self.first_token_timeout)
        cancel.attach(conn)
        conn.request("POST", self.base_path + path, body=json.dumps(body).encode("utf-8"),
                     headers={"Content-Type": "application/json", **headers})
        resp = conn.getresponse()
        if resp.status != 200:
            detail = resp.read(500).decode("utf-8", "replace")
            conn.close()
            raise LLMError(f"HTTP {resp.status}: {detail}")
        return conn, resp

    def _lines(self, resp, cancel: CancelToken, deadline: float) -> Iterable[bytes]:
        while not cancel.cancelled:
            if time.monotonic() > deadline:
                raise LLMError("Tiempo máximo de generación agotado")
            try:
                line = resp.readline()
            except (OSError, ValueError, http.client.HTTPException):
                if cancel.cancelled:
                    return
                raise
            if not line:
                return
            line = line.strip()
            if line:
                yield line


class OllamaBackend(_HTTPStreamBackend):
    name = "ollama"

    def __init__(self, cfg) -> None:
        super().__init__(cfg.get("llm.ollama.host", "http://127.0.0.1:11434"), cfg)
        self.model = cfg.get("llm.ollama.model")
        self.keep_alive = cfg.get("llm.ollama.keep_alive", "30m")
        self.think = bool(cfg.get("llm.ollama.think", False))
        self.num_ctx = int(cfg.get("llm.ollama.num_ctx", 3072))

    def chat_stream(self, messages, tools, on_text: Callable[[str], None], cancel: CancelToken) -> LLMReply:
        body = {"model": self.model, "messages": messages, "tools": tools, "stream": True,
                "think": self.think, "keep_alive": self.keep_alive,
                "options": {"temperature": self.temperature, "num_predict": self.max_tokens,
                            "num_ctx": self.num_ctx}}
        reply = LLMReply()
        conn, resp = self._open("/api/chat", body, {}, cancel)
        try:
            for line in self._lines(resp, cancel, time.monotonic() + self.total_timeout):
                chunk = json.loads(line)
                if "error" in chunk:
                    raise LLMError(chunk["error"])
                msg = chunk.get("message") or {}
                content, calls = msg.get("content") or "", msg.get("tool_calls") or []
                if (content or calls) and reply.t_first_token is None:
                    reply.t_first_token = time.perf_counter()
                if content:
                    reply.text += content
                    on_text(content)
                for call in calls:
                    fn = call.get("function", {})
                    reply.tool_calls.append(ToolCall(fn.get("name", ""), _parse_args(fn.get("arguments"))))
                if chunk.get("done"):
                    break
        finally:
            conn.close()
        reply.cancelled = cancel.cancelled
        return reply

    def ping(self) -> bool:
        try:
            conn = http.client.HTTPConnection(self.host, self.port, timeout=1.5)
            conn.request("GET", "/api/tags")
            resp = conn.getresponse()
            data = json.loads(resp.read() or b"{}")
            conn.close()
            names = {m.get("name") for m in data.get("models", [])}
            return resp.status == 200 and (self.model in names or f"{self.model}:latest" in names)
        except (OSError, ValueError, http.client.HTTPException):
            return False


class OpenAIBackend(_HTTPStreamBackend):
    name = "openai"

    def __init__(self, cfg, api_key: str) -> None:
        super().__init__(cfg.get("llm.openai.base_url"), cfg)
        self.model = cfg.get("llm.openai.model")
        self.api_key = api_key

    @staticmethod
    def _to_openai(messages: list[dict]) -> list[dict]:
        """Historial neutro (estilo Ollama) → formato OpenAI con ``tool_call_id``."""
        out, last_id = [], None
        for i, m in enumerate(messages):
            if m.get("tool_calls"):
                calls = []
                for j, c in enumerate(m["tool_calls"]):
                    last_id = f"call_{i}_{j}"
                    calls.append({"id": last_id, "type": "function", "function": {
                        "name": c["function"]["name"],
                        "arguments": json.dumps(c["function"].get("arguments", {}), ensure_ascii=False)}})
                out.append({"role": "assistant", "content": m.get("content") or None, "tool_calls": calls})
            elif m["role"] == "tool":
                out.append({"role": "tool", "tool_call_id": last_id or "call_0", "content": m["content"]})
            else:
                out.append({"role": m["role"], "content": m["content"]})
        return out

    def chat_stream(self, messages, tools, on_text, cancel: CancelToken) -> LLMReply:
        body = {"model": self.model, "messages": self._to_openai(messages), "tools": tools, "stream": True,
                "temperature": self.temperature, "max_tokens": self.max_tokens}
        reply = LLMReply()
        pending: dict[int, dict[str, str]] = {}
        conn, resp = self._open("/chat/completions", body, {"Authorization": f"Bearer {self.api_key}"}, cancel)
        try:
            for line in self._lines(resp, cancel, time.monotonic() + self.total_timeout):
                if not line.startswith(b"data:"):
                    continue
                payload = line[5:].strip()
                if payload == b"[DONE]":
                    break
                chunk = json.loads(payload)
                for choice in chunk.get("choices", []):
                    delta = choice.get("delta") or {}
                    content = delta.get("content") or ""
                    if (content or delta.get("tool_calls")) and reply.t_first_token is None:
                        reply.t_first_token = time.perf_counter()
                    if content:
                        reply.text += content
                        on_text(content)
                    for tc in delta.get("tool_calls") or []:
                        slot = pending.setdefault(tc.get("index", 0), {"name": "", "arguments": ""})
                        fn = tc.get("function") or {}
                        slot["name"] += fn.get("name") or ""
                        slot["arguments"] += fn.get("arguments") or ""
        finally:
            conn.close()
        reply.tool_calls = [ToolCall(v["name"], _parse_args(v["arguments"])) for _, v in sorted(pending.items())]
        reply.cancelled = cancel.cancelled
        return reply

    def ping(self) -> bool:
        return bool(self.api_key)


class ScriptedBackend:
    """Backend determinista: ``script`` es una función (messages, tools) -> LLMReply."""

    name = "scripted"

    def __init__(self, script: Callable[[list, list], LLMReply], *, token_delay: float = 0.0):
        self.script = script
        self.token_delay = token_delay
        self.calls: list[list] = []

    def chat_stream(self, messages, tools, on_text, cancel: CancelToken) -> LLMReply:
        self.calls.append(messages)
        planned = self.script(messages, tools)
        reply = LLMReply(tool_calls=list(planned.tool_calls))
        for word in planned.text.split(" ") if planned.text else []:
            if cancel.cancelled:
                reply.cancelled = True
                return reply
            if reply.t_first_token is None:
                reply.t_first_token = time.perf_counter()
            piece = word + " "
            reply.text += piece
            on_text(piece)
            if self.token_delay:
                time.sleep(self.token_delay)
        if reply.t_first_token is None:
            reply.t_first_token = time.perf_counter()
        reply.cancelled = cancel.cancelled
        return reply

    def ping(self) -> bool:
        return True


def create_backend(cfg):
    if cfg.get("llm.backend") == "openai":
        env = cfg.get("llm.openai.api_key_env", "OPENAI_API_KEY")
        key = os.environ.get(env, "").strip()
        if key:
            return OpenAIBackend(cfg, key)
        log.warning("llm.backend=openai pero %s no está definida: se usa Ollama local", env)
    return OllamaBackend(cfg)


class SentenceSplitter:
    """Acumula tokens y emite frases completas en cuanto terminan en . ? ! :

    No corta números decimales ("4.5") ni abreviaturas de una letra.
    """

    ENDINGS = ".?!:"

    def __init__(self, emit: Callable[[str], None], min_chars: int = 12):
        self.emit = emit
        self.min_chars = min_chars
        self.buffer = ""

    def feed(self, text: str) -> None:
        self.buffer += text
        while True:
            cut = self._find_cut()
            if cut is None:
                return
            sentence, self.buffer = self.buffer[:cut].strip(), self.buffer[cut:]
            if sentence:
                self.emit(sentence)

    def _find_cut(self) -> int | None:
        buf = self.buffer
        for i, ch in enumerate(buf):
            if ch not in self.ENDINGS or i + 1 >= len(buf):
                continue
            nxt = buf[i + 1]
            if not nxt.isspace():
                continue  # "4.5", "12:30" o el token aún no ha terminado
            if i + 1 < self.min_chars:
                continue
            if ch == "." and i >= 1 and buf[i - 1].isalpha() and (i < 2 or not buf[i - 2].isalpha()):
                continue  # abreviatura de una letra: "N. 3"
            return i + 1
        return None

    def flush(self) -> None:
        rest, self.buffer = self.buffer.strip(), ""
        if rest:
            self.emit(rest)
