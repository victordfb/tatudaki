import json
import uuid
from datetime import datetime

from sqlalchemy import Engine, Row, and_, exists, insert, select, update
from sqlalchemy.exc import IntegrityError

from cava.core.alerts.domain.alert import Alert, AlertId, AlertType, normalized_subject
from cava.core.alerts.domain.alert_delivery import AlertDelivery, DeliveryStatus
from cava.core.alerts.infrastructure.persistence.tables import alert_deliveries, alerts
from cava.core.shared_kernel.stored_values import (
    instant_to_text,
    optional_instant_to_text,
    text_to_instant,
    text_to_optional_instant,
)


class SqliteAlertRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add_if_none_open(self, alert: Alert) -> bool:
        try:
            with self._engine.begin() as connection:
                connection.execute(insert(alerts).values(**_values(alert)))
        except IntegrityError:
            if self._has_open(alert.type, alert.subject):
                return False
            raise
        return True

    def clear_open(self, type: AlertType, subject: str, at: datetime) -> bool:
        with self._engine.begin() as connection:
            result = connection.execute(
                update(alerts)
                .where(and_(alerts.c.type == type.value, alerts.c.subject == normalized_subject(subject)))
                .where(alerts.c.cleared_at.is_(None))
                .values(cleared_at=instant_to_text(at))
            )
            return result.rowcount > 0

    def get(self, alert_id: AlertId) -> Alert | None:
        with self._engine.connect() as connection:
            row = connection.execute(select(alerts).where(alerts.c.id == str(alert_id.value))).one_or_none()
        return None if row is None else _alert_of(row)

    def save_seen(self, alert: Alert) -> None:
        with self._engine.begin() as connection:
            connection.execute(
                update(alerts)
                .where(alerts.c.id == str(alert.alert_id.value))
                .where(alerts.c.seen_at.is_(None))
                .values(seen_at=optional_instant_to_text(alert.seen_at))
            )

    def record_delivery(self, delivery: AlertDelivery) -> None:
        with self._engine.begin() as connection:
            connection.execute(
                insert(alert_deliveries).values(
                    alert_id=str(delivery.alert_id.value),
                    channel_id=delivery.channel_id,
                    status=delivery.status.value,
                    failure_type=delivery.failure_type,
                    attempted_at=instant_to_text(delivery.attempted_at),
                )
            )

    def list_recent(
        self, unseen_only: bool, limit: int, open_only: bool = False, alert_type: AlertType | None = None
    ) -> tuple[Alert, ...]:
        query = select(alerts).order_by(alerts.c.raised_at.desc(), alerts.c.id.desc()).limit(limit)
        if unseen_only:
            query = query.where(alerts.c.seen_at.is_(None))
        if open_only:
            query = query.where(alerts.c.cleared_at.is_(None))
        if alert_type is not None:
            query = query.where(alerts.c.type == alert_type.value)
        with self._engine.connect() as connection:
            return tuple(_alert_of(row) for row in connection.execute(query).all())

    def deliveries_of(self, alert_ids: tuple[AlertId, ...]) -> tuple[AlertDelivery, ...]:
        if not alert_ids:
            return ()
        wanted = [str(alert_id.value) for alert_id in alert_ids]
        with self._engine.connect() as connection:
            rows = connection.execute(
                select(alert_deliveries)
                .where(alert_deliveries.c.alert_id.in_(wanted))
                .order_by(alert_deliveries.c.alert_id, alert_deliveries.c.channel_id)
            ).all()
        return tuple(
            AlertDelivery(
                AlertId(uuid.UUID(row.alert_id)),
                row.channel_id,
                DeliveryStatus(row.status),
                row.failure_type,
                text_to_instant(row.attempted_at),
            )
            for row in rows
        )

    def _has_open(self, type: AlertType, subject: str) -> bool:
        with self._engine.connect() as connection:
            return bool(
                connection.execute(
                    select(
                        exists().where(
                            and_(
                                alerts.c.type == type.value, alerts.c.subject == subject, alerts.c.cleared_at.is_(None)
                            )
                        )
                    )
                ).scalar_one()
            )


def _values(alert: Alert) -> dict[str, object]:
    return {
        "id": str(alert.alert_id.value),
        "type": alert.type.value,
        "subject": alert.subject,
        "title": alert.title,
        "payload": json.dumps(dict(alert.payload), sort_keys=True),
        "raised_at": instant_to_text(alert.raised_at),
        "seen_at": optional_instant_to_text(alert.seen_at),
        "cleared_at": optional_instant_to_text(alert.cleared_at),
    }


def _alert_of(row: Row[tuple[object, ...]]) -> Alert:
    return Alert(
        alert_id=AlertId(uuid.UUID(row.id)),
        type=AlertType(row.type),
        subject=row.subject,
        title=row.title,
        payload=json.loads(row.payload),
        raised_at=text_to_instant(row.raised_at),
        seen_at=text_to_optional_instant(row.seen_at),
        cleared_at=text_to_optional_instant(row.cleared_at),
    )
