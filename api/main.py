import os

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from api.routes import approvals, events, projects, runs, tasks
from core.contracts import ErrorCode
from core.kernel import Kernel, KernelFailure

STATUS_CODES = {
    ErrorCode.INVALID_INPUT: 422,
    ErrorCode.DENIED: 403,
    ErrorCode.APPROVAL_REQUIRED: 409,
    ErrorCode.BUDGET_EXHAUSTED: 409,
    ErrorCode.CANCELLED: 409,
}


def create_app(kernel=None):
    app = FastAPI(title="AION kernel", version="0.1.0")
    app.state.kernel = kernel or Kernel(os.environ.get("AION_DB", "aion.db"))

    @app.exception_handler(KernelFailure)
    async def kernel_failure(request: Request, exc: KernelFailure):
        status = STATUS_CODES.get(exc.error.code, 400)
        return JSONResponse(status_code=status, content=exc.error.model_dump(mode="json"))

    app.include_router(projects.router)
    app.include_router(runs.router)
    app.include_router(tasks.router)
    app.include_router(approvals.router)
    app.include_router(events.router)
    return app
