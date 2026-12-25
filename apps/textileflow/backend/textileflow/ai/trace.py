"""Record an AI workflow run and its steps, for the trace page, replay tests and the audit trail."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

from ..context import Context
from ..models import AiRun, AiStep
from . import provider

SECRET_KEYS = ("password", "secret", "token", "api_key", "authorization")


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: "[redacted]" if any(s in k.lower() for s in SECRET_KEYS) else redact(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value


class Trace:
    def __init__(
        self, ctx: Context, workflow: str, version: str, inputs: dict, subject: tuple[str, str] | None = None
    ):
        info = provider.describe()
        self.ctx, self.started = ctx, time.perf_counter()
        self.mark = self.started  # each step is timed from the end of the previous one
        self.run = AiRun(
            factory_id=ctx.factory_id,
            user_id=ctx.user.id,
            workflow=workflow,
            workflow_version=version,
            provider=info["provider"],
            model=info["model"],
            status="RUNNING",
            subject_type=subject[0] if subject else None,
            subject_id=subject[1] if subject else None,
            input=redact(inputs),
            correlation_id=ctx.correlation_id,
        )
        ctx.db.add(self.run)
        ctx.db.flush()
        self.position = 0

    def step(
        self,
        kind: str,
        name: str,
        inputs: dict,
        output: dict | None = None,
        *,
        error: str | None = None,
        latency_ms: int | None = None,
        reply: provider.Reply | None = None,
    ) -> None:
        self.position += 1
        now = time.perf_counter()
        if reply:
            latency_ms = reply.latency_ms
        elif latency_ms is None:
            latency_ms = round((now - self.mark) * 1000)
        self.mark = now
        tokens = (reply.prompt_tokens, reply.completion_tokens) if reply else (0, 0)
        self.run.prompt_tokens += tokens[0]
        self.run.completion_tokens += tokens[1]
        self.ctx.db.add(
            AiStep(
                run_id=self.run.id,
                position=self.position,
                kind=kind,
                name=name,
                input=redact(inputs),
                output=redact(output) if output is not None else None,
                error=error,
                latency_ms=latency_ms,
                prompt_tokens=tokens[0],
                completion_tokens=tokens[1],
            )
        )

    def finish(self, status: str, output: dict | None = None, error: str | None = None) -> AiRun:
        self.run.status, self.run.output, self.run.error = status, redact(output), error
        self.run.latency_ms = round((time.perf_counter() - self.started) * 1000)
        self.run.finished_at = datetime.now(UTC)
        self.ctx.audit(
            "ai_run.finished",
            "ai_run",
            self.run.id,
            workflow=self.run.workflow,
            status=status,
            model=self.run.model,
            provider=self.run.provider,
        )
        self.ctx.db.flush()
        return self.run
