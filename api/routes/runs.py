from fastapi import APIRouter, HTTPException, Request

from core.contracts import CreateRun

router = APIRouter()


@router.post("/projects/{project_id}/runs", status_code=201)
async def create_run(project_id: str, body: CreateRun, request: Request):
    kernel = request.app.state.kernel
    run = await kernel.create_run(project_id, body)
    return run.model_dump(mode="json")


@router.get("/runs/{run_id}")
async def get_run(run_id: str, request: Request):
    kernel = request.app.state.kernel
    snapshot = await kernel.snapshot(run_id)
    if snapshot is None:
        raise HTTPException(status_code=404, detail="run not found")
    return snapshot


@router.post("/runs/{run_id}/pause")
async def pause_run(run_id: str, request: Request):
    run = await request.app.state.kernel.pause(run_id)
    return run.model_dump(mode="json")


@router.post("/runs/{run_id}/resume")
async def resume_run(run_id: str, request: Request):
    run = await request.app.state.kernel.resume(run_id)
    return run.model_dump(mode="json")


@router.post("/runs/{run_id}/cancel")
async def cancel_run(run_id: str, request: Request):
    run = await request.app.state.kernel.cancel(run_id)
    return run.model_dump(mode="json")
