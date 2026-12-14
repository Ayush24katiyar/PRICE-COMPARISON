from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import ValidationError

from app.core.config import get_settings
from app.models.search import Location, SearchResponse
from app.services import orchestrator
from app.services.grouping import group_offers
from app.services.location import (
    LocationLookupError,
    LocationNotFound,
    coords_from,
)

router = APIRouter(tags=["search"])


@router.get("/search", response_model=SearchResponse)
async def search(
    request: Request,
    q: Annotated[str, Query(min_length=1, max_length=80)],
    lat: float | None = None,
    lng: float | None = None,
    pincode: Annotated[str | None, Query(pattern=r"^\d{6}$")] = None,
) -> SearchResponse:
    settings = get_settings()
    try:
        resolved_lat, resolved_lng = await coords_from(
            pincode,
            lat,
            lng,
            settings.default_lat,
            settings.default_lng,
        )
    except LocationNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except LocationLookupError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except ValueError as exc:
        # coords_from rejects a lone lat or lng; silently filling the other
        # half from the defaults would shop the wrong store.
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    try:
        location = Location(lat=resolved_lat, lng=resolved_lng)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    # The resolved coords fall back to the settings defaults in exactly the
    # case where the caller supplied neither a PIN nor coordinates.
    default_location_used = pincode is None and lat is None
    cache = getattr(request.app.state, "cache", None)
    readiness = getattr(request.app.state, "readiness", None)
    skip_providers = set(readiness.pending) if readiness is not None else None
    cold_providers = set(readiness.failed) if readiness is not None else None
    response = await orchestrator.search(
        q,
        location,
        cache=cache,
        skip_providers=skip_providers,
        cold_providers=cold_providers,
    )
    response.default_location_used = default_location_used
    response.groups = group_offers(response.results)
    return response
