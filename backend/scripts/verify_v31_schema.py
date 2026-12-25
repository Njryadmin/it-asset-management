"""Verify v3.1 schema + seed on a real PostgreSQL (rehearsal) database."""
from __future__ import annotations

import asyncio

from sqlalchemy import text

from app.core.database import AsyncSessionLocal
from app.services.init_db import bootstrap


async def main() -> None:
    await bootstrap()

    async with AsyncSessionLocal() as db:
        tables = (
            await db.execute(
                text(
                    "select table_name from information_schema.tables "
                    "where table_schema='public' order by table_name"
                )
            )
        ).scalars().all()
        expected = [
            "asset_attachments",
            "asset_disposals",
            "stocktakes",
            "stocktake_items",
            "depreciation_snapshots",
            "notification_settings",
            "email_outbox",
        ]
        missing = [t for t in expected if t not in tables]
        print("tables:", len(tables), "missing:", missing or "none")

        cols = (
            await db.execute(
                text(
                    "select column_name from information_schema.columns "
                    "where table_name='assets' and column_name in "
                    "('purchase_request_id','assigned_at','scrapped_at','last_stocktake_at') "
                    "order by column_name"
                )
            )
        ).scalars().all()
        print("assets new columns:", cols)

        tcols = (
            await db.execute(
                text(
                    "select column_name from information_schema.columns "
                    "where table_name='asset_transfer_logs' and column_name in "
                    "('expected_return_date','returned_at') order by column_name"
                )
            )
        ).scalars().all()
        print("transfer new columns:", tcols)

        trgm = (
            await db.execute(
                text("select indexname from pg_indexes where indexname like '%\\_trgm' order by 1")
            )
        ).scalars().all()
        print("trgm indexes:", trgm)

        roles = (
            await db.execute(
                text("select code, jsonb_array_length(permissions) from roles order by code")
            )
        ).all()
        print("roles:", [(code, count) for code, count in roles])

        notif = (
            await db.execute(
                text("select id, enabled, events from notification_settings order by id")
            )
        ).all()
        print("notification_settings rows:", [(r[0], r[1], sorted(r[2])) for r in notif])

        admin = (
            await db.execute(
                text("select username, is_active, password_change_required from users order by id")
            )
        ).all()
        print("users:", admin)


asyncio.run(main())
