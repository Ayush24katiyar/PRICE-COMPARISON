from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response

from app.models.location import (
    DEVICE_ID_PATTERN,
    ResolvedLocation,
    SaveLocationRequest,
    SavedLocation,
)
from app.repositories.locations import LocationRepository
from app.services.location import (
    LocationError,
    LocationLookupError,
    LocationNotFound,
    resolve_pincode,
    search_places,
)

router = APIRouter(prefix="/api/v1/location", tags=["location"])

repository = LocationRepository()

PINCODE_PATTERN = r"^\d{6}$"

DeviceId = Annotated[
    str,
    Query(min_length=8, max_length=64, pattern=DEVICE_ID_PATTERN),
]


@router.get("/resolve", response_model=ResolvedLocation)
async def resolve(
    pincode: Annotated[
        str,
        Query(pattern=PINCODE_PATTERN, description="6 digit Indian PIN code"),
    ],
) -> ResolvedLocation:
    try:
        return await resolve_pincode(pincode)
    except LocationNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except LocationLookupError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/search", response_model=list[ResolvedLocation])
async def search_locations(
    q: Annotated[str, Query(min_length=2, max_length=120)],
    limit: Annotated[int, Query(ge=1, le=10)] = 5,
) -> list[ResolvedLocation]:
    try:
        return await search_places(q, limit)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except LocationLookupError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


async def _address_for(pincode: str | None) -> ResolvedLocation | None:
    """Best-effort address enrichment; a failed lookup must not lose the row."""
    if pincode is None:
        return None
    try:
        return await resolve_pincode(pincode)
    except (LocationError, ValueError):
        return None


@router.post("/save", response_model=SavedLocation)
async def save_location(payload: SaveLocationRequest) -> SavedLocation:
    resolved = await _address_for(payload.pincode)
    row = await repository.upsert(
        device_id=payload.device_id,
        lat=payload.lat,
        lng=payload.lng,
        pincode=payload.pincode,
        label=payload.label,
        area=resolved.area if resolved else None,
        city=resolved.city if resolved else None,
        state=resolved.state if resolved else None,
        source=payload.source,
    )
    return SavedLocation(**row)


@router.get("/recent", response_model=list[SavedLocation])
async def recent_locations(
    device_id: DeviceId,
    limit: Annotated[int, Query(ge=1, le=50)] = 5,
) -> list[SavedLocation]:
    rows = await repository.recent(device_id, limit)
    return [SavedLocation(**row) for row in rows]


@router.delete("/{location_id}", status_code=204)
async def delete_location(location_id: int, device_id: DeviceId) -> Response:
    deleted = await repository.delete(device_id, location_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="saved location not found")
    return Response(status_code=204)
