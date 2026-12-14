"""Bounded, non-starving concurrent request scheduler coordinated by service policies."""

from __future__ import annotations

import heapq
import sys
import threading
from collections import deque
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from typing import cast

from rivretrieve._internal.quota import (
    CumulativeWaitBudget,
    LeaseGrant,
    QuotaCoordinator,
    QuotaRefused,
    WaitDecisionKind,
    WaitDirective,
    use_pregranted_lease,
)
from rivretrieve._internal.request_policy import EffectiveServicePolicy, resolve_operation_quota_wait_limit
from rivretrieve._internal.transport import Clock, Sleeper, _SystemClock


@dataclass(frozen=True, slots=True)
class ScheduledTask[T]:
    """One unit of publisher acquisition work queued for bounded concurrent scheduling."""

    task_id: str
    service_id: str
    order_key: tuple[int, ...]
    run: Callable[[], T]
    account_key: str | None = None


@dataclass(frozen=True, slots=True)
class TaskOutcome[T]:
    """Completed, errored, or quota-refused outcome for one scheduled task."""

    task_id: str
    service_id: str
    order_key: tuple[int, ...]
    value: T | None = None
    error: BaseException | None = None
    quota_refused: QuotaRefused | None = None


class _WorkerPool:
    """Bounded worker pool that reports blocked thread creation without queuing lost work."""

    def __init__(self, *, max_workers: int, thread_name_prefix: str) -> None:
        self._max_workers = max(1, max_workers)
        self._thread_name_prefix = thread_name_prefix
        self._cond = threading.Condition()
        self._queue: deque[Callable[[], None]] = deque()
        self._threads: list[threading.Thread] = []
        self._running_workers = 0
        self._closed = False
        self._thread_creation_blocked = False

    @property
    def worker_count(self) -> int:
        with self._cond:
            return len(self._threads)

    def _worker_loop(self) -> None:
        while True:
            with self._cond:
                while not self._queue and not self._closed:
                    self._cond.wait()
                if self._closed:
                    return
                work = self._queue.popleft()
                self._running_workers += 1
            try:
                work()
            finally:
                with self._cond:
                    self._running_workers -= 1

    def try_dispatch(self, work: Callable[[], None]) -> bool:
        """Queue ``work`` for a worker, or return ``False`` if thread creation is unavailable."""
        with self._cond:
            if self._closed:
                raise RuntimeError("cannot dispatch work after shutdown")
            if self._thread_creation_blocked:
                if not self._threads:
                    return False
                self._queue.append(work)
                self._cond.notify()
                return True
            need_worker = len(self._threads) < self._max_workers and (self._running_workers + len(self._queue)) >= len(
                self._threads
            )
            if not need_worker:
                self._queue.append(work)
                self._cond.notify()
                return True
            thread_name = f"{self._thread_name_prefix}_{len(self._threads)}"

        thread = threading.Thread(target=self._worker_loop, name=thread_name, daemon=True)
        try:
            thread.start()
        except RuntimeError:
            if sys.is_finalizing():
                raise
            with self._cond:
                self._thread_creation_blocked = True
            return False

        with self._cond:
            if self._closed:
                self._threads.append(thread)
                self._cond.notify_all()
                raise RuntimeError("cannot dispatch work after shutdown")
            self._threads.append(thread)
            self._queue.append(work)
            self._cond.notify()
            return True

    def shutdown(self) -> None:
        with self._cond:
            self._closed = True
            self._queue.clear()
            self._cond.notify_all()
            threads = list(self._threads)
        for thread in threads:
            thread.join()


class RequestScheduler:
    """Non-starving bounded concurrent scheduler across publisher services.

    Tasks are checked against per-service ``max_in_flight`` limits and process-local
    quotas before entering the shared worker pool. Quota-deferred tasks yield cleanly
    on a wakeup heap so ready work for unrelated services never stalls behind throttled
    services or occupies worker threads while waiting. When the runtime refuses to
    start worker threads, tasks run sequentially on the calling thread while keeping
    the same scheduling, quota, and outcome guarantees.
    """

    def __init__(
        self,
        *,
        service_policies: Mapping[str, EffectiveServicePolicy],
        default_policy: EffectiveServicePolicy,
        coordinator: QuotaCoordinator | None,
        wait_budget: CumulativeWaitBudget | None,
        clock: Clock | None = None,
        sleeper: Sleeper | None = None,
        cancel_event: threading.Event | None = None,
        max_pending_results: int | None = None,
    ) -> None:
        self._service_policies = dict(service_policies)
        self._default_policy = default_policy
        self._coordinator = coordinator
        self._clock: Clock = _SystemClock() if clock is None else clock
        self._sleeper = sleeper
        self._cancel_event = cancel_event if cancel_event is not None else threading.Event()
        active_policies = (*self._service_policies.values(), self._default_policy)
        if wait_budget is None and coordinator is not None:
            default_wait_limit = resolve_operation_quota_wait_limit(active_policies)
            self._wait_budget: CumulativeWaitBudget | None = CumulativeWaitBudget(
                limit_seconds=default_wait_limit,
                clock=self._clock,
            )
        else:
            self._wait_budget = wait_budget
        self._pool_size = min(64, max(1, sum(policy.max_in_flight for policy in active_policies)))
        self._max_pending = (
            max_pending_results
            if max_pending_results is not None
            else max((policy.max_pending_results for policy in active_policies), default=8)
        )
        self._cond = threading.Condition()
        self._ready: deque[ScheduledTask[object]] = deque()
        self._deferred: list[tuple[float, int, str, ScheduledTask[object]]] = []
        self._seq = 0
        self._active_quota_waits = 0
        self._active_tasks: dict[object, tuple[ScheduledTask[object], LeaseGrant | None]] = {}
        self._completed: deque[TaskOutcome[object]] = deque()
        self._local_in_flight: dict[str, int] = {}

    def _policy_for(self, service_id: str) -> EffectiveServicePolicy:
        return self._service_policies.get(service_id, self._default_policy)

    def submit[T](self, task: ScheduledTask[T]) -> None:
        """Queue an additional task (such as a subdivided child request) into the active schedule."""
        with self._cond:
            self._ready.append(cast("ScheduledTask[object]", task))
            self._cond.notify_all()

    def _end_all_quota_waits(self, now: float) -> None:
        if self._wait_budget is None:
            self._active_quota_waits = 0
            return
        while self._active_quota_waits > 0:
            self._wait_budget.end_wait(now)
            self._active_quota_waits -= 1

    def _record_deferred(
        self,
        task: ScheduledTask[object],
        *,
        delay_seconds: float,
        wait_kind: str,
        now: float,
    ) -> None:
        self._seq += 1
        wake_at = now + max(0.0, delay_seconds)
        if wait_kind == WaitDecisionKind.QUOTA and self._wait_budget is not None:
            if self._active_quota_waits == 0:
                self._wait_budget.begin_wait(now)
            self._active_quota_waits += 1
        heapq.heappush(self._deferred, (wake_at, self._seq, wait_kind, task))

    def _wake_due_deferred(self, now: float) -> None:
        while self._deferred and self._deferred[0][0] <= now + 1e-12:
            _, _, wait_kind, task = heapq.heappop(self._deferred)
            if wait_kind == WaitDecisionKind.QUOTA and self._wait_budget is not None and self._active_quota_waits > 0:
                self._active_quota_waits -= 1
                if self._active_quota_waits == 0:
                    self._wait_budget.end_wait(now)
            self._ready.append(task)

    def _execute_task(
        self,
        task: ScheduledTask[object],
        grant: LeaseGrant | None,
        policy: EffectiveServicePolicy,
    ) -> object:
        if self._cancel_event.is_set():
            raise KeyboardInterrupt
        if grant is not None and self._coordinator is not None:
            with use_pregranted_lease(grant, coordinator=self._coordinator) as holder:
                try:
                    return task.run()
                finally:
                    if not holder.consumed:
                        with suppress(Exception):
                            self._coordinator.record_attempt_completed(
                                grant,
                                status_code=None,
                                policy=policy,
                                now=self._clock.monotonic(),
                            )
                        self._coordinator.release(grant)
        return task.run()

    def _finish_task(
        self,
        *,
        dispatch_id: object | None,
        task: ScheduledTask[object],
        value: object,
        error: BaseException | None,
    ) -> None:
        with self._cond:
            if dispatch_id is not None:
                self._active_tasks.pop(dispatch_id, None)
            if self._coordinator is None:
                cur = self._local_in_flight.get(task.service_id, 0)
                if cur > 0:
                    self._local_in_flight[task.service_id] = cur - 1
            self._completed.append(
                TaskOutcome(
                    task_id=task.task_id,
                    service_id=task.service_id,
                    order_key=task.order_key,
                    value=value,
                    error=error,
                )
            )
            self._cond.notify_all()

    def _run_dispatched(
        self,
        dispatch_id: object | None,
        task: ScheduledTask[object],
        grant: LeaseGrant | None,
        policy: EffectiveServicePolicy,
    ) -> BaseException | None:
        val: object = None
        err: BaseException | None = None
        try:
            val = self._execute_task(task, grant, policy)
        except BaseException as exc:
            err = exc
        self._finish_task(dispatch_id=dispatch_id, task=task, value=val, error=err)
        return err

    def iter_completed[T](self, tasks: Sequence[ScheduledTask[T]]) -> Iterator[TaskOutcome[T]]:
        """Execute ``tasks`` under policy limits, yielding outcomes as they finish.

        Yielded consumers may call ``submit(...)`` to enqueue response-driven child
        tasks before asking for the next outcome. Completed-but-unconsumed results are
        capped by ``max_pending_results``.
        """
        for task in tasks:
            self._ready.append(cast("ScheduledTask[object]", task))

        pool = _WorkerPool(max_workers=self._pool_size, thread_name_prefix="rivretrieve-sched")
        effective_pool_size = self._pool_size
        interrupted = False
        try:
            while True:
                if self._cancel_event.is_set():
                    interrupted = True
                    break

                now = self._clock.monotonic()
                with self._cond:
                    self._wake_due_deferred(now)
                    pass_count = len(self._ready)

                # Dispatch ready work across all services without starving later ready services.
                deferred_local: list[ScheduledTask[object]] = []
                inline_mode = effective_pool_size == 0
                for _ in range(pass_count):
                    if self._cancel_event.is_set():
                        break
                    with self._cond:
                        if not self._ready:
                            break
                        if len(self._active_tasks) + len(self._completed) >= self._max_pending:
                            break
                        if not inline_mode and len(self._active_tasks) >= effective_pool_size:
                            break
                        task = self._ready.popleft()

                    policy = self._policy_for(task.service_id)
                    if self._coordinator is not None:
                        budget = self._wait_budget
                        assert budget is not None
                        decision = self._coordinator.try_acquire(
                            policy,
                            budget=budget,
                            account_key=task.account_key,
                            now=now,
                        )
                        if isinstance(decision, QuotaRefused):
                            with self._cond:
                                self._completed.append(
                                    TaskOutcome(
                                        task_id=task.task_id,
                                        service_id=task.service_id,
                                        order_key=task.order_key,
                                        quota_refused=decision,
                                    )
                                )
                            continue
                        if isinstance(decision, WaitDirective):
                            with self._cond:
                                self._record_deferred(
                                    task,
                                    delay_seconds=decision.delay_seconds,
                                    wait_kind=decision.kind,
                                    now=now,
                                )
                            if decision.kind == WaitDecisionKind.QUOTA and decision.diagnostics is not None:
                                budget.notify_quota_wait(
                                    decision.diagnostics,
                                    delay_seconds=decision.delay_seconds,
                                    now=now,
                                )
                            continue
                        grant: LeaseGrant | None = decision
                    else:
                        in_flight = self._local_in_flight.get(task.service_id, 0)
                        if in_flight >= policy.max_in_flight:
                            deferred_local.append(task)
                            continue
                        self._local_in_flight[task.service_id] = in_flight + 1
                        grant = None

                    if inline_mode:
                        err = self._run_dispatched(None, task, grant, policy)
                        if isinstance(err, KeyboardInterrupt):
                            interrupted = True
                        break

                    dispatch_id = object()
                    with self._cond:
                        self._active_tasks[dispatch_id] = (task, grant)

                    def _work(
                        did: object = dispatch_id,
                        bound_task: ScheduledTask[object] = task,
                        bound_grant: LeaseGrant | None = grant,
                        bound_policy: EffectiveServicePolicy = policy,
                    ) -> None:
                        self._run_dispatched(did, bound_task, bound_grant, bound_policy)

                    if not pool.try_dispatch(_work):
                        with self._cond:
                            self._active_tasks.pop(dispatch_id, None)
                        effective_pool_size = pool.worker_count
                        err = self._run_dispatched(None, task, grant, policy)
                        if isinstance(err, KeyboardInterrupt):
                            interrupted = True
                        break

                if deferred_local:
                    with self._cond:
                        self._ready.extend(deferred_local)

                if interrupted:
                    break

                # Yield one ready completion at a time so backpressure stays responsive.
                outcome_to_yield: TaskOutcome[object] | None = None
                with self._cond:
                    if self._completed:
                        outcome_to_yield = self._completed.popleft()
                if outcome_to_yield is not None:
                    if isinstance(outcome_to_yield.error, KeyboardInterrupt):
                        interrupted = True
                        break
                    yield cast("TaskOutcome[T]", outcome_to_yield)
                    continue

                with self._cond:
                    done_all = not self._ready and not self._deferred and not self._active_tasks and not self._completed
                    if done_all:
                        break
                    has_active = bool(self._active_tasks)
                    next_wake = self._deferred[0][0] if self._deferred else None

                now = self._clock.monotonic()
                if next_wake is not None and not has_active and self._sleeper is not None and next_wake > now:
                    if self._cancel_event.is_set():
                        interrupted = True
                        break
                    self._sleeper(next_wake - now)
                    continue

                timeout = 0.05
                if next_wake is not None:
                    timeout = max(0.0, min(next_wake - now, 0.05 if has_active else 0.25))
                with self._cond:
                    if not self._completed and not self._cancel_event.is_set():
                        self._cond.wait(timeout=timeout)

            if interrupted:
                raise KeyboardInterrupt
        except BaseException:
            self._cancel_event.set()
            raise
        finally:
            self._end_all_quota_waits(self._clock.monotonic())
            if self._coordinator is not None:
                with self._cond:
                    remaining_grants = [grant for _, grant in self._active_tasks.values() if grant is not None]
                # Wait for in-flight workers to observe cancellation and unwind cleanly.
                pool.shutdown()
                for grant in remaining_grants:
                    with suppress(Exception):
                        self._coordinator.release(grant)
            else:
                pool.shutdown()
            with self._cond:
                self._ready.clear()
                self._deferred.clear()
                self._active_tasks.clear()
                self._completed.clear()
                self._local_in_flight.clear()

    def run[T](self, tasks: Sequence[ScheduledTask[T]]) -> tuple[TaskOutcome[T], ...]:
        """Execute all ``tasks`` and return outcomes sorted deterministically by ``order_key``."""
        collected = list(self.iter_completed(tasks))
        collected.sort(key=lambda item: item.order_key)
        return tuple(collected)
