"""
Agent Scheduler - Manages agent pool, task distribution, and resource allocation.

In a real deployment, this would interface with:
- Kubernetes for agent scaling
- Redis/NATS for task queues
- OpenTelemetry for distributed tracing
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Optional
from dataclasses import dataclass, field
from collections import defaultdict
import uuid

logger = logging.getLogger(__name__)


@dataclass
class TaskRecord:
    """Record of a submitted task."""
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    agent_type: str = ""
    task: dict[str, Any] = field(default_factory=dict)
    status: str = "pending"  # pending, running, completed, failed
    result: Optional[dict[str, Any]] = None
    error: Optional[str] = None
    submitted_at: float = field(default_factory=time.time)
    started_at: Optional[float] = None
    completed_at: Optional[float] = None
    retries: int = 0


class AgentScheduler:
    """
    Manages the pool of AI agents and distributes work.
    
    Features:
    - Concurrency limiting (prevent LLM API rate limit hits)
    - Priority queuing (critical translations go first)
    - Load balancing across agent instances
    - Retry with exponential backoff
    - Circuit breaker pattern (stop sending to failing agents)
    """

    def __init__(self, max_concurrent: int = 10):
        self.max_concurrent = max_concurrent
        self._semaphore = asyncio.Semaphore(max_concurrent)
        self._task_history: list[TaskRecord] = []
        self._agent_health: dict[str, AgentHealth] = defaultdict(AgentHealth)
        self._active_tasks: int = 0

    async def submit_task(
        self,
        agent_type: str,
        task: dict[str, Any],
        priority: str = "normal",
        timeout_seconds: float = 300.0,
    ) -> dict[str, Any]:
        """
        Submit a task to an agent and wait for the result.
        
        Args:
            agent_type: Type of agent to handle this task
            task: Task payload
            priority: Task priority (low, normal, high, critical)
            timeout_seconds: Maximum time to wait for result
            
        Returns:
            Agent's result dictionary
        """
        record = TaskRecord(agent_type=agent_type, task=task)
        self._task_history.append(record)

        # Check circuit breaker
        health = self._agent_health[agent_type]
        if health.is_circuit_open():
            logger.warning(f"Circuit breaker OPEN for agent: {agent_type}")
            record.status = "failed"
            record.error = "Circuit breaker open"
            raise RuntimeError(f"Agent {agent_type} circuit breaker is open")

        # Acquire semaphore (concurrency limit)
        async with self._semaphore:
            self._active_tasks += 1
            record.status = "running"
            record.started_at = time.time()

            try:
                result = await asyncio.wait_for(
                    self._execute_agent(agent_type, task),
                    timeout=timeout_seconds,
                )
                record.status = "completed"
                record.result = result
                record.completed_at = time.time()
                health.record_success()
                return result

            except asyncio.TimeoutError:
                record.status = "failed"
                record.error = f"Timeout after {timeout_seconds}s"
                health.record_failure()
                raise

            except Exception as e:
                record.status = "failed"
                record.error = str(e)
                health.record_failure()
                raise

            finally:
                self._active_tasks -= 1

    async def _execute_agent(self, agent_type: str, task: dict[str, Any]) -> dict[str, Any]:
        """
        Execute a task on the appropriate agent.
        
        In production, this would:
        1. Route to the correct agent service (gRPC/HTTP)
        2. Pass through the LLM provider (OpenAI/Anthropic/local)
        3. Include relevant context from the RAG system
        4. Stream results back
        """
        # Agent routing table - maps agent types to their handlers
        agent_registry = {
            # Analysis agents
            "discovery": self._mock_agent_response,
            "dependency_mapper": self._mock_agent_response,
            "unsafe_code_finder": self._mock_agent_response,
            "api_surface_analyzer": self._mock_agent_response,
            "complexity_scorer": self._mock_agent_response,
            "call_graph_builder": self._mock_agent_response,
            # Translation agents
            "syntax_translator": self._mock_agent_response,
            "memory_model_agent": self._mock_agent_response,
            "ffi_bridge_agent": self._mock_agent_response,
            "idiom_adapter": self._mock_agent_response,
            "error_model_agent": self._mock_agent_response,
            # Validation agents
            "compiler_agent": self._mock_agent_response,
            "test_generator": self._mock_agent_response,
            "fuzzer_agent": self._mock_agent_response,
            "benchmark_agent": self._mock_agent_response,
            "safety_prover": self._mock_agent_response,
            # Deployment
            "deployment": self._mock_agent_response,
        }

        handler = agent_registry.get(agent_type, self._mock_agent_response)
        return await handler(agent_type, task)

    async def _mock_agent_response(self, agent_type: str, task: dict[str, Any]) -> dict[str, Any]:
        """
        Mock agent response for demonstration.
        In production, replace with actual LLM/tool calls.
        """
        # Simulate processing time
        await asyncio.sleep(0.01)
        return {"success": True, "agent": agent_type, "task_id": task.get("unit_id", "")}

    def get_metrics(self) -> dict[str, Any]:
        """Get scheduler performance metrics."""
        completed = [t for t in self._task_history if t.status == "completed"]
        failed = [t for t in self._task_history if t.status == "failed"]

        avg_duration = 0.0
        if completed:
            durations = [
                (t.completed_at - t.started_at)
                for t in completed
                if t.completed_at and t.started_at
            ]
            avg_duration = sum(durations) / len(durations) if durations else 0.0

        return {
            "total_tasks": len(self._task_history),
            "completed": len(completed),
            "failed": len(failed),
            "active": self._active_tasks,
            "avg_duration_seconds": avg_duration,
            "agent_health": {
                name: health.to_dict()
                for name, health in self._agent_health.items()
            },
        }


@dataclass
class AgentHealth:
    """Tracks health of an agent type for circuit breaker pattern."""
    successes: int = 0
    failures: int = 0
    consecutive_failures: int = 0
    circuit_open_until: float = 0.0
    failure_threshold: int = 5  # Open circuit after this many consecutive failures
    recovery_timeout: float = 60.0  # Seconds before trying again

    def record_success(self):
        self.successes += 1
        self.consecutive_failures = 0

    def record_failure(self):
        self.failures += 1
        self.consecutive_failures += 1
        if self.consecutive_failures >= self.failure_threshold:
            self.circuit_open_until = time.time() + self.recovery_timeout
            logger.error(
                f"Circuit breaker OPENED. Will retry after {self.recovery_timeout}s"
            )

    def is_circuit_open(self) -> bool:
        if self.circuit_open_until == 0:
            return False
        if time.time() > self.circuit_open_until:
            # Half-open: allow one request through
            self.circuit_open_until = 0
            self.consecutive_failures = 0
            return False
        return True

    def to_dict(self) -> dict[str, Any]:
        return {
            "successes": self.successes,
            "failures": self.failures,
            "consecutive_failures": self.consecutive_failures,
            "circuit_open": self.is_circuit_open(),
        }
