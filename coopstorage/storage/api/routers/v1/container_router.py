import logging
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import Dict, List, Tuple, Iterable, Optional
from coopstorage.storage.loc_load.storage import Storage
from coopstorage.storage.loc_load import dcs
from coopstorage.storage.api.routers.dependencies import ValueOrDependency, as_dependency

logger = logging.getLogger(__name__)


class ApiContainer(BaseModel):
    id: str
    uom: Optional[str] = None
    weight: Optional[float] = None


class ApiContainers(BaseModel):
    containers: List[ApiContainer]


def container_router_factory(storage: ValueOrDependency[Storage]):
    get_storage = as_dependency(storage)
    container_router = APIRouter()

    @container_router.put("/containers")
    def put_container(body: ApiContainers, storage: Storage = Depends(get_storage)):
        containers = [dcs.Container(id=c.id) for c in body.containers]
        storage.register_containers(containers=containers)
        return {str(k): str(v) for k, v in storage.get_containers().items()}

    @container_router.get("/containers")
    def get_containers(storage: Storage = Depends(get_storage)) -> Dict[str, str]:
        return {str(k): str(v) for k, v in storage.get_containers().items()}

    @container_router.get("/containers/{container_id}")
    def get_container(container_id: str, storage: Storage = Depends(get_storage)):
        containers = storage.get_containers()
        if container_id not in containers:
            raise HTTPException(status_code=404, detail=f"Container '{container_id}' not found")
        return containers[container_id]

    @container_router.delete("/containers")
    def delete_all_containers(storage: Storage = Depends(get_storage)):
        """Remove all containers from storage, leaving locations intact."""
        count = storage.clear_containers()
        return {"cleared": count}

    return container_router
