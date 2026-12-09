"""Pydantic schemas for /api/push endpoints."""

from datetime import datetime
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.api.schemas.base import PositiveId, StrippedLabel
from app.services.webpush import (
    MAX_ENDPOINT_LENGTH,
    WebPushError,
    validate_subscription_keys,
)

DeviceLabel = StrippedLabel
SubscriptionId = PositiveId


class SubscriptionKeysIn(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    p256dh: str = Field(max_length=256)
    auth: str = Field(max_length=128)

    @model_validator(mode="after")
    def _check_keys(self) -> Self:
        try:
            validate_subscription_keys(self.p256dh, self.auth)
        except WebPushError as error:
            raise ValueError(str(error)) from None
        return self


class SubscriptionIn(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    endpoint: str = Field(min_length=1, max_length=MAX_ENDPOINT_LENGTH)
    keys: SubscriptionKeysIn
    label: DeviceLabel


class PushSubscriptionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    endpoint_hash: str
    label: str
    created_at: datetime


class PushStateOut(BaseModel):
    vapid_public_key: str
    subscriptions: list[PushSubscriptionOut]
