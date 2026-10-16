"""Errors for the founder-facing link API. All AppError, so they render as the
app's standard {"error", "message", "request_id"} body. None of them carries an
AWS identifier or the registration handle."""

from __future__ import annotations

from fastapi import status

from app.middleware.error_handler import AppError


class RegistrationNotFoundError(AppError):
    """No registration cookie, or it names no handle we issued."""

    def __init__(self):
        super().__init__(
            "We couldn't find an AWS Marketplace registration in this browser. "
            "Open GoXL Ally from your AWS Marketplace subscription and try again.",
            status_code=status.HTTP_404_NOT_FOUND)


class RegistrationExpiredError(AppError):
    """The handle exists but is past its expiry, or was already used."""

    def __init__(self):
        super().__init__(
            "This AWS Marketplace registration link has expired or was already used. "
            "Open GoXL Ally from your AWS Marketplace subscription to start again.",
            status_code=status.HTTP_410_GONE)


class MarketplaceAccountAlreadyLinkedError(AppError):
    """The licence is owned by a different founder. Never reassigned silently."""

    def __init__(self):
        super().__init__(
            "This AWS Marketplace subscription is already linked to a different GoXL Ally "
            "account. Sign in with that account, or contact support to move it.",
            status_code=status.HTTP_409_CONFLICT)


class LinkConfirmationRequiredError(AppError):
    def __init__(self):
        super().__init__("Confirm that you want to link this AWS Marketplace subscription.",
                         status_code=status.HTTP_400_BAD_REQUEST)
