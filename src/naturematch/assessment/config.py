"""Configuration for ranking visitor-facing places against station observations."""

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, FiniteFloat, model_validator

from naturematch.common.config import load_yaml

Metric = Literal["noise", "light", "occupancy", "temperature", "humidity"]


class Place(BaseModel):
    id: str = Field(min_length=1)
    station_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    demo: bool = False
    comparison_only: bool = False

    @model_validator(mode="after")
    def check_comparison_source(self) -> "Place":
        if self.comparison_only and not self.demo:
            raise ValueError("a comparison-only place must use simulated readings")
        return self


class Rule(BaseModel):
    weight: float = Field(gt=0, le=1)
    curve: tuple[FiniteFloat, FiniteFloat, FiniteFloat, FiniteFloat]

    @model_validator(mode="after")
    def check_curve(self) -> "Rule":
        low, preferred_low, preferred_high, high = self.curve
        if not low <= preferred_low <= preferred_high <= high or low == high:
            raise ValueError("curve must have four ordered bounds and a nonzero range")
        return self


class Profile(BaseModel):
    minimum_score: float = Field(ge=0, le=100)
    rules: dict[Metric, Rule] = Field(min_length=1)


class RecommendationConfig(BaseModel):
    places: list[Place]
    profiles: dict[str, Profile]

    @classmethod
    def load(cls, directory: Path) -> "RecommendationConfig":
        activities = load_yaml(directory / "activity_profiles.yaml")
        # Web and NFC share the activity IDs, including activities with weights only.
        profiles = {
            activity: profile
            for activity, profile in activities.items()
            if not isinstance(profile, dict) or set(profile) != {"weights", "prefers_busy"}
        }
        return cls.model_validate({
            **load_yaml(directory / "places.yaml"),
            "profiles": profiles,
        })

    @model_validator(mode="after")
    def check_places(self) -> "RecommendationConfig":
        if len({place.id for place in self.places}) != len(self.places):
            raise ValueError("place IDs must be unique")
        live = {place.station_id for place in self.places if not place.demo}
        demo = {place.station_id for place in self.places if place.demo}
        if live & demo:
            raise ValueError("live and demo station IDs must be distinct")
        return self
