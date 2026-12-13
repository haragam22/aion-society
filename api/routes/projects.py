from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from core import run_manager

router = APIRouter()


class NewProject(BaseModel):
    name: str = Field(min_length=1, max_length=200)


@router.get("/profiles")
async def list_profiles():
    return run_manager.list_profiles()


@router.post("/projects", status_code=201)
async def create_project(body: NewProject, request: Request):
    kernel = request.app.state.kernel
    project_id = await kernel.create_project(body.name)
    return {"id": project_id, "name": body.name}
