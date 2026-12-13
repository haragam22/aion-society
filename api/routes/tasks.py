from fastapi import APIRouter, HTTPException, Request

router = APIRouter()


@router.get("/runs/{run_id}/tasks")
async def list_tasks(run_id: str, request: Request):
    kernel = request.app.state.kernel
    if await kernel.get_run(run_id) is None:
        raise HTTPException(status_code=404, detail="run not found")
    tasks = await kernel.tasks(run_id)
    return [task.model_dump(mode="json") for task in tasks]
