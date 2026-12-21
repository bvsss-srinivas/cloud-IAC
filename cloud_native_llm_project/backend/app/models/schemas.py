from typing import Literal, Optional
from pydantic import BaseModel, Field


DeployTarget = Literal["local-k8s", "aws-terraform", "generate-only"]


class PipelineRequest(BaseModel):
    repository_url: Optional[str] = None
    deploy_target: DeployTarget = "local-k8s"
    apply_changes: bool = False
    run_security: bool = True
    run_benchmark: bool = True
    llm_enabled: bool = True


class RunSummary(BaseModel):
    run_id: str
    status: str
    stage: str
    repository_name: str = ""
    deploy_target: str = ""
    started_at: str
    finished_at: Optional[str] = None
    error: Optional[str] = None
    llm_mode: str = ""
    artifacts: list[str] = Field(default_factory=list)
    checks: list[dict] = Field(default_factory=list)
    metrics: dict = Field(default_factory=dict)
    llm_metrics: dict = Field(default_factory=dict)
    improvements: list[dict] = Field(default_factory=list)
    analysis: dict = Field(default_factory=dict)
    deployment: dict = Field(default_factory=dict)
