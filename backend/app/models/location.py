from typing import Literal

from pydantic import BaseModel, Field

# A device id is an opaque, locally generated handle - never a user identity.
DEVICE_ID_PATTERN = r"^[A-Za-z0-9_-]+$"


class ResolvedLocation(BaseModel):
    """A user location resolved from a PIN code, coordinates or a search hit."""

    pincode: str | None = None
    lat: float
    lng: float
    area: str | None = None
    city: str | None = None
    state: str | None = None
    source: Literal["pincode", "coords", "search"]


class SaveLocationRequest(BaseModel):
    """What the picker sends when a location was actually used.

    Area, city and state are not accepted here: the server derives them from the
    PIN code so a client cannot label a coordinate with someone else's address.
    """

    device_id: str = Field(min_length=8, max_length=64, pattern=DEVICE_ID_PATTERN)
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    pincode: str | None = Field(default=None, pattern=r"^\d{6}$")
    label: str | None = Field(default=None, max_length=120)
    source: Literal["pincode", "coords"] = "coords"


class SavedLocation(BaseModel):
    """A stored location, safe to hand back to the device that saved it."""

    id: int
    device_id: str
    lat: float
    lng: float
    pincode: str | None = None
    label: str | None = None
    area: str | None = None
    city: str | None = None
    state: str | None = None
    source: str
    created_at: str
    last_used_at: str
    use_count: int
