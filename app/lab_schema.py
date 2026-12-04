"""Request types shared by the VoiceLab HTTP and MCP interfaces."""

from typing import Annotated, Literal

from pydantic import UUID4, BaseModel, Field, StringConstraints

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Duration = Annotated[float, Field(strict=True, ge=0.1, le=300)]
TakeLanguage = Literal["Japanese", "Chinese", "English"]
ProjectLanguage = Literal["Chinese", "English"]


class Take(BaseModel):
    character: str
    model: str
    language: TakeLanguage
    text: Text
    instruct: Text
    name: Text | None = None
    duration_seconds: Duration | None = None
    candidate_group_id: UUID4 | None = None


class Audition(BaseModel, extra="forbid"):
    name: Text
    text: Text
    instruct: Text


class Line(Audition):
    duration_seconds: Duration | None = None


class Script(BaseModel, extra="forbid"):
    title: Text | None = None
    auditions: list[Audition] = Field(default_factory=list)
    lines: list[Line] = Field(default_factory=list)


class BatchRequest(BaseModel):
    character: str
    model: str
    language: ProjectLanguage
    script: Script
    source_json: str | None = None
    reroll_audition: bool = False
