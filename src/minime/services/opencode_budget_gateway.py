"""Unix-socket gateway that budgets OpenCode requests before provider forwarding."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx

from minime.services.opencode_budget import BudgetGateDecision, OpenCodeBudgetGate

MAX_REQUEST_BYTES = 8 * 1024 * 1024


@dataclass(frozen=True)
class BudgetGatewayResult:
    request_number: int | None
    decision: str
    reason: str
    model: str | None
    input_token_upper_bound: int
    output_token_bound: int
    reserved_cost_usd: str


class OpenCodeBudgetGateway:
    """Serve one stage's shared budget over a private Unix domain socket."""

    def __init__(
        self,
        gate: OpenCodeBudgetGate,
        *,
        upstream_base_url: str,
        api_key: str | None,
        allow_insecure_local_upstream: bool = False,
    ) -> None:
        parsed = urlsplit(upstream_base_url)
        local = parsed.hostname in {"127.0.0.1", "localhost", "::1"}
        if parsed.scheme != "https" and not (allow_insecure_local_upstream and local):
            raise ValueError("Provider gateway requires HTTPS except for an explicit loopback test endpoint")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("Provider gateway endpoint contains unsupported URL components")
        self.gate = gate
        self.upstream_base_url = upstream_base_url.rstrip("/")
        self.api_key = api_key
        self.allow_insecure_local_upstream = allow_insecure_local_upstream
        self._server: asyncio.AbstractServer | None = None
        self.request_log = gate.request_log
        self._observed_generations: dict[str, dict[str, Any]] = {}
        self._unidentified_usage_seq: int = 0

    @staticmethod
    def _cache_usage(usage: dict[str, Any]) -> dict[str, int | None]:
        """Preserve provider cache counters without treating absent fields as zero."""
        prompt_details = usage.get("prompt_tokens_details")
        input_details = usage.get("input_tokens_details")
        prompt_details = prompt_details if isinstance(prompt_details, dict) else {}
        input_details = input_details if isinstance(input_details, dict) else {}

        def first_int(*values: Any) -> int | None:
            for value in values:
                if type(value) is int and value >= 0:
                    return value
            return None

        return {
            "cache_read_input_tokens": first_int(
                usage.get("cache_read_input_tokens"),
                usage.get("cached_input_tokens"),
                usage.get("cache_hit_tokens"),
                usage.get("prompt_cache_hit_tokens"),
                input_details.get("cache_read_input_tokens"),
                input_details.get("cached_tokens"),
                prompt_details.get("cached_tokens"),
            ),
            "cache_miss_input_tokens": first_int(
                usage.get("cache_miss_input_tokens"),
                usage.get("cache_miss_tokens"),
                usage.get("prompt_cache_miss_tokens"),
                input_details.get("cache_miss_input_tokens"),
                input_details.get("cache_miss_tokens"),
            ),
            "cache_creation_input_tokens": first_int(
                usage.get("cache_creation_input_tokens"),
                input_details.get("cache_creation_input_tokens"),
                prompt_details.get("cache_creation_input_tokens"),
                prompt_details.get("cache_creation_tokens"),
            ),
        }

    @staticmethod
    def _terminal_observed(body: bytes) -> bool:
        """Trust streaming usage only after a complete terminal event."""
        text = body.decode("utf-8", errors="replace")
        if text.lstrip().startswith("{"):
            return True
        if "data: [DONE]" in text or "data:[DONE]" in text:
            return True
        for line in text.splitlines():
            if not line.strip().startswith("data:"):
                continue
            try:
                payload = json.loads(line.split(":", 1)[1].strip())
            except (ValueError, IndexError):
                continue
            if isinstance(payload, dict):
                if payload.get("type") in {"response.completed", "step_finish", "message.completed"}:
                    return True
                choices = payload.get("choices")
                if isinstance(choices, list) and any(
                    isinstance(choice, dict) and choice.get("finish_reason") is not None
                    for choice in choices
                ):
                    return True
        return False

    async def start(self, socket_path: str) -> None:
        self._server = await asyncio.start_unix_server(self._handle_client, path=socket_path)

    async def close(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    async def _handle_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            request_line = await asyncio.wait_for(reader.readline(), timeout=10)
            if len(request_line) > 8192 or not request_line.endswith(b"\r\n"):
                await self._respond(writer, 400, {"error": "invalid request line"})
                return
            parts = request_line.decode("ascii", errors="strict").strip().split(" ")
            if len(parts) != 3 or parts[0] != "POST" or not parts[2].startswith("HTTP/1."):
                await self._respond(writer, 405, {"error": "only HTTP POST is supported"})
                return
            path = parts[1]
            headers: dict[str, str] = {}
            while True:
                line = await asyncio.wait_for(reader.readline(), timeout=10)
                if line in (b"\r\n", b"\n"):
                    break
                if len(line) > 8192 or b":" not in line:
                    await self._respond(writer, 400, {"error": "invalid request headers"})
                    return
                name, value = line.decode("latin-1").split(":", 1)
                headers[name.strip().lower()] = value.strip()
            if headers.get("transfer-encoding", "").lower() == "chunked":
                await self._respond(writer, 400, {"error": "chunked requests are unsupported"})
                return
            try:
                body_size = int(headers.get("content-length", "-1"))
            except ValueError:
                body_size = -1
            if body_size < 0 or body_size > MAX_REQUEST_BYTES:
                await self._respond(writer, 413, {"error": "request body size is missing or too large"})
                return
            body = await asyncio.wait_for(reader.readexactly(body_size), timeout=10)
            decision, payload = await self.gate.reserve_before_send(body)
            try:
                wire_model = json.loads(body).get("model")
            except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
                wire_model = None
            self.request_log.append(
                BudgetGatewayResult(
                    request_number=decision.request_number,
                    decision="ALLOW" if decision.allowed else "BLOCK",
                    reason=decision.reason,
                    model=wire_model if isinstance(wire_model, str) else None,
                    input_token_upper_bound=decision.reserved_input_tokens,
                    output_token_bound=decision.reserved_output_tokens,
                    reserved_cost_usd=str(decision.reserved_cost_usd),
                )
            )
            if not decision.allowed or payload is None:
                await self._respond(
                    writer,
                    402,
                    {"error": {"type": "stage_budget_exceeded", "message": decision.reason}},
                )
                return
            result = await self._forward(path, payload, decision)
            await self._respond(writer, result[0], result[1], content_type=result[2])
        except (asyncio.TimeoutError, asyncio.IncompleteReadError, UnicodeError, ValueError):
            await self._respond(writer, 400, {"error": "malformed gateway request"})
        except httpx.HTTPError:
            await self._respond(writer, 502, {"error": "provider transport failed"})
        except Exception:
            await self._respond(writer, 502, {"error": "budget gateway failed closed"})
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass

    async def _forward(
        self, path: str, payload: dict, decision: BudgetGateDecision
    ) -> tuple[int, bytes, str]:
        del decision
        normalized_path = path.removeprefix("/v1")
        if not normalized_path.startswith("/") or ".." in normalized_path.split("/"):
            return 404, b'{"error":"unknown model route"}', "application/json"
        url = self.upstream_base_url + normalized_path
        auth = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        upstream_model = getattr(self.gate.budget, "upstream_model", None)
        forward_payload = (
            {**payload, "model": upstream_model}
            if upstream_model and payload.get("model") != upstream_model
            else payload
        )
        async with httpx.AsyncClient(timeout=120, follow_redirects=False) as client:
            response = await client.post(
                url,
                content=json.dumps(forward_payload, separators=(",", ":")).encode(),
                headers={
                    "Content-Type": "application/json",
                    "X-MiniMe-Budget-Gateway": "enforced",
                    **auth,
                },
            )
            if response.status_code == 200:
                self._record_provider_usage(response.content)
            return (
                response.status_code,
                response.content,
                response.headers.get("content-type", "application/json"),
            )

    def _record_provider_usage(self, body: bytes) -> None:
        """Capture minimal provider-reported usage/cost metadata without storing full bodies."""
        terminal_observed = self._terminal_observed(body)
        text = body.decode("utf-8", errors="replace").strip()
        candidates: list[dict[str, Any]] = []
        if text.startswith("{"):
            try:
                parsed = json.loads(text)
                if isinstance(parsed, dict):
                    candidates.append(parsed)
            except ValueError:
                pass
        else:
            for line in text.splitlines():
                stripped = line.strip()
                if not stripped.startswith("data:"):
                    continue
                raw_json = stripped[5:].strip()
                if not raw_json or raw_json == "[DONE]":
                    continue
                try:
                    parsed = json.loads(raw_json)
                    if isinstance(parsed, dict):
                        candidates.append(parsed)
                except ValueError:
                    continue

        if not candidates:
            self._unidentified_usage_seq += 1
            key = f"anon:{self._unidentified_usage_seq}"
            self._observed_generations[key] = {
                "generation_id": None,
                "model": None,
                "usage": {"prompt_tokens": None, "completion_tokens": None, "total_tokens": None, "cost": None},
                "usage_missing": True,
                "terminal_observed": terminal_observed,
            }
            return

        for payload in candidates:
            usage = payload.get("usage")
            gen_id = payload.get("id")
            if isinstance(gen_id, str) and gen_id.strip():
                key = gen_id.strip()
            else:
                self._unidentified_usage_seq += 1
                key = f"anon:{self._unidentified_usage_seq}"
            if not isinstance(usage, dict):
                self._observed_generations[key] = {
                    "generation_id": key if not key.startswith("anon:") else None,
                    "model": payload.get("model"),
                    "usage": {"prompt_tokens": None, "completion_tokens": None, "total_tokens": None, "cost": None},
                    "usage_missing": True,
                    "terminal_observed": terminal_observed,
                }
                continue
            record: dict[str, Any] = {
                "generation_id": key if not key.startswith("anon:") else None,
                "model": payload.get("model"),
                "usage": {
                    "prompt_tokens": usage.get("prompt_tokens", usage.get("input_tokens")),
                    "completion_tokens": usage.get("completion_tokens", usage.get("output_tokens")),
                    "total_tokens": usage.get("total_tokens"),
                    "cost": usage.get(
                        "cost",
                        usage.get(
                            "cost_usd",
                            usage.get("total_cost_usd", usage.get("observed_cost_usd")),
                        ),
                    ),
                    **self._cache_usage(usage),
                },
                "terminal_observed": terminal_observed,
            }
            if not terminal_observed:
                record["usage_missing"] = True
                record["usage"] = {key: None for key in record["usage"]}
            if payload.get("created") is not None:
                record["timestamp"] = payload.get("created")
            self._observed_generations[key] = record

    def observed_usage_lines(self) -> tuple[str, ...]:
        """Return minimal JSON-serialized provider usage records for extract_execution_usage."""
        return tuple(
            json.dumps(record, separators=(",", ":"), default=str)
            for record in self._observed_generations.values()
        )

    @staticmethod
    async def _respond(
        writer: asyncio.StreamWriter,
        status: int,
        payload: dict | bytes,
        *,
        content_type: str = "application/json",
    ) -> None:
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        reason = {200: "OK", 400: "Bad Request", 402: "Payment Required", 404: "Not Found",
                  405: "Method Not Allowed", 413: "Payload Too Large", 502: "Bad Gateway"}.get(status, "Error")
        writer.write(
            f"HTTP/1.1 {status} {reason}\r\nContent-Type: {content_type}\r\n"
            f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode("ascii")
            + body
        )
        await writer.drain()
