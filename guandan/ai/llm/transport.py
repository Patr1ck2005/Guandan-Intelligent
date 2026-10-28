"""Chat Completions transport with one deadline shared by all attempts."""
from __future__ import annotations

import asyncio
import json
import time

import httpx


class LLMClientError(Exception):
    category = "protocol"


class LLMAuthError(LLMClientError):
    category = "authentication"


class LLMRateLimitError(LLMClientError):
    category = "rate_limit"


class LLMTimeoutError(LLMClientError):
    category = "timeout"


class LLMIncompleteError(LLMClientError):
    category = "incomplete_output"


class LLMNetworkError(LLMClientError):
    category = "network"


class ChatCompletionsClient:
    def __init__(self, config, transport=None):
        self.config = config
        self.transport = transport
        self.attempts = 0

    @property
    def endpoint(self):
        return self.config.api_base_url.rstrip("/") + "/chat/completions"

    def chat(self, messages, tracker=None):
        self.attempts = 0
        if not self.config.api_key:
            raise LLMAuthError("Credential environment variable is not set")
        started = time.monotonic()
        from .call_context import current_call
        call = current_call.get()
        result = None
        error = None
        try:
            if call:
                call.begin(self.config)
            started=time.monotonic()
            result = asyncio.run(self._chat(messages, tracker))
        except (TimeoutError, httpx.TimeoutException):
            error = 'timeout'
            raise LLMTimeoutError("LLM request exceeded its total time budget") from None
        except Exception as exc:
            error = getattr(exc, 'category', 'protocol')
            result = getattr(exc, 'response', None)
            raise
        finally:
            if call:
                call.finish(result, error)
        result.update(elapsed_ms=round((time.monotonic() - started) * 1000, 1),
                      attempts=self.attempts, provider=self.config.provider)
        return result

    async def _chat(self, messages, tracker):
        cfg = self.config
        body = dict(model=cfg.model, messages=messages, max_tokens=cfg.max_tokens, stream=cfg.stream)
        if cfg.reasoning_effort != "none":
            body["reasoning_effort"] = cfg.reasoning_effort
        else:
            body["temperature"] = cfg.temperature
            if cfg.provider in ("bai", "deepseek"):
                body["thinking"] = {"type": "disabled"}
        if cfg.stream:
            body["stream_options"] = {"include_usage": True}
        async with asyncio.timeout(cfg.timeout_s):
            async with httpx.AsyncClient(transport=self.transport, timeout=cfg.timeout_s,
                    headers={"Authorization": "Bearer " + cfg.api_key}) as client:
                for attempt in range(cfg.max_retries + 1):
                    self.attempts += 1
                    try:
                        result = await self._request(client, body)
                    except httpx.HTTPStatusError as exc:
                        code = exc.response.status_code
                        if code in (401, 403):
                            raise LLMAuthError("Provider rejected credentials") from None
                        if code == 429:
                            error = LLMRateLimitError("Provider rate limit")
                        elif 500 <= code < 600:
                            error = LLMNetworkError("Provider temporarily unavailable")
                        else:
                            raise LLMClientError("Provider rejected request (HTTP %s)" % code) from None
                    except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError) as exc:
                        error = (LLMTimeoutError("Provider timed out") if isinstance(exc, httpx.TimeoutException)
                                 else LLMNetworkError("Temporary network failure"))
                    else:
                        # Account for billed output even when it cannot be used.
                        if tracker is not None and cfg.track_tokens:
                            tracker.record(result["usage"], result["model"], cfg.provider)
                        if result["finish_reason"] != "stop" or not result["content"].strip():
                            error = LLMIncompleteError("Missing final text or incomplete completion")
                            error.response = result
                            raise error
                        return result
                    if attempt >= cfg.max_retries:
                        raise error from None
                    await asyncio.sleep(0.5)

    async def _request(self, client, body):
        result = dict(content="", usage={}, model=self.config.model, finish_reason=None)
        try:
            if not self.config.stream:
                response = await client.post(self.endpoint, json=body)
                response.raise_for_status()
                data = response.json()
                choices = data.get("choices") or []
                if choices:
                    result["content"] = (choices[0].get("message") or {}).get("content") or ""
                    result["finish_reason"] = choices[0].get("finish_reason")
                result["model"] = data.get("model") or self.config.model
                result["usage"] = data.get("usage") or {}
            else:
                parts = []
                async with client.stream("POST", self.endpoint, json=body) as response:
                    response.raise_for_status()
                    async for line in response.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        payload = line[5:].strip()
                        if payload == "[DONE]":
                            break
                        if not payload:
                            continue
                        data = json.loads(payload)
                        result["model"] = data.get("model") or result["model"]
                        result["usage"] = data.get("usage") or result["usage"]
                        choices = data.get("choices") or []
                        if not choices:
                            continue
                        choice = choices[0]
                        delta = choice.get("delta") or {}
                        if delta.get("content"):
                            parts.append(delta["content"])
                        if choice.get("finish_reason"):
                            result["finish_reason"] = choice["finish_reason"]
                result["content"] = "".join(parts)
            if not isinstance(result["usage"], dict) or not isinstance(result["content"], str):
                raise ValueError()
            return result
        except (ValueError, TypeError, KeyError, IndexError, AttributeError):
            raise LLMClientError("Malformed Chat Completions response") from None

    def close(self):
        # Each call owns its HTTP connection pool and closes it before returning.
        pass
