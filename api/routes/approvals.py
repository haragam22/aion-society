from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

router = APIRouter()


class ApproveBody(BaseModel):
    approval_id: str
    ttl_seconds: int = Field(default=900, ge=30, le=86400)


@router.get("/runs/{run_id}/approvals")
async def list_approvals(run_id: str, request: Request):
    kernel = request.app.state.kernel
    approvals = await kernel.approvals(run_id)
    return [item.model_dump(mode="json") for item in approvals]


@router.post("/runs/{run_id}/approve")
async def approve(run_id: str, body: ApproveBody, request: Request):
    kernel = request.app.state.kernel
    approval = await kernel.approve(run_id, body.approval_id, "user", body.ttl_seconds)
    if approval is None:
        raise HTTPException(status_code=404, detail="no pending approval with that id")
    return approval.model_dump(mode="json")
