"""Backup status and "Back up now". Both touch files and the database, so they run on a thread."""

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.api.deps import DeviceId
from app.api.envelope import ok
from app.api.errors import ApiError
from app.backup.errors import BackupError
from app.backup.schedule import BackupScheduler

router = APIRouter(prefix="/backups", tags=["backups"])

_START_STATUS_CODES = {"BACKUPS_OFF": 503, "BACKUP_IN_PROGRESS": 409}


def get_backup_scheduler(request: Request) -> BackupScheduler:
    return request.app.state.backup_scheduler


SchedulerDep = Annotated[BackupScheduler, Depends(get_backup_scheduler)]


@router.get("/status")
async def status(scheduler: SchedulerDep, _: DeviceId) -> dict:
    return ok(await asyncio.to_thread(scheduler.status))


@router.post("", status_code=202)
async def back_up_now(scheduler: SchedulerDep, _: DeviceId) -> dict:
    try:
        return ok(await asyncio.to_thread(scheduler.start_manual))
    except BackupError as exc:
        raise ApiError(_START_STATUS_CODES[exc.code], exc.code, exc.message) from exc
