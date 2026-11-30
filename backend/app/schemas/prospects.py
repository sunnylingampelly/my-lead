"""Prospecting request bodies."""
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class Location(BaseModel):
    city: str | None = Field(default=None, max_length=100)
    country: Literal["IN", "AE", "US"] = "IN"


class Criteria(BaseModel):
    keywords: list[str] = Field(min_length=1, max_length=10)
    locations: list[Location] = Field(min_length=1, max_length=10)
    size: Literal["1-10", "11-50", "51-200", "201-1000", "1000+"] | None = None
    titles: list[str] = Field(default_factory=list, max_length=20)
    hiring: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("keywords", "titles", "hiring")
    @classmethod
    def _clean(cls, v: list[str]) -> list[str]:
        out = []
        for s in v:
            s = " ".join(str(s).split())[:80]
            if s and s.lower() not in (x.lower() for x in out):
                out.append(s)
        return out


class SearchCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    criteria: Criteria
    source: Literal["auto", "osm", "dataforseo"] = "auto"
    max_per_run: int = Field(default=50, ge=1, le=200)
    schedule: Literal["manual", "daily", "weekly"] = "manual"
    auto_verify: bool = True
    run_now: bool = True


class SearchUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    criteria: Criteria | None = None
    source: Literal["auto", "osm", "dataforseo"] | None = None
    max_per_run: int | None = Field(default=None, ge=1, le=200)
    schedule: Literal["manual", "daily", "weekly"] | None = None
    auto_verify: bool | None = None
    status: Literal["active", "paused"] | None = None


class ExclusionCreate(BaseModel):
    value: str = Field(min_length=3, max_length=254)
    reason: str | None = Field(default=None, max_length=200)


class ExcludeCompany(BaseModel):
    reason: str | None = Field(default=None, max_length=200)
