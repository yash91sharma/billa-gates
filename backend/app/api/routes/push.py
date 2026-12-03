"""/api/push: VAPID public key, device subscriptions, and test notification."""

from datetime import datetime
from typing import Annotated, Self

from fastapi import APIRouter, HTTPException, Path
from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from app.api.deps import SessionFactoryDep
from app.core import config as config_module
from app.core.crypto import SecretKeyError
from app.core.logging import get_logger, log_call
from app.services.push import (
    MAX_SUBSCRIPTIONS,
    PushMessage,
    SubscriptionItem,
    SubscriptionLimitError,
    delete_subscription,
    get_or_create_vapid,
    list_subscriptions,
    save_subscription,
    send_all,
)
from app.services.webpush import (
    MAX_ENDPOINT_LENGTH,
    WebPushError,
    is_valid_push_endpoint,
    validate_subscription_keys,
)

logger = get_logger(__name__)
router = APIRouter(prefix="/push", tags=["push"])


def _strip_text(value: object) -> object:
    return value.strip() if isinstance(value, str) else value


DeviceLabel = Annotated[
    str, BeforeValidator(_strip_text), StringConstraints(min_length=1, max_length=64)
]
SubscriptionId = Annotated[int, Path(ge=1, le=1_000_000_000)]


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
    id: int
    endpoint_hash: str
    label: str
    created_at: datetime


class PushStateOut(BaseModel):
    vapid_public_key: str
    subscriptions: list[PushSubscriptionOut]


def _sub_out(item: SubscriptionItem) -> PushSubscriptionOut:
    return PushSubscriptionOut(
        id=item.id,
        endpoint_hash=item.endpoint_hash,
        label=item.label,
        created_at=item.created_at,
    )


@router.get("", response_model=PushStateOut)
@log_call
async def get_push_state(factory: SessionFactoryDep) -> PushStateOut:
    try:
        vapid = await get_or_create_vapid(factory, config_module.settings.bg_secret_key)
    except SecretKeyError as error:
        logger.error("cannot open VAPID private key: %s", error)
        raise HTTPException(
            status_code=500,
            detail="Cannot read the VAPID key. Check BG_SECRET_KEY.",
        ) from None
    items = await list_subscriptions(factory)
    return PushStateOut(
        vapid_public_key=vapid.public_key,
        subscriptions=[_sub_out(item) for item in items],
    )


@router.post("/subscriptions", status_code=201, response_model=PushSubscriptionOut)
@log_call
async def add_subscription(
    body: SubscriptionIn, factory: SessionFactoryDep
) -> PushSubscriptionOut:
    cfg = config_module.settings
    if not is_valid_push_endpoint(body.endpoint, cfg.bg_push_test_url):
        raise HTTPException(
            status_code=400, detail="Give a valid Web Push endpoint URL."
        )
    try:
        item = await save_subscription(
            factory,
            body.endpoint,
            body.keys.p256dh,
            body.keys.auth,
            body.label,
            cfg.bg_secret_key,
        )
    except SubscriptionLimitError:
        raise HTTPException(
            status_code=409,
            detail=f"At most {MAX_SUBSCRIPTIONS} devices can subscribe.",
        ) from None
    logger.info("push subscription saved id=%d", item.id)
    return _sub_out(item)


@router.delete("/subscriptions/{subscription_id}", status_code=204)
@log_call
async def remove_subscription(
    subscription_id: SubscriptionId, factory: SessionFactoryDep
) -> None:
    if not await delete_subscription(factory, subscription_id):
        raise HTTPException(status_code=404, detail="Subscription not found")
    logger.info("push subscription removed id=%d", subscription_id)


@router.post("/test", status_code=204)
@log_call
async def send_test_push(factory: SessionFactoryDep) -> None:
    status = await send_all(
        PushMessage(
            title="Billa-Gates Test",
            body="Web Push notifications are working.",
            path="/settings",
            priority="default",
        ),
        factory,
    )
    if status == "no_subscriptions":
        raise HTTPException(
            status_code=400, detail="Enable notifications on a device first."
        )
    if status == "failed":
        raise HTTPException(
            status_code=502, detail="No device accepted the test notification."
        )
