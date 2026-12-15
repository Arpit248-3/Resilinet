import json
import logging
from uuid import UUID

logger = logging.getLogger("resilinet")
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())
logger.setLevel(logging.INFO)


def record(
    action: str,
    correlation_id: UUID,
    *,
    status: int | None = None,
    disaster_id: str | None = None,
    entity_id: str | None = None,
):
    logger.info(
        json.dumps(
            dict(
                action=action,
                correlation_id=str(correlation_id),
                status=status,
                disaster_id=disaster_id,
                entity_id=entity_id,
            )
        )
    )
