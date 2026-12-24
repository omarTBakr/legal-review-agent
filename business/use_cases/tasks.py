"""What both pipelines do with a running workflow: ask where it is, and stop it."""

from contextlib import contextmanager

from temporalio.client import WorkflowHandle
from temporalio.service import RPCError, RPCStatusCode

from shared.enums.TaskStatus import TaskStatus
from shared.exceptions.request import ConflictError, NotFoundError

STOPPED = (TaskStatus.CANCELED, TaskStatus.TERMINATED, TaskStatus.FAILED, TaskStatus.TIMED_OUT)


@contextmanager
def finding_task(task_id: str):
    """Turns Temporal's "no such workflow" into NotFoundError; any other failure passes through."""
    try:
        yield
    except RPCError as exc:
        if exc.status == RPCStatusCode.NOT_FOUND:
            raise NotFoundError(f"no such task: {task_id}") from exc
        raise


async def status_of(handle: WorkflowHandle, task_id: str) -> TaskStatus:
    """Where a task got to. Temporal holds the state, so nothing is stored here."""
    with finding_task(task_id):
        description = await handle.describe()

    return TaskStatus.from_temporal(description.status)


async def cancel_task(handle: WorkflowHandle, task_id: str) -> TaskStatus:
    """Requests graceful cancellation. A task that already stopped keeps the status it stopped with."""
    status = await status_of(handle, task_id)

    if status is TaskStatus.COMPLETED:
        raise ConflictError(f"task {task_id} is already completed")
    if status in STOPPED:
        return status

    await handle.cancel()

    return TaskStatus.CANCELED
