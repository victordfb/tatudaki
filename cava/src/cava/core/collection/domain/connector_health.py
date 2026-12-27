from enum import StrEnum


class ConnectorHealth(StrEnum):
    HEALTHY = "healthy"
    FAILING = "failing"
    BLOCKED = "blocked"
