from datetime import datetime
from enum import StrEnum
from pydantic import BaseModel, Field


class WorkItemType(StrEnum):
    BUG = "Bug"
    USER_STORY = "User Story"
    TASK = "Task"
    FEATURE = "Feature"
    EPIC = "Epic"


class WorkItemComment(BaseModel):
    id: int
    author: str
    text: str
    created_at: datetime


class WorkItem(BaseModel):
    id: int
    title: str
    type: WorkItemType
    state: str
    description: str = ""
    acceptance_criteria: str = ""
    priority: int = 2
    area_path: str = ""
    iteration_path: str = ""
    assigned_to: str = ""
    tags: list[str] = Field(default_factory=list)
    comments: list[WorkItemComment] = Field(default_factory=list)
    related_items: list[int] = Field(default_factory=list)

    # Extracted by Summary Agent
    true_intent: str = ""
    business_context: str = ""
    functional_areas: list[str] = Field(default_factory=list)
    affected_objects: list[str] = Field(default_factory=list)

    @property
    def full_text(self) -> str:
        parts = [f"# {self.title}", f"**Type:** {self.type}", f"**State:** {self.state}"]
        if self.description:
            parts += ["", "## Description", self.description]
        if self.acceptance_criteria:
            parts += ["", "## Acceptance Criteria", self.acceptance_criteria]
        if self.tags:
            parts.append(f"**Tags:** {', '.join(self.tags)}")
        if self.comments:
            parts += ["", "## Comments"]
            for c in self.comments:
                parts.append(f"- **{c.author}:** {c.text}")
        return "\n".join(parts)
