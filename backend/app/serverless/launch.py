"""Starts the worker as an ECS task, in the serverless deployment.

The worker drains the queue and exits (``runner --drain``), so something has to
start it: the API after it commits queued work, and the tick for anything else
(a retry whose backoff has passed, a run left ``running`` by a dead task).
"""

from __future__ import annotations

import asyncio
import logging

from app.config import Settings

logger = logging.getLogger(__name__)


async def start_worker(settings: Settings) -> bool:
    """Start the worker task unless one is already running. True if started.

    Never raises: a failure is logged and the next tick tries again. Two callers
    can race past the running check; the second task exits on the worker lock
    (``runner.sole_worker``).
    """
    if settings.deployment != "serverless":
        return False
    try:
        return await asyncio.to_thread(_start, settings)
    except Exception:
        logger.exception("could not start the worker task; the next tick will retry")
        return False


def _start(settings: Settings) -> bool:
    import boto3  # here, not at import: the compose API never starts a task

    ecs = boto3.client("ecs", region_name=settings.aws_region)
    family = settings.worker_ecs_task_definition
    running = ecs.list_tasks(
        cluster=settings.worker_ecs_cluster, family=family, desiredStatus="RUNNING"
    )["taskArns"]
    if running:
        # Includes a worker that found nothing and is stopping (about 30 s);
        # what is queued meanwhile waits for the next tick (README, known limits).
        return False
    response = ecs.run_task(
        cluster=settings.worker_ecs_cluster,
        taskDefinition=family,
        launchType="FARGATE",
        count=1,
        networkConfiguration={
            "awsvpcConfiguration": {
                "subnets": settings.worker_ecs_subnets,
                "securityGroups": settings.worker_ecs_security_groups,
                "assignPublicIp": "DISABLED",
            }
        },
    )
    if response.get("failures"):
        raise RuntimeError(f"run_task failed: {response['failures']}")
    logger.info("started the worker task")
    return True
