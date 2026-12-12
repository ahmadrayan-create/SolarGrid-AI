from typing import Dict, List, Optional
from pydantic import BaseModel, Field


class OptimizeRequest(BaseModel):
    season: str = Field(default="Summer", description="Summer, Spring, Monsoon, or Winter")
    temperature_c: float = Field(default=38.0, ge=5.0, le=55.0)
    cloud_cover_pct: float = Field(default=15.0, ge=0.0, le=100.0)
    humidity_pct: float = Field(default=35.0, ge=5.0, le=100.0)
    solar_multiplier: float = Field(default=1.0, ge=0.1, le=1.0)
    f1_outages: List[int] = Field(default=[14])
    f2_outages: List[int] = Field(default=[8, 15])
    unavailable_instructors: Dict[str, List[int]] = Field(default_factory=dict)
    generations: int = Field(default=110, ge=20, le=300)
    population_size: int = Field(default=44, ge=16, le=120)
    seed: int = Field(default=42)


class CrisisRequest(BaseModel):
    message: str = Field(..., min_length=3)
    season: str = Field(default="Summer")
    temperature_c: float = Field(default=38.0, ge=5.0, le=55.0)
    cloud_cover_pct: float = Field(default=15.0, ge=0.0, le=100.0)
    humidity_pct: float = Field(default=35.0, ge=5.0, le=100.0)
    f1_outages: List[int] = Field(default=[14])
    f2_outages: List[int] = Field(default=[8, 15])
    generations: int = Field(default=110, ge=20, le=300)
    seed: int = Field(default=42)


class ForecastRequest(BaseModel):
    season: str = Field(default="Summer")
    temperature_c: float = Field(default=38.0, ge=5.0, le=55.0)
    cloud_cover_pct: float = Field(default=15.0, ge=0.0, le=100.0)
    humidity_pct: float = Field(default=35.0, ge=5.0, le=100.0)
    solar_multiplier: float = Field(default=1.0, ge=0.1, le=1.0)
