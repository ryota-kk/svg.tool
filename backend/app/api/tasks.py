from fastapi import APIRouter, HTTPException, Query

from app.services.task_records import (
    MANUAL_STATUS_VALUES,
    TaskMetadataError,
    TaskRecordError,
    delete_task_files,
    list_task_results,
    read_task_result,
    update_task_metadata,
)

router = APIRouter(tags=["tasks"])


@router.get("/tasks")
def list_tasks(
    keyword: str | None = None,
    manual_status: str | None = None,
    recommended_use: str | None = None,
    has_warnings: bool | None = None,
    sort: str = Query(default="updated_desc", pattern="^(updated_desc|created_desc|created_asc)$"),
):
    if manual_status and manual_status not in MANUAL_STATUS_VALUES:
        raise HTTPException(status_code=400, detail="manual_status is invalid.")
    return list_task_results(keyword, manual_status, recommended_use, has_warnings, sort)


@router.get("/tasks/{task_id}")
def get_task(task_id: str):
    try:
        return read_task_result(task_id)
    except TaskRecordError as exc:
        raise HTTPException(status_code=404, detail="Task not found.") from exc


@router.patch("/tasks/{task_id}")
def patch_task(task_id: str, payload: dict):
    try:
        return update_task_metadata(task_id, payload)
    except TaskMetadataError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except TaskRecordError as exc:
        raise HTTPException(status_code=404, detail="Task not found.") from exc


@router.delete("/tasks/{task_id}")
def delete_task(task_id: str):
    try:
        read_task_result(task_id)
        delete_task_files(task_id)
    except TaskRecordError as exc:
        raise HTTPException(status_code=404, detail="Task not found.") from exc
    return {"status": "success", "task_id": task_id}
