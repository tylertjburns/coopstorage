import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from coopstorage.storage.loc_load.storage import Storage
from coopstorage.storage.api.routers.dependencies import ValueOrDependency, as_dependency

logger = logging.getLogger(__name__)


class LabelsBody(BaseModel):
    labels: Dict[str, Any] = {}


def tree_router_factory(storage: ValueOrDependency[Storage]) -> APIRouter:
    get_storage = as_dependency(storage)
    router = APIRouter(prefix="/tree", tags=["tree"])

    @router.get("/levels")
    def get_levels(storage: Storage = Depends(get_storage)) -> List[str]:
        """Return all known hierarchy levels in registration order."""
        return storage.LocationMapTree.levels

    @router.get("/level/{level_name}")
    def get_level(level_name: str, storage: Storage = Depends(get_storage)) -> Dict[str, List[str]]:
        """Return all distinct nodes at a given level mapped to their loc_ids.

        Node keys are serialised as pipe-separated 'level=value' strings.
        """
        try:
            raw = storage.LocationMapTree.get_all_at_level(level_name)
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e))
        return {
            "|".join(f"{lv}={val}" for lv, val in key): [str(lid) for lid in loc_ids]
            for key, loc_ids in raw.items()
        }

    @router.get("/locations/{loc_id}/path")
    def get_path(loc_id: str, storage: Storage = Depends(get_storage)) -> Dict[str, Any]:
        """Return the full label dict for a registered location."""
        try:
            return storage.LocationMapTree.get_path(loc_id)
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @router.get("/locations/{loc_id}/siblings")
    def get_siblings(loc_id: str, storage: Storage = Depends(get_storage)) -> List[str]:
        """Return all loc_ids that share the same parent labels."""
        try:
            return [str(lid) for lid in storage.LocationMapTree.get_siblings(loc_id)]
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @router.post("/locations")
    def query_locations(body: LabelsBody, storage: Storage = Depends(get_storage)) -> List[str]:
        """Return all loc_ids matching the supplied labels (partial match).

        Pass an empty labels dict to get every registered location.
        """
        return [str(lid) for lid in storage.LocationMapTree.get_loc_ids(**body.labels)]

    @router.post("/children")
    def get_children(body: LabelsBody, storage: Storage = Depends(get_storage)) -> List[Dict[str, Any]]:
        """Return distinct child-level label dicts one level below the supplied prefix."""
        return storage.LocationMapTree.get_children(**body.labels)

    @router.post("/occupancy")
    def get_occupancy(body: LabelsBody, storage: Storage = Depends(get_storage)) -> Dict[str, Any]:
        """Return rolled-up occupancy stats for the subtree matching labels."""
        return storage.LocationMapTree.occupancy(storage, **body.labels)

    return router
