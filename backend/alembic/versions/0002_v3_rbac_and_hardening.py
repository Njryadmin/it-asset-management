"""v3: RBAC, session security, exact money, date warranty, indexes, settings singleton

Revision ID: 0002_v3_rbac_and_hardening
Revises: 0001_baseline
Create Date: 2026-12-25
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002_v3_rbac_and_hardening"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def _index(name: str, table: str, columns: list[str], unique: bool = False) -> None:
    op.execute(
        f'CREATE INDEX IF NOT EXISTS "{name}" ON "{table}" '
        f'({", ".join(f"""\"{c}\"""" for c in columns)})'
        + (" WHERE false" if False else "")
    )


def upgrade() -> None:
    # ---------------- new tables ----------------
    op.create_table(
        "sequences",
        sa.Column("name", sa.String(100), primary_key=True),
        sa.Column("value", sa.BigInteger(), nullable=False, server_default="0"),
    )

    op.create_table(
        "roles",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(50), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("permissions", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("is_builtin", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_roles_code", "roles", ["code"], unique=True)

    op.create_table(
        "user_roles",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "role_id",
            sa.Integer(),
            sa.ForeignKey("roles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("scope_type", sa.String(20), nullable=False, server_default="global"),
        sa.Column("scope_id", sa.Integer(), sa.ForeignKey("departments.id", ondelete="CASCADE")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("user_id", "role_id", "scope_type", "scope_id", name="uq_user_role_scope"),
    )
    op.create_index("ix_user_roles_user_id", "user_roles", ["user_id"])
    op.create_index("ix_user_roles_role_id", "user_roles", ["role_id"])
    op.create_index("ix_user_roles_scope_id", "user_roles", ["scope_id"])

    # ---------------- users: session security + soft delete ----------------
    op.add_column(
        "users",
        sa.Column("token_version", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column("users", sa.Column("last_login_at", sa.DateTime(timezone=True)))
    op.add_column(
        "users",
        sa.Column("failed_login_attempts", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column("users", sa.Column("locked_until", sa.DateTime(timezone=True)))
    op.add_column("users", sa.Column("deleted_at", sa.DateTime(timezone=True)))

    op.execute("UPDATE users SET is_active = true WHERE is_active IS NULL")
    op.execute("UPDATE users SET is_superuser = false WHERE is_superuser IS NULL")
    op.execute("UPDATE users SET password_change_required = true WHERE password_change_required IS NULL")
    op.execute("ALTER TABLE users ALTER COLUMN is_active SET DEFAULT true")
    op.execute("ALTER TABLE users ALTER COLUMN is_active SET NOT NULL")
    op.execute("ALTER TABLE users ALTER COLUMN is_superuser SET DEFAULT false")
    op.execute("ALTER TABLE users ALTER COLUMN is_superuser SET NOT NULL")
    op.execute("ALTER TABLE users ALTER COLUMN password_change_required SET DEFAULT true")
    op.execute("ALTER TABLE users ALTER COLUMN password_change_required SET NOT NULL")

    # ---------------- exact money + date warranty ----------------
    op.execute(
        "ALTER TABLE assets ALTER COLUMN purchase_price TYPE numeric(14,2) "
        "USING purchase_price::numeric(14,2)"
    )
    op.execute(
        "ALTER TABLE assets ALTER COLUMN salvage_rate TYPE numeric(6,2) "
        "USING salvage_rate::numeric(6,2)"
    )
    op.execute(
        "ALTER TABLE assets ALTER COLUMN warranty_expire_date TYPE date "
        "USING warranty_expire_date::date"
    )
    op.execute(
        "ALTER TABLE purchase_requests ALTER COLUMN estimated_price TYPE numeric(14,2) "
        "USING estimated_price::numeric(14,2)"
    )
    op.execute(
        "ALTER TABLE purchase_requests ALTER COLUMN actual_price TYPE numeric(14,2) "
        "USING actual_price::numeric(14,2)"
    )
    op.execute("ALTER TABLE purchase_requests ALTER COLUMN quantity SET DEFAULT 1")
    op.execute("UPDATE purchase_requests SET quantity = 1 WHERE quantity IS NULL")
    op.execute("ALTER TABLE purchase_requests ALTER COLUMN quantity SET NOT NULL")

    # suppliers.is_active was nullable in v2.0.1; the model now requires a value.
    op.execute("UPDATE suppliers SET is_active = true WHERE is_active IS NULL")
    op.execute("ALTER TABLE suppliers ALTER COLUMN is_active SET DEFAULT true")
    op.execute("ALTER TABLE suppliers ALTER COLUMN is_active SET NOT NULL")

    # Redundant with the primary key, and no longer declared by the model.
    op.execute('DROP INDEX IF EXISTS "ix_system_settings_id"')

    # ---------------- indexes for joins, filters and audit queries ----------------
    for name, table, columns in [
        ("ix_assets_category_id", "assets", ["category_id"]),
        ("ix_assets_supplier_id", "assets", ["supplier_id"]),
        ("ix_assets_department_id", "assets", ["department_id"]),
        ("ix_assets_assigned_to", "assets", ["assigned_to"]),
        ("ix_assets_status", "assets", ["status"]),
        ("ix_assets_deleted_at", "assets", ["deleted_at"]),
        ("ix_assets_warranty_expire_date", "assets", ["warranty_expire_date"]),
        ("ix_assets_region", "assets", ["region"]),
        ("ix_assets_importance_level", "assets", ["importance_level"]),
        ("ix_users_department_id", "users", ["department_id"]),
        ("ix_users_deleted_at", "users", ["deleted_at"]),
        ("ix_categories_parent_id", "categories", ["parent_id"]),
        ("ix_departments_parent_id", "departments", ["parent_id"]),
        ("ix_purchase_requests_requester_id", "purchase_requests", ["requester_id"]),
        ("ix_purchase_requests_status", "purchase_requests", ["status"]),
        ("ix_purchase_requests_category_id", "purchase_requests", ["category_id"]),
        ("ix_purchase_requests_supplier_id", "purchase_requests", ["supplier_id"]),
        ("ix_asset_transfer_logs_asset_id", "asset_transfer_logs", ["asset_id"]),
        ("ix_asset_transfer_logs_from_user_id", "asset_transfer_logs", ["from_user_id"]),
        ("ix_asset_transfer_logs_to_user_id", "asset_transfer_logs", ["to_user_id"]),
        ("ix_asset_transfer_logs_operator_id", "asset_transfer_logs", ["operator_id"]),
        ("ix_asset_maintenance_logs_asset_id", "asset_maintenance_logs", ["asset_id"]),
        ("ix_asset_maintenance_logs_next_date", "asset_maintenance_logs", ["next_maintenance_date"]),
        ("ix_audit_logs_created_at", "audit_logs", ["created_at"]),
        ("ix_audit_logs_biz", "audit_logs", ["biz_type", "biz_id"]),
        ("ix_audit_logs_actor_id", "audit_logs", ["actor_id"]),
        ("ix_approval_instances_biz", "approval_instances", ["biz_type", "biz_id"]),
        ("ix_approval_instances_applicant", "approval_instances", ["applicant_id"]),
        ("ix_approval_instances_status", "approval_instances", ["status"]),
        ("ix_approval_instances_flow_id", "approval_instances", ["flow_id"]),
    ]:
        op.create_index(name, table, columns, if_not_exists=True)

    # ---------------- system settings singleton ----------------
    op.execute("DELETE FROM system_settings WHERE id <> 1")
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'ck_system_settings_singleton'
            ) THEN
                ALTER TABLE system_settings
                ADD CONSTRAINT ck_system_settings_singleton CHECK (id = 1);
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE system_settings DROP CONSTRAINT IF EXISTS ck_system_settings_singleton"
    )
    op.execute("ALTER TABLE suppliers ALTER COLUMN is_active DROP NOT NULL")
    op.execute("ALTER TABLE suppliers ALTER COLUMN is_active DROP DEFAULT")
    op.execute('CREATE INDEX IF NOT EXISTS "ix_system_settings_id" ON system_settings (id)')
    for name in [
        "ix_approval_instances_flow_id", "ix_approval_instances_status",
        "ix_approval_instances_applicant", "ix_approval_instances_biz",
        "ix_audit_logs_actor_id", "ix_audit_logs_biz", "ix_audit_logs_created_at",
        "ix_asset_maintenance_logs_next_date", "ix_asset_maintenance_logs_asset_id",
        "ix_asset_transfer_logs_operator_id", "ix_asset_transfer_logs_to_user_id",
        "ix_asset_transfer_logs_from_user_id", "ix_asset_transfer_logs_asset_id",
        "ix_purchase_requests_supplier_id", "ix_purchase_requests_category_id",
        "ix_purchase_requests_status", "ix_purchase_requests_requester_id",
        "ix_departments_parent_id", "ix_categories_parent_id",
        "ix_users_deleted_at", "ix_users_department_id",
        "ix_assets_importance_level", "ix_assets_region",
        "ix_assets_warranty_expire_date", "ix_assets_deleted_at",
        "ix_assets_status", "ix_assets_assigned_to", "ix_assets_department_id",
        "ix_assets_supplier_id", "ix_assets_category_id",
    ]:
        op.execute(f'DROP INDEX IF EXISTS "{name}"')

    op.execute("ALTER TABLE assets ALTER COLUMN warranty_expire_date TYPE timestamptz")
    op.execute("ALTER TABLE assets ALTER COLUMN purchase_price TYPE double precision")
    op.execute("ALTER TABLE assets ALTER COLUMN salvage_rate TYPE double precision")
    op.execute("ALTER TABLE purchase_requests ALTER COLUMN estimated_price TYPE double precision")
    op.execute("ALTER TABLE purchase_requests ALTER COLUMN actual_price TYPE double precision")

    for column in ("token_version", "last_login_at", "failed_login_attempts", "locked_until", "deleted_at"):
        op.drop_column("users", column)

    op.drop_table("user_roles")
    op.drop_table("roles")
    op.drop_table("sequences")
