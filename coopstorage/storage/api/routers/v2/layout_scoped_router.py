from typing import Dict

from fastapi import APIRouter, Depends

from coopstorage.storage.api.routers import v1
from coopstorage.storage.api.routers.v1.heatmap_tracker import HeatmapTracker
from coopstorage.storage.api.routers.v2.layout_router import _require_layout
from coopstorage.storage.layout_manager import LayoutManager
from coopstorage.storage.loc_load.event_bus import StorageEventBus
from coopstorage.storage.loc_load.storage import Storage


def layout_scoped_router_factory(layout_manager: LayoutManager, event_bus: StorageEventBus) -> APIRouter:
    """
    The v1 storage routes (containers, transfer requests, snapshot, tree, heatmap, events),
    mounted under /layouts/{layout_id} and run against that layout's Storage. The routes are
    the v1 implementations; only how they get their Storage differs.
    """
    heatmap_trackers: Dict[str, HeatmapTracker] = {}

    def layout_id(layout_id: str) -> str:
        """404 for an unknown layout; otherwise the stored id, so one layout never gets two Storages."""
        return str(_require_layout(layout_manager, layout_id).id)

    def layout_storage(canonical_id: str = Depends(layout_id)) -> Storage:
        return layout_manager.get_storage(canonical_id)

    def layout_heatmap(storage: Storage = Depends(layout_storage)) -> HeatmapTracker:
        key = str(storage.Id)
        if key not in heatmap_trackers:
            heatmap_trackers[key] = HeatmapTracker(storage)
        return heatmap_trackers[key]

    router = APIRouter(prefix="/layouts/{layout_id}")
    router.include_router(v1.container_router_factory(layout_storage),        tags=["layout containers"])
    router.include_router(v1.transfer_request_router_factory(layout_storage), tags=["layout transfer requests"])
    router.include_router(v1.snapshot_router_factory(layout_storage),         tags=["layout snapshot"])
    router.include_router(v1.tree_router_factory(layout_storage),             tags=["layout tree"])
    router.include_router(v1.HeatmapRouter(layout_heatmap).router,            tags=["layout heatmap"])
    router.include_router(v1.events_router_factory(event_bus, layout_id),     tags=["layout events"])
    return router
