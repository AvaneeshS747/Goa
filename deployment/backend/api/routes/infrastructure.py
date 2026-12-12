"""Layer 4: Infrastructure endpoints (explicitly unavailable in existing MongoDB)."""

from fastapi import APIRouter, Depends, Request

from ..config import RATE_LIMIT
from ..security import limiter, unavailable_response, verify_api_key

router = APIRouter(prefix="/api/infrastructure", tags=["Infrastructure"])


@router.get("/roads", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def get_roads(request: Request):
    """Road network geometries are not present in any MongoDB collection."""
    return unavailable_response(
        layer="infrastructure.roads",
        reason="No road network, road classification, or LineString geometry dataset exists in MongoDB.",
        missing_dependency="Road network spatial dataset (GeoJSON LineString/MultiLineString)",
        required_external_sources=[
            {
                "source": "OpenStreetMap (Geofabrik / Overpass API for Goa) or Goa PWD GIS",
                "format": "GeoJSON / GeoPackage",
                "linking_key": "Spatial intersection with district / AC / municipal polygons",
            }
        ],
    )


@router.get("/hospitals", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def get_hospitals(request: Request):
    """Hospital locations and facility metadata are not present in any MongoDB collection."""
    return unavailable_response(
        layer="infrastructure.hospitals",
        reason="No hospital, PHC, CHC, or healthcare facility dataset exists in MongoDB.",
        missing_dependency="Healthcare facilities point dataset with lat/lon and facility type",
        required_external_sources=[
            {
                "source": "Directorate of Health Services Goa / PMGSY / OpenStreetMap healthcare POIs",
                "format": "GeoJSON FeatureCollection (Point) or CSV with latitude/longitude",
                "linking_key": "District, Taluka, and spatial join to AC/booth catchments",
            }
        ],
    )


@router.get("/police-stations", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def get_police_stations(request: Request):
    """Police station locations are not present in any MongoDB collection."""
    return unavailable_response(
        layer="infrastructure.police_stations",
        reason="No police station location or jurisdiction dataset exists in MongoDB.",
        missing_dependency="Police station locations dataset with lat/lon and jurisdiction",
        required_external_sources=[
            {
                "source": "Goa Police / MHA Police Station directory or OpenStreetMap amenity=police",
                "format": "GeoJSON FeatureCollection (Point) or CSV with latitude/longitude",
                "linking_key": "District, Taluka, and spatial join to AC/polling-station catchments",
            }
        ],
    )
