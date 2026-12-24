"""baseline: v2.0.1 schema

Existing v2.x deployments must run `alembic stamp 0001_baseline` once before
upgrading; fresh installations simply run `alembic upgrade head`.

Revision ID: 0001_baseline
Revises:
Create Date: 2026-12-25
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None

# SQLAlchemy persists enum *member names* (Enum(AssetStatus) without
# values_callable), so v2.0.1 databases carry upper-case labels. Verified against
# the 2026-04-09 production volume: IN_USE / IDLE / ... and DRAFT / PENDING / ...
ASSET_STATUS_LABELS = ("IN_USE", "IDLE", "MAINTENANCE", "RETIRED", "SCRAPPED")
PURCHASE_STATUS_LABELS = ("DRAFT", "PENDING", "APPROVED", "REJECTED", "PURCHASED")

asset_status = postgresql.ENUM(
    *ASSET_STATUS_LABELS,
    name="assetstatus", create_type=False,
)
purchase_status = postgresql.ENUM(
    *PURCHASE_STATUS_LABELS,
    name="purchaserequeststatus", create_type=False,
)


def upgrade() -> None:
    bind = op.get_bind()
    postgresql.ENUM(*ASSET_STATUS_LABELS, name="assetstatus").create(bind, checkfirst=True)
    postgresql.ENUM(
        *PURCHASE_STATUS_LABELS, name="purchaserequeststatus"
    ).create(bind, checkfirst=True)

    op.create_table(
        "departments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("code", sa.String(50)),
        sa.Column("parent_id", sa.Integer(), sa.ForeignKey("departments.id")),
        sa.Column("description", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_departments_id", "departments", ["id"])
    op.create_index("ix_departments_code", "departments", ["code"], unique=True)

    op.create_table(
        "categories",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("code", sa.String(50)),
        sa.Column("parent_id", sa.Integer(), sa.ForeignKey("categories.id")),
        sa.Column("description", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_categories_id", "categories", ["id"])
    op.create_index("ix_categories_code", "categories", ["code"], unique=True)

    op.create_table(
        "suppliers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("code", sa.String(50)),
        sa.Column("contact_person", sa.String(100)),
        sa.Column("phone", sa.String(50)),
        sa.Column("email", sa.String(100)),
        sa.Column("address", sa.Text()),
        sa.Column("description", sa.Text()),
        sa.Column("is_active", sa.Boolean()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_suppliers_id", "suppliers", ["id"])
    op.create_index("ix_suppliers_code", "suppliers", ["code"], unique=True)

    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("username", sa.String(50), nullable=False),
        sa.Column("email", sa.String(100), nullable=False),
        sa.Column("hashed_password", sa.String(255), nullable=False),
        sa.Column("full_name", sa.String(100)),
        sa.Column("is_active", sa.Boolean()),
        sa.Column("is_superuser", sa.Boolean()),
        sa.Column("password_change_required", sa.Boolean()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
        sa.Column("department_id", sa.Integer(), sa.ForeignKey("departments.id")),
    )
    op.create_index("ix_users_id", "users", ["id"])
    op.create_index("ix_users_username", "users", ["username"], unique=True)
    op.create_index("ix_users_email", "users", ["email"], unique=True)

    op.create_table(
        "assets",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("asset_code", sa.String(100), nullable=False),
        sa.Column("serial_number", sa.String(100)),
        sa.Column("category_id", sa.Integer(), sa.ForeignKey("categories.id"), nullable=False),
        sa.Column("supplier_id", sa.Integer(), sa.ForeignKey("suppliers.id")),
        sa.Column("department_id", sa.Integer(), sa.ForeignKey("departments.id")),
        sa.Column("assigned_to", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("status", asset_status, nullable=False),
        sa.Column("purchase_date", sa.Date()),
        sa.Column("purchase_price", sa.Float()),
        sa.Column("warranty_expire_date", sa.DateTime(timezone=True)),
        sa.Column("description", sa.Text()),
        sa.Column("specs", sa.Text()),
        sa.Column("region", sa.String(100)),
        sa.Column("brand", sa.String(100)),
        sa.Column("model", sa.String(100)),
        sa.Column("location", sa.String(200)),
        sa.Column("importance_level", sa.String(20)),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column("depreciation_years", sa.Integer()),
        sa.Column("depreciation_method", sa.String(20)),
        sa.Column("salvage_rate", sa.Float()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_assets_id", "assets", ["id"])
    op.create_index("ix_assets_asset_code", "assets", ["asset_code"], unique=True)
    op.create_index("ix_assets_serial_number", "assets", ["serial_number"], unique=True)

    op.create_table(
        "purchase_requests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("category_id", sa.Integer(), sa.ForeignKey("categories.id")),
        sa.Column("supplier_id", sa.Integer(), sa.ForeignKey("suppliers.id")),
        sa.Column("requester_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("quantity", sa.Integer()),
        sa.Column("estimated_price", sa.Float()),
        sa.Column("actual_price", sa.Float()),
        sa.Column("status", purchase_status, nullable=False),
        sa.Column("approver_comment", sa.Text()),
        sa.Column("approved_at", sa.DateTime(timezone=True)),
        sa.Column("purchased_at", sa.DateTime(timezone=True)),
        sa.Column("region", sa.String(100)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_purchase_requests_id", "purchase_requests", ["id"])

    op.create_table(
        "asset_transfer_logs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("asset_id", sa.Integer(), sa.ForeignKey("assets.id"), nullable=False),
        sa.Column("from_user_id", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("to_user_id", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("from_department_id", sa.Integer(), sa.ForeignKey("departments.id")),
        sa.Column("to_department_id", sa.Integer(), sa.ForeignKey("departments.id")),
        sa.Column("transfer_type", sa.String(50), nullable=False),
        sa.Column("reason", sa.Text()),
        sa.Column("operator_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_asset_transfer_logs_id", "asset_transfer_logs", ["id"])

    op.create_table(
        "system_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("system_name", sa.String(200)),
        sa.Column("site_title", sa.String(200)),
        sa.Column("site_description", sa.Text()),
        sa.Column("company_name", sa.String(200)),
        sa.Column("contact_email", sa.String(100)),
        sa.Column("contact_phone", sa.String(50)),
        sa.Column("asset_code_prefix", sa.String(50)),
        sa.Column("auto_backup", sa.Boolean()),
        sa.Column("backup_retention_days", sa.Integer()),
        sa.Column("logo_url", sa.Text()),
        sa.Column("favicon_url", sa.Text()),
        sa.Column("announcement", sa.Text()),
        sa.Column("announcement_enabled", sa.Boolean()),
        sa.Column("version", sa.String(20)),
    )
    op.create_index("ix_system_settings_id", "system_settings", ["id"])

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("biz_type", sa.String(50), nullable=False),
        sa.Column("biz_id", sa.BigInteger()),
        sa.Column("action", sa.String(50), nullable=False),
        sa.Column("asset_code", sa.String(100)),
        sa.Column("actor_id", sa.BigInteger()),
        sa.Column("actor_name", sa.String(200)),
        sa.Column("actor_ip", sa.String(50)),
        sa.Column("before_state", postgresql.JSONB()),
        sa.Column("after_state", postgresql.JSONB()),
        sa.Column("change_summary", sa.Text()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )

    op.create_table(
        "approval_flows",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("flow_code", sa.String(50), nullable=False),
        sa.Column("applicable_to", sa.String(50), nullable=False),
        sa.Column("steps", postgresql.JSONB(), nullable=False),
        sa.Column("is_active", sa.Boolean()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_approval_flows_flow_code", "approval_flows", ["flow_code"], unique=True)

    op.create_table(
        "approval_instances",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("flow_id", sa.BigInteger(), sa.ForeignKey("approval_flows.id")),
        sa.Column("instance_no", sa.String(100), nullable=False),
        sa.Column("biz_type", sa.String(50), nullable=False),
        sa.Column("biz_id", sa.BigInteger(), nullable=False),
        sa.Column("applicant_id", sa.BigInteger()),
        sa.Column("applicant_name", sa.String(200)),
        sa.Column("current_step", sa.Integer()),
        sa.Column("status", sa.String(30)),
        sa.Column("approval_chain", postgresql.JSONB()),
        sa.Column("total_steps", sa.Integer()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index(
        "ix_approval_instances_instance_no", "approval_instances", ["instance_no"], unique=True
    )

    op.create_table(
        "asset_maintenance_logs",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("asset_id", sa.BigInteger(), sa.ForeignKey("assets.id"), nullable=False),
        sa.Column("maintenance_type", sa.String(50), nullable=False),
        sa.Column("maintenance_date", sa.Date(), nullable=False),
        sa.Column("vendor", sa.String(200)),
        sa.Column("cost", sa.Numeric(12, 2)),
        sa.Column("description", sa.Text()),
        sa.Column("next_maintenance_date", sa.Date()),
        sa.Column("created_by", sa.BigInteger()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )


def downgrade() -> None:
    for table in (
        "asset_maintenance_logs",
        "approval_instances",
        "approval_flows",
        "audit_logs",
        "system_settings",
        "asset_transfer_logs",
        "purchase_requests",
        "assets",
        "users",
        "suppliers",
        "categories",
        "departments",
    ):
        op.drop_table(table)
    bind = op.get_bind()
    postgresql.ENUM(name="purchaserequeststatus").drop(bind, checkfirst=True)
    postgresql.ENUM(name="assetstatus").drop(bind, checkfirst=True)
