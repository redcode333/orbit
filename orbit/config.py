import tomllib
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field


class ModelLimits(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    at_once: int = Field(default=2, ge=1)
    per_minute: int = Field(default=10, ge=1)


class VisitorLimits(BaseModel):
    """What somebody without the owner key may do on a public address."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    jobs_per_day_each: int = Field(default=3, ge=0)
    # A visitor who clears their cookie is still counted by address.
    jobs_per_day_per_address: int = Field(default=9, ge=0)
    jobs_per_day_total: int = Field(default=15, ge=0)
    at_once_each: int = Field(default=1, ge=1)
    request_characters: int = Field(default=2000, ge=1, le=8000)


class WebLimits(BaseModel):
    """For everyone who calls, owner included."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    body_bytes: int = Field(default=32_000, ge=1000)
    requests_per_minute: int = Field(default=120, ge=1)
    logins_per_minute: int = Field(default=5, ge=1)
    streams_per_address: int = Field(default=8, ge=1)


class Hosted(BaseModel):
    """Kept smaller than on a laptop, because spares that wait are billed."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    copies_overall: int = Field(default=12, ge=1)
    spare_copies: int = Field(default=0, ge=0)


class Limits(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    max_running_helpers: int = Field(default=6, ge=1)
    max_running_per_job: int = Field(default=3, ge=1)
    seconds_per_task: float = Field(default=300, gt=0)
    seconds_per_coordinator_call: float = Field(default=120, gt=0)
    steps_per_task: int = Field(default=40, ge=1)
    rounds_per_job: int = Field(default=6, ge=1)
    # How long others of its kind are waited for once one has succeeded.
    straggler_seconds: float = Field(default=240, gt=0)
    copies_overall: int = Field(default=9, ge=1)
    copies_per_job: int = Field(default=3, ge=1)
    spare_copies: int = Field(default=3, ge=0)
    spare_idle_seconds: float = Field(default=600, gt=0)
    # Model calls pause for the day once they have cost this much at list price.
    daily_usd: float = Field(default=2.0, ge=0)
    job_token_limit: int = Field(default=200_000, ge=1)
    # Which company to think with: gemini, anthropic, openrouter or openai. Empty takes what is
    # connected. The connector is "provider/connection_id", for one the gateway does not list.
    brain_company: str = ""
    brain_connector: str = ""
    models: dict[str, ModelLimits] = Field(default_factory=dict[str, ModelLimits])
    visitors: VisitorLimits = Field(default_factory=VisitorLimits)
    web: WebLimits = Field(default_factory=WebLimits)
    hosted: Hosted = Field(default_factory=Hosted)


def load_limits(path: Path) -> Limits:
    with path.open("rb") as file:
        return Limits.model_validate(tomllib.load(file))
