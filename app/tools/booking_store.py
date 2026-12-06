"""Booking store — create, get, cancel bookings, with an append-only audit trail.

Stored in PostgreSQL (``DATABASE_URL``). Every write and its audit entry commit in the
same transaction: a booking never exists without its
audit record, and an audit record never describes a write that did not happen.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Connection, select
from sqlalchemy.exc import IntegrityError

from app.db import get_engine
from app.db.schema import booking_audit, bookings
from app.models.booking import (
    BookingAuditAction,
    BookingAuditRecord,
    BookingRecord,
    BookingStatus,
)
from app.tools.booking_audit import (
    BookingAuditContext,
    audit_context_for_system,
    build_booking_audit_record,
    log_booking_audit,
)


class BookingStoreError(Exception):
    """Raised when a booking store operation fails."""


class BookingStore:
    """Persistence for booking records in PostgreSQL."""

    def __init__(self, database_url: str | None = None) -> None:
        if database_url is None:
            from app.config import get_settings

            database_url = get_settings().database
        self._engine = get_engine(database_url)

    def _resolve_audit_context(
        self,
        record: BookingRecord,
        audit_context: BookingAuditContext | None,
    ) -> BookingAuditContext:
        if audit_context is not None:
            return audit_context
        return BookingAuditContext(
            actor=record.conversation_id,
            trace_id=None,
            source="booking_store",
        )

    def _append_audit(
        self,
        connection: Connection,
        *,
        action: BookingAuditAction,
        record: BookingRecord,
        audit_context: BookingAuditContext | None = None,
        detail: str | None = None,
    ) -> BookingAuditRecord:
        audit = build_booking_audit_record(
            action=action,
            record=record,
            context=self._resolve_audit_context(record, audit_context),
            detail=detail,
        )
        connection.execute(
            booking_audit.insert().values(
                audit_id=audit.audit_id,
                action=audit.action.value,
                booking_id=audit.booking_id,
                conversation_id=audit.conversation_id,
                flight_id=audit.flight_id,
                passenger=audit.passenger,
                actor=audit.actor,
                trace_id=audit.trace_id,
                performed_at=audit.performed_at,
                detail=audit.detail,
            ),
        )
        return audit

    def list_audit(
        self,
        *,
        booking_id: str | None = None,
        conversation_id: str | None = None,
    ) -> list[BookingAuditRecord]:
        """Return audit entries filtered by booking or conversation."""
        query = select(booking_audit)
        if booking_id is not None:
            query = query.where(booking_audit.c.booking_id == booking_id)
        if conversation_id is not None:
            query = query.where(booking_audit.c.conversation_id == conversation_id)
        query = query.order_by(booking_audit.c.performed_at.asc())
        with self._engine.connect() as connection:
            rows = connection.execute(query).mappings().all()
        return [self._row_to_audit(row) for row in rows]

    def create(
        self,
        record: BookingRecord,
        *,
        audit_context: BookingAuditContext | None = None,
    ) -> BookingRecord:
        """Insert a new booking record and its audit entry atomically."""
        try:
            with self._engine.begin() as connection:
                connection.execute(
                    bookings.insert().values(
                        booking_id=record.booking_id,
                        conversation_id=record.conversation_id,
                        flight_id=record.flight_id,
                        passenger=record.passenger,
                        status=record.status.value,
                        created_at=record.created_at,
                        idempotency_key=record.idempotency_key,
                    ),
                )
                audit = self._append_audit(
                    connection,
                    action=BookingAuditAction.CREATE,
                    record=record,
                    audit_context=audit_context,
                )
        except IntegrityError as exc:
            raise BookingStoreError(f"Booking {record.booking_id} already exists.") from exc
        log_booking_audit(audit)
        return record

    def get_by_idempotency_key(self, idempotency_key: str) -> BookingRecord | None:
        """Fetch one booking by idempotency key."""
        return self._fetch_one(bookings.c.idempotency_key == idempotency_key)

    def create_idempotent(
        self,
        record: BookingRecord,
        *,
        idempotency_key: str,
        audit_context: BookingAuditContext | None = None,
    ) -> tuple[BookingRecord, bool]:
        """Create a booking once for an idempotency key and return replays safely."""
        existing = self.get_by_idempotency_key(idempotency_key)
        if existing is not None:
            return existing, False

        stored = record.model_copy(update={"idempotency_key": idempotency_key})
        try:
            self.create(stored, audit_context=audit_context)
        except BookingStoreError:
            by_key = self.get_by_idempotency_key(idempotency_key)
            if by_key is not None:
                return by_key, False
            by_id = self.get(record.booking_id)
            if by_id is not None:
                return by_id, False
            raise

        return stored, True

    def get(self, booking_id: str) -> BookingRecord | None:
        """Fetch one booking by id."""
        return self._fetch_one(bookings.c.booking_id == booking_id)

    def cancel(
        self,
        booking_id: str,
        *,
        audit_context: BookingAuditContext | None = None,
    ) -> BookingRecord | None:
        """Mark a booking as cancelled (idempotent; audited once)."""
        with self._engine.begin() as connection:
            row = connection.execute(select(bookings).where(bookings.c.booking_id == booking_id)).mappings().first()
            if row is None:
                return None
            if row["status"] == BookingStatus.CANCELLED.value:
                return self._row_to_record(row)
            connection.execute(
                bookings.update()
                .where(bookings.c.booking_id == booking_id)
                .values(status=BookingStatus.CANCELLED.value),
            )
            record = self._row_to_record({**row, "status": BookingStatus.CANCELLED.value})
            audit = self._append_audit(
                connection,
                action=BookingAuditAction.CANCEL,
                record=record,
                audit_context=audit_context or audit_context_for_system(source="booking_store"),
            )
        log_booking_audit(audit)
        return record

    def _fetch_one(self, condition) -> BookingRecord | None:
        with self._engine.connect() as connection:
            row = connection.execute(select(bookings).where(condition)).mappings().first()
        return self._row_to_record(row) if row is not None else None

    @staticmethod
    def utc_now_iso() -> str:
        return datetime.now(timezone.utc).replace(microsecond=0).isoformat()

    @staticmethod
    def _row_to_audit(row) -> BookingAuditRecord:
        return BookingAuditRecord(
            audit_id=row["audit_id"],
            action=BookingAuditAction(row["action"]),
            booking_id=row["booking_id"],
            conversation_id=row["conversation_id"],
            flight_id=row["flight_id"],
            passenger=row["passenger"],
            actor=row["actor"],
            trace_id=row["trace_id"],
            performed_at=row["performed_at"],
            detail=row["detail"],
        )

    @staticmethod
    def _row_to_record(row) -> BookingRecord:
        return BookingRecord(
            booking_id=row["booking_id"],
            conversation_id=row["conversation_id"],
            flight_id=row["flight_id"],
            passenger=row["passenger"],
            status=BookingStatus(row["status"]),
            created_at=row["created_at"],
            idempotency_key=row.get("idempotency_key"),
        )
