from __future__ import annotations

from sqlalchemy import BigInteger, Column, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func

from app.core.database import Base


class ApprovalInstance(Base):
    __tablename__ = "approval_instances"
    __table_args__ = (
        Index("ix_approval_instances_biz", "biz_type", "biz_id"),
        Index("ix_approval_instances_applicant", "applicant_id"),
        Index("ix_approval_instances_status", "status"),
    )

    id = Column(BigInteger, primary_key=True)
    flow_id = Column(BigInteger, ForeignKey("approval_flows.id"), index=True)
    instance_no = Column(String(100), nullable=False, unique=True, index=True)  # APR-2026-00001
    biz_type = Column(String(50), nullable=False)
    biz_id = Column(BigInteger, nullable=False)
    applicant_id = Column(BigInteger)
    applicant_name = Column(String(200))
    current_step = Column(Integer, default=1)
    status = Column(String(30), default="pending")  # pending/approved/rejected
    approval_chain = Column(JSONB, default=[])
    total_steps = Column(Integer)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
