"""Replaceable core interfaces (Protocols) and versioned data models for Fennec Harness."""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Callable, Dict, Iterator, List, Optional, Protocol, runtime_checkable


@dataclass(frozen=True)
class CapabilitySet:
    structured_output: bool = True
    tool_calling: bool = True
    streaming: bool = False
    parallel_calls: bool = False
    context_length: int = 32768
    caching: bool = False
    modalities: tuple[str, ...] = ("text",)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["modalities"] = list(self.modalities)
        return d


@dataclass
class UsageMetrics:
    input_tokens: int = 0
    output_tokens: int = 0
    calls: int = 0
    tool_calls: int = 0
    retries: int = 0
    wall_seconds: float = 0.0
    cost_usd: float = 0.0

    def add(self, other: "UsageMetrics") -> None:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.calls += other.calls
        self.tool_calls += other.tool_calls
        self.retries += other.retries
        self.wall_seconds += other.wall_seconds
        self.cost_usd += other.cost_usd

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ToolCall:
    name: str
    arguments: Dict[str, Any]
    call_id: str = ""


@dataclass
class ToolResult:
    call_id: str
    name: str
    ok: bool
    output: Any
    error: Optional[str] = None
    timed_out: bool = False
    malformed: bool = False
    latency_seconds: float = 0.0


@dataclass
class ModelRequest:
    model_id: str
    messages: List[Dict[str, Any]]
    tools: List[Dict[str, Any]] = field(default_factory=list)
    temperature: float = 0.0
    max_output_tokens: int = 1024
    reasoning_effort: Optional[str] = None
    structured_schema: Optional[Dict[str, Any]] = None
    timeout_seconds: float = 30.0
    seed: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ModelResponse:
    model_id: str
    text: str
    tool_calls: List[ToolCall] = field(default_factory=list)
    finish_reason: str = "stop"
    usage: UsageMetrics = field(default_factory=UsageMetrics)
    raw_provider: str = ""
    is_simulated: bool = False


@dataclass
class TaskCase:
    task_id: str
    family: str
    split: str
    title: str
    prompt: str
    verifier_type: str
    expected: Dict[str, Any]
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class VerificationResult:
    passed: bool
    score: float
    reason: str
    details: Dict[str, Any] = field(default_factory=dict)


@dataclass
class RolloutTrace:
    run_id: str
    task_id: str
    family: str
    split: str
    rollout_index: int
    harness_hash: str
    config_hash: str
    model_id: str
    provider: str
    passed: bool
    score: float
    first_attempt_passed: bool
    failure_category: Optional[str]
    final_output: str
    steps: List[Dict[str, Any]]
    usage: UsageMetrics
    is_functional_simulation: bool
    error: Optional[str] = None
    timestamp_utc: str = ""

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["usage"] = self.usage.to_dict()
        return d


# ---------------------------------------------------------------------------
# 15 Replaceable Core Interfaces (Section 4)
# ---------------------------------------------------------------------------


@runtime_checkable
class ModelProvider(Protocol):
    name: str
    metered: bool

    def capabilities(self) -> CapabilitySet: ...
    def estimate_max_cost_usd(self, request: ModelRequest) -> Optional[float]: ...
    def generate(self, request: ModelRequest, cancel_check: Optional[Callable[[], bool]] = None) -> ModelResponse: ...
    def stream(self, request: ModelRequest, cancel_check: Optional[Callable[[], bool]] = None) -> Iterator[str]: ...


@runtime_checkable
class PromptTemplate(Protocol):
    name: str
    def render(self, task: TaskCase, context: str, harness_cfg: Dict[str, Any]) -> List[Dict[str, Any]]: ...


@runtime_checkable
class ContextBuilder(Protocol):
    def build(self, task: TaskCase, retrieved: List[Dict[str, Any]], max_chars: int) -> str: ...


@runtime_checkable
class Retriever(Protocol):
    def retrieve(self, query: str, task: TaskCase, top_k: int) -> List[Dict[str, Any]]: ...


@runtime_checkable
class TaskMemory(Protocol):
    """Isolated per-task/session memory for the solver. Must NEVER contain SIM records."""
    def get(self, key: str, default: Any = None) -> Any: ...
    def put(self, key: str, value: Any) -> None: ...
    def snapshot(self) -> Dict[str, Any]: ...
    def clear(self) -> None: ...


@runtime_checkable
class Planner(Protocol):
    def plan(self, task: TaskCase, harness_cfg: Dict[str, Any]) -> List[Dict[str, Any]]: ...


@runtime_checkable
class Router(Protocol):
    def route(self, task: TaskCase, base_cfg: Dict[str, Any], family_overrides: Dict[str, Any]) -> Dict[str, Any]: ...


@runtime_checkable
class Tool(Protocol):
    name: str
    input_schema: Dict[str, Any]
    def execute(self, arguments: Dict[str, Any], workspace: Dict[str, Any]) -> ToolResult: ...


@runtime_checkable
class Executor(Protocol):
    def run_task(
        self,
        task: TaskCase,
        harness_cfg: Dict[str, Any],
        rollout_index: int,
        run_id: str,
        seed: int,
    ) -> RolloutTrace: ...


@runtime_checkable
class Verifier(Protocol):
    def verify(self, task: TaskCase, final_output: str, workspace: Dict[str, Any]) -> VerificationResult: ...


@runtime_checkable
class BenchmarkSuite(Protocol):
    name: str
    revision: str
    def load_tasks(self, split: str = "evolve") -> List[TaskCase]: ...


@runtime_checkable
class Optimizer(Protocol):
    def propose(self, parent_cfg: Dict[str, Any], failures: List[RolloutTrace], sim_records: List[Dict[str, Any]], round_num: int) -> List[Dict[str, Any]]: ...
    def select(self, parent_summary: Dict[str, Any], candidates: List[Dict[str, Any]], priority: str, sim_records: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]: ...


@runtime_checkable
class Storage(Protocol):
    def record_rollout(self, trace: RolloutTrace) -> None: ...
    def export_jsonl(self, table: str, output_path: str) -> int: ...


@runtime_checkable
class Telemetry(Protocol):
    def emit(self, event_type: str, payload: Dict[str, Any]) -> None: ...


@runtime_checkable
class Scheduler(Protocol):
    def acquire_lease(self, owner_id: str, ttl_seconds: int) -> bool: ...
    def enqueue(self, job_id: str, job_type: str, payload: Dict[str, Any]) -> bool: ...
    def next_job(self) -> Optional[Dict[str, Any]]: ...
