import logging
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from typing import List

from coopstorage.storage.loc_load.storage import Storage
from coopstorage.storage.loc_load.transferRequest import TransferRequestCriteria
from coopstorage.storage.api.routers.dependencies import ValueOrDependency, as_dependency

logger = logging.getLogger(__name__)


class TransferRequestAPIWrapper(BaseModel):
    requests: List[TransferRequestCriteria]


def transfer_request_router_factory(storage: ValueOrDependency[Storage]) -> APIRouter:
    get_storage = as_dependency(storage)
    transfer_request_router = APIRouter()

    @transfer_request_router.put("/transferRequests")
    def put_transfer_requests(body: TransferRequestAPIWrapper, storage: Storage = Depends(get_storage)):
        logger.info(
            f"Received {len(body.requests)} transfer request(s):\n"
            + "\n\t".join(str(r) for r in body.requests)
        )
        storage.handle_transfer_requests(transfer_request_criteria=body.requests)
        return {"processed": len(body.requests)}

    @transfer_request_router.get("/transferRequests")
    def get_transfer_requests(storage: Storage = Depends(get_storage)):
        pending = storage._data_store.TransferRequestsData.get()
        return {str(k): v.to_jsonable_dict(v) for k, v in pending.items()}

    return transfer_request_router
