from fastapi import APIRouter, Header, HTTPException, Request

router = APIRouter()


@router.get("/runs/{run_id}/events")
async def list_events(run_id: str, request: Request, after: int = 0,
                      last_event_id: str | None = Header(default=None)):
    kernel = request.app.state.kernel
    if await kernel.get_run(run_id) is None:
        raise HTTPException(status_code=404, detail="run not found")

    if last_event_id:
        seq = last_event_id.rsplit(":", 1)[-1]
        if not seq.isdigit():
            raise HTTPException(status_code=400, detail="bad Last-Event-ID")
        after = max(after, int(seq))

    events = await kernel.events(run_id, after)
    return [event.model_dump(mode="json") for event in events]
