"""Site configuration. Unknown keys are rejected so a typo cannot silently do nothing."""

from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# ponytail: assumes a source checkout (editable install); pass config_dir otherwise.
ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = ROOT / "config" / "sites"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class Thresholds(Strict):
    rr_delta: float = Field(gt=0)
    rr_absolute: float = Field(gt=0)
    motion_ratio: float = Field(gt=0)
    spo2_low: float = Field(gt=0, le=100)
    temp_high_c: float = Field(ge=30, le=45)
    watch_at: int = Field(ge=1)
    escalate_at: int = Field(ge=1)

    @model_validator(mode="after")
    def bands_ordered(self):
        if self.watch_at >= self.escalate_at:
            raise ValueError("watch_at must be below escalate_at")
        return self


class Route(Strict):
    owner: str = Field(min_length=1)
    priority: Literal["routine", "urgent", "asap", "stat"]


class Routing(Strict):
    escalate: Route
    watch: Route
    comfort_care: Route
    data_quality: Route


class SiteConfig(Strict):
    site_id: str = Field(min_length=1)
    display_name: str = Field(min_length=1)
    timezone: str
    thresholds: Thresholds
    routing: Routing

    @field_validator("timezone")
    @classmethod
    def known_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (KeyError, ValueError) as error:
            raise ValueError(f"unknown timezone: {value!r}") from error
        return value


def load_site(site_id: str, config_dir: Path = CONFIG_DIR) -> SiteConfig:
    path = config_dir / f"{site_id}.yaml"
    config = SiteConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    if config.site_id != site_id:
        raise ValueError(f"{path.name} declares site_id {config.site_id!r}")
    return config
