"""v3.1 lifecycle, notifications and AI foundations

Revision ID: 0003_v31_lifecycle_ai
Revises: 0002_v3_rbac_and_hardening

Adds:
* assets.purchase_request_id / assigned_at / scrapped_at / last_stocktake_at
* asset_transfer_logs.expected_return_date / returned_at
* asset_attachments, asset_disposals, stocktakes, stocktake_items,
  depreciation_snapshots, notification_settings, email_outbox
* pg_trgm GIN indexes for fuzzy search (skipped when the extension is unavailable)

Built-in role permissions are not touched here: ``init_db.seed_roles`` syncs
them from ``app.core.rbac.ROLE_DEFINITIONS`` on every boot.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003_v31_lifecycle_ai"
down_revision = "0002_v3_rbac_and_hardening"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ------------------------------------------------------------------ #
    # assets: traceability and lifecycle timestamps
    # ------------------------------------------------------------------ #
    op.add_column(
        "assets",
        sa.Column("purchase_request_id", sa.Integer(), nullable=True),
    )
    op.add_column("assets", sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("assets", sa.Column("scrapped_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "assets", sa.Column("last_stocktake_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_index("ix_assets_purchase_request_id", "assets", ["purchase_request_id"])
    op.create_foreign_key(
        "fk_assets_purchase_request",
        "assets",
        "purchase_requests",
        ["purchase_request_id"],
        ["id"],
    )

    # ------------------------------------------------------------------ #
    # asset_transfer_logs: checkout / return
    # ------------------------------------------------------------------ #
    op.add_column(
        "asset_transfer_logs", sa.Column("expected_return_date", sa.Date(), nullable=True)
    )
    op.add_column(
        "asset_transfer_logs", sa.Column("returned_at", sa.DateTime(timezone=True), nullable=True)
    )

    # ------------------------------------------------------------------ #
    # asset_attachments
    # ------------------------------------------------------------------ #
    op.create_table(
        "asset_attachments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "asset_id",
            sa.Integer(),
            sa.ForeignKey("assets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(30), nullable=False, server_default=sa.text("'other'")),
        sa.Column("original_name", sa.String(255), nullable=False),
        sa.Column("stored_name", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(120), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("uploaded_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_asset_attachments_asset_id", "asset_attachments", ["asset_id"])
    op.create_index("ix_asset_attachments_sha256", "asset_attachments", ["sha256"])
    op.create_unique_constraint(
        "uq_asset_attachments_stored_name", "asset_attachments", ["stored_name"]
    )

    # ------------------------------------------------------------------ #
    # asset_disposals
    # ------------------------------------------------------------------ #
    op.create_table(
        "asset_disposals",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("asset_id", sa.Integer(), sa.ForeignKey("assets.id"), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default=sa.text("'pending'")),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("method", sa.String(30), nullable=True),
        sa.Column("residual_value", sa.Numeric(14, 2), nullable=True),
        sa.Column("requested_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("approved_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approver_comment", sa.Text(), nullable=True),
        sa.Column("disposed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_asset_disposals_asset_id", "asset_disposals", ["asset_id"])
    op.create_index("ix_asset_disposals_status", "asset_disposals", ["status"])
    op.create_index("ix_asset_disposals_requested_by", "asset_disposals", ["requested_by"])

    # ------------------------------------------------------------------ #
    # stocktakes
    # ------------------------------------------------------------------ #
    op.create_table(
        "stocktakes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(50), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("scope_type", sa.String(20), nullable=False, server_default=sa.text("'all'")),
        sa.Column("scope_id", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default=sa.text("'draft'")),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_stocktakes_code", "stocktakes", ["code"], unique=True)
    op.create_index("ix_stocktakes_status", "stocktakes", ["status"])
    op.create_index("ix_stocktakes_scope_id", "stocktakes", ["scope_id"])

    op.create_table(
        "stocktake_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "stocktake_id",
            sa.Integer(),
            sa.ForeignKey("stocktakes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("asset_id", sa.Integer(), sa.ForeignKey("assets.id"), nullable=False),
        sa.Column("expected_status", sa.String(20), nullable=True),
        sa.Column("expected_department_id", sa.Integer(), nullable=True),
        sa.Column("expected_user_id", sa.Integer(), nullable=True),
        sa.Column("actual_status", sa.String(20), nullable=True),
        sa.Column("actual_department_id", sa.Integer(), nullable=True),
        sa.Column("actual_user_id", sa.Integer(), nullable=True),
        sa.Column("result", sa.String(20), nullable=False, server_default=sa.text("'pending'")),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("checked_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("stocktake_id", "asset_id", name="uq_stocktake_asset"),
    )
    op.create_index("ix_stocktake_items_stocktake_id", "stocktake_items", ["stocktake_id"])
    op.create_index("ix_stocktake_items_asset_id", "stocktake_items", ["asset_id"])
    op.create_index("ix_stocktake_items_result", "stocktake_items", ["result"])

    # ------------------------------------------------------------------ #
    # depreciation_snapshots
    # ------------------------------------------------------------------ #
    op.create_table(
        "depreciation_snapshots",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("asset_id", sa.Integer(), sa.ForeignKey("assets.id"), nullable=False),
        sa.Column("period", sa.String(7), nullable=False),
        sa.Column("purchase_price", sa.Numeric(14, 2), nullable=True),
        sa.Column("accumulated", sa.Numeric(14, 2), nullable=False, server_default=sa.text("0")),
        sa.Column("book_value", sa.Numeric(14, 2), nullable=False, server_default=sa.text("0")),
        sa.Column("method", sa.String(20), nullable=True),
        sa.Column("years", sa.Integer(), nullable=True),
        sa.Column("salvage_rate", sa.Numeric(6, 2), nullable=True),
        sa.Column(
            "computed_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("asset_id", "period", name="uq_depreciation_asset_period"),
    )
    op.create_index("ix_depreciation_snapshots_asset_id", "depreciation_snapshots", ["asset_id"])
    op.create_index("ix_depreciation_snapshots_period", "depreciation_snapshots", ["period"])

    # ------------------------------------------------------------------ #
    # notifications
    # ------------------------------------------------------------------ #
    op.create_table(
        "notification_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("smtp_host", sa.String(200), nullable=True),
        sa.Column("smtp_port", sa.Integer(), nullable=True, server_default=sa.text("587")),
        sa.Column("smtp_user", sa.String(200), nullable=True),
        sa.Column("smtp_from", sa.String(200), nullable=True),
        sa.Column("smtp_from_name", sa.String(100), nullable=True),
        sa.Column("use_tls", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "events",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "email_outbox",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("dedup_key", sa.String(200), nullable=True),
        sa.Column("template_key", sa.String(60), nullable=False),
        sa.Column("to_addr", sa.String(200), nullable=False),
        sa.Column("subject", sa.String(300), nullable=False),
        sa.Column("body_text", sa.Text(), nullable=False),
        sa.Column("body_html", sa.Text(), nullable=True),
        sa.Column("biz_type", sa.String(50), nullable=True),
        sa.Column("biz_id", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default=sa.text("'queued'")),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "scheduled_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_email_outbox_dedup_key", "email_outbox", ["dedup_key"], unique=True)
    op.create_index("ix_email_outbox_template_key", "email_outbox", ["template_key"])
    op.create_index("ix_email_outbox_to_addr", "email_outbox", ["to_addr"])
    op.create_index("ix_email_outbox_status", "email_outbox", ["status"])
    op.create_index("ix_email_outbox_scheduled_at", "email_outbox", ["scheduled_at"])

    # ------------------------------------------------------------------ #
    # fuzzy search indexes (optional: needs pg_trgm)
    # ------------------------------------------------------------------ #
    op.execute(
        """
        DO $$
        BEGIN
            BEGIN
                CREATE EXTENSION IF NOT EXISTS pg_trgm;
            EXCEPTION WHEN OTHERS THEN
                RAISE NOTICE 'pg_trgm 不可用，跳过模糊检索索引：%', SQLERRM;
            END;
        END $$;
        """
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'pg_trgm') THEN
                EXECUTE 'CREATE INDEX IF NOT EXISTS ix_assets_name_trgm ON assets USING gin (name gin_trgm_ops)';
                EXECUTE 'CREATE INDEX IF NOT EXISTS ix_assets_brand_trgm ON assets USING gin (brand gin_trgm_ops)';
                EXECUTE 'CREATE INDEX IF NOT EXISTS ix_assets_model_trgm ON assets USING gin (model gin_trgm_ops)';
                EXECUTE 'CREATE INDEX IF NOT EXISTS ix_suppliers_name_trgm ON suppliers USING gin (name gin_trgm_ops)';
                EXECUTE 'CREATE INDEX IF NOT EXISTS ix_purchase_requests_title_trgm ON purchase_requests USING gin (title gin_trgm_ops)';
                EXECUTE 'CREATE INDEX IF NOT EXISTS ix_audit_logs_summary_trgm ON audit_logs USING gin (change_summary gin_trgm_ops)';
            END IF;
        END $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_audit_logs_summary_trgm")
    op.execute("DROP INDEX IF EXISTS ix_purchase_requests_title_trgm")
    op.execute("DROP INDEX IF EXISTS ix_suppliers_name_trgm")
    op.execute("DROP INDEX IF EXISTS ix_assets_model_trgm")
    op.execute("DROP INDEX IF EXISTS ix_assets_brand_trgm")
    op.execute("DROP INDEX IF EXISTS ix_assets_name_trgm")

    op.drop_table("email_outbox")
    op.drop_table("notification_settings")
    op.drop_table("depreciation_snapshots")
    op.drop_table("stocktake_items")
    op.drop_table("stocktakes")
    op.drop_table("asset_disposals")
    op.drop_table("asset_attachments")

    op.drop_column("asset_transfer_logs", "returned_at")
    op.drop_column("asset_transfer_logs", "expected_return_date")

    op.drop_constraint("fk_assets_purchase_request", "assets", type_="foreignkey")
    op.drop_index("ix_assets_purchase_request_id", table_name="assets")
    op.drop_column("assets", "last_stocktake_at")
    op.drop_column("assets", "scrapped_at")
    op.drop_column("assets", "assigned_at")
    op.drop_column("assets", "purchase_request_id")
