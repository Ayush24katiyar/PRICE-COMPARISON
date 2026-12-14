from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class Location(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class Offer(BaseModel):
    platform: str
    title: str
    brand: str | None = None
    pack_size: str | None = None
    price: float
    mrp: float | None = None
    unit_price: str | None = None
    unit_price_value: float | None = None
    unit_basis: Literal["L", "kg", "pc"] | None = None
    image_url: str | None = None
    product_url: str
    in_stock: bool = True


class PlatformResult(BaseModel):
    platform: str
    display_name: str
    status: Literal["ok", "unavailable", "error", "timeout", "warming"]
    offers: list[Offer] = Field(default_factory=list)
    latency_ms: int
    error: str | None = None


class ProductGroup(BaseModel):
    key: str
    title: str
    pack_size: str | None = None
    unit_basis: Literal["L", "kg", "pc"] | None = None
    offers: list[Offer] = Field(default_factory=list)
    cheapest: Offer
    costliest: Offer
    spread: float
    platform_count: int
    saving_pct: float


class SearchResponse(BaseModel):
    query: str
    corrected_query: str
    location: Location
    results: list[PlatformResult] = Field(default_factory=list)
    cheapest: Offer | None = None
    groups: list[ProductGroup] = Field(default_factory=list)
    warming: list[str] = Field(default_factory=list)
    # True when the caller supplied neither coordinates nor a PIN, so the
    # documented example location was used.
    default_location_used: bool = False
    fetched_at: datetime
