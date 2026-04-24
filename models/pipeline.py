from datetime import datetime
from enum import StrEnum
from typing import Any
from pydantic import BaseModel, Field


class PipelineStage(StrEnum):
    INIT = "init"
    SUMMARY = "summary"
    ARCHITECT = "architect"
    AWAITING_APPROVAL = "awaiting_approval"
    DEVELOP = "develop"
    COMPILE = "compile"
    DEPLOY = "deploy"
    TEST = "test"
    COMPLETE = "complete"
    FAILED = "failed"


class CompileError(BaseModel):
    file: str
    line: int
    column: int
    code: str
    message: str


class CompileResult(BaseModel):
    success: bool
    attempt: int
    errors: list[CompileError] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    duration_seconds: float = 0.0
    raw_output: str = ""


class TestStep(BaseModel):
    description: str
    action: str
    expected: str
    actual: str = ""
    passed: bool = False
    screenshot_path: str = ""
    error: str = ""


class TestResult(BaseModel):
    scenario: str
    passed: bool
    attempt: int
    steps: list[TestStep] = Field(default_factory=list)
    bug_description: str = ""
    logs: list[str] = Field(default_factory=list)


class AgentResult(BaseModel):
    agent: str
    stage: PipelineStage
    success: bool
    output: Any = None
    error: str = ""
    duration_seconds: float = 0.0
    tokens_used: int = 0
    started_at: datetime = Field(default_factory=datetime.utcnow)
    finished_at: datetime | None = None


class PipelineState(BaseModel):
    work_item_id: int
    stage: PipelineStage = PipelineStage.INIT
    started_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)
    agent_results: list[AgentResult] = Field(default_factory=list)
    compile_history: list[CompileResult] = Field(default_factory=list)
    test_results: list[TestResult] = Field(default_factory=list)
    artifacts: dict[str, str] = Field(default_factory=dict)

    def advance(self, stage: PipelineStage) -> None:
        self.stage = stage
        self.updated_at = datetime.utcnow()

    def record_agent(self, result: AgentResult) -> None:
        self.agent_results.append(result)
        self.updated_at = datetime.utcnow()

    @property
    def last_compile(self) -> CompileResult | None:
        return self.compile_history[-1] if self.compile_history else None

    @property
    def all_tests_passed(self) -> bool:
        return bool(self.test_results) and all(r.passed for r in self.test_results)
