"""ORM models for the AWS Marketplace identity link -- see migration c2d8e4f1a937.

`aws_marketplace_customers` is one AWS Marketplace buyer licence, identified the
way AWS says new integrations must identify it: CustomerAWSAccountId +
LicenseArn. It is NOT an Ally user. `founder_id` stays NULL until a signed-in
founder explicitly claims it, and once set it is never reassigned by the
application.

It records identity and ownership only. Whether the licence currently entitles
anyone to anything is a separate question (lifecycle events + entitlement sync,
not built yet), and nothing here grants access.

`aws_marketplace_registration_handles` is the short-lived, single-use capability
that carries a resolved registration from the AWS form POST to the founder's
link confirmation. Only a SHA-256 of the handle is stored; the handle itself
exists only in the buyer's HttpOnly cookie.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class AwsMarketplaceCustomer(Base):
    __tablename__ = "aws_marketplace_customers"
    __table_args__ = (
        UniqueConstraint("customer_aws_account_id", "license_arn",
                         name="uq_aws_marketplace_customers_account_license"),
        CheckConstraint("(founder_id IS NULL) = (linked_at IS NULL)",
                        name="ck_aws_marketplace_customers_link_pair"),
        Index("idx_aws_marketplace_customers_founder", "founder_id"),
    )

    customer_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    product_code: Mapped[str] = mapped_column(String(255), nullable=False)
    customer_aws_account_id: Mapped[str] = mapped_column(String(32), nullable=False)
    license_arn: Mapped[str] = mapped_column(String(2048), nullable=False)
    # Legacy field: not populated for new integrations. Kept if AWS sends it,
    # never used to identify anyone.
    customer_identifier: Mapped[str | None] = mapped_column(String(255), nullable=True)
    founder_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("founders.founder_id", ondelete="RESTRICT"), nullable=True)
    linked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Set once, atomically, when this licence let a first-time buyer past the
    # direct-signup capacity gate. Never cleared after a founder was created,
    # so one licence can never mint a second account that way.
    capacity_exemption_claimed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    first_registered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now())
    last_registered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now())
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now())


class AwsMarketplaceRegistrationHandle(Base):
    __tablename__ = "aws_marketplace_registration_handles"
    __table_args__ = (
        Index("uq_aws_marketplace_registration_handles_hash", "handle_hash", unique=True),
        Index("idx_aws_marketplace_registration_handles_customer", "customer_id"),
        Index("idx_aws_marketplace_registration_handles_expires", "expires_at"),
    )

    handle_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    customer_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("aws_marketplace_customers.customer_id", ondelete="CASCADE"),
        nullable=False)
    handle_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now())
