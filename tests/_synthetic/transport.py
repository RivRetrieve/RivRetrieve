"""Deterministic scripted transport helpers for synthetic live providers."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from rivretrieve._internal.transport import (
    TransportFailure,
    TransportFailureReason,
    TransportRequest,
    TransportResponse,
)

DEFAULT_RETRIEVED_AT = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)

type TransportHandler = Callable[[TransportRequest], TransportResponse | Mapping[str, Any] | bytes | Exception]


def json_response(
    body: Mapping[str, Any] | bytes,
    request: TransportRequest,
    *,
    status_code: int = 200,
    retrieved_at: datetime = DEFAULT_RETRIEVED_AT,
    content_type: str = "application/json",
) -> TransportResponse:
    """Build a TransportResponse from a JSON mapping or pre-encoded bytes."""
    raw = body if isinstance(body, bytes) else json.dumps(body, separators=(",", ":")).encode("utf-8")
    return TransportResponse(
        content=raw,
        status_code=status_code,
        retrieved_at=retrieved_at,
        content_type=content_type,
        url=request.url,
        request_parameters=request.params,
    )


def http_failure(
    request: TransportRequest,
    *,
    status_code: int = 503,
    reason: TransportFailureReason = TransportFailureReason.HTTP_STATUS,
    attempts: int = 1,
    response: TransportResponse | None = None,
) -> TransportFailure:
    """Build a TransportFailure for a scripted request."""
    return TransportFailure(request, reason, attempts, status_code=status_code, response=response)


class ScriptedTransport:
    """Composable in-memory Transport recording every outbound request."""

    def __init__(
        self,
        handler: TransportHandler | None = None,
        *,
        retrieved_at: datetime = DEFAULT_RETRIEVED_AT,
    ) -> None:
        self._handler = handler
        self._rules: list[tuple[Callable[[TransportRequest], bool], TransportHandler]] = []
        self._retrieved_at = retrieved_at
        self.calls: list[TransportRequest] = []

    def when(
        self,
        predicate: Callable[[TransportRequest], bool],
        handler: TransportHandler,
    ) -> ScriptedTransport:
        """Register a conditional response or failure rule evaluated in insertion order."""
        self._rules.append((predicate, handler))
        return self

    def when_param(
        self,
        key: str,
        value: str,
        handler: TransportHandler,
    ) -> ScriptedTransport:
        """Match requests whose query parameter equals value."""
        return self.when(lambda req: (req.params or {}).get(key) == value, handler)

    def send(self, request: TransportRequest) -> TransportResponse:
        self.calls.append(request)
        handler = self._handler
        for predicate, matched in self._rules:
            if predicate(request):
                handler = matched
                break
        if handler is None:
            raise AssertionError(f"No scripted response matched request {request.url!r} params={request.params!r}")
        outcome = handler(request)
        if isinstance(outcome, BaseException):
            raise outcome
        if isinstance(outcome, TransportResponse):
            return outcome
        return json_response(outcome, request, retrieved_at=self._retrieved_at)

    def with_retrieved_at(self, retrieved_at: datetime) -> ScriptedTransport:
        """Return a shallow wrapper overriding retrieved_at on successful responses."""
        parent = self

        def _shifted(request: TransportRequest) -> TransportResponse:
            response = parent.send(request)
            return replace(response, retrieved_at=retrieved_at)

        return ScriptedTransport(_shifted, retrieved_at=retrieved_at)

    def with_time_shift(self, delta: timedelta) -> ScriptedTransport:
        """Return a shallow wrapper shifting retrieved_at by delta."""
        parent = self

        def _shifted(request: TransportRequest) -> TransportResponse:
            response = parent.send(request)
            return replace(response, retrieved_at=response.retrieved_at + delta)

        return ScriptedTransport(_shifted, retrieved_at=self._retrieved_at + delta)


def refused_transport(
    *,
    status_code: int = 503,
    reason: TransportFailureReason = TransportFailureReason.HTTP_STATUS,
) -> ScriptedTransport:
    """Return a transport that raises TransportFailure on every call."""
    return ScriptedTransport(lambda req: http_failure(req, status_code=status_code, reason=reason))


def forbidden_transport(message: str = "Unexpected network call reached transport") -> ScriptedTransport:
    """Return a transport that fails the active pytest test if contacted."""

    def _fail(request: TransportRequest) -> TransportResponse:
        pytest.fail(f"{message}: {request.url}", pytrace=False)

    return ScriptedTransport(_fail)
