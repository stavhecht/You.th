"""The serverless deployment's entry points (infra/terraform).

The API runs on Lambda through Mangum (``lambda_api.handler``), the worker as an
ECS task started when work is queued (``launch.start_worker``), and EventBridge
Scheduler sends a tick every few minutes (``tick.tick``) in place of the API
process's timer. Nothing here runs in the compose deployment.
"""
