"""/api/passkeys: list, register, and delete admin WebAuthn passkeys."""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Path, Request
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints

from app.api.deps import AuthRuntimeDep, SessionFactoryDep
from app.auth.admin import load_admin
from app.auth.passkeys import (
    PasskeyError,
    PasskeyExistsError,
    PasskeyItem,
    PasskeyLimitError,
    begin_registration,
    delete_passkey,
    finish_registration,
    list_passkeys,
    rp_id_from_host,
    webauthn_origin,
)
from app.core.logging import get_logger, log_call

logger = get_logger(__name__)
router = APIRouter(prefix="/passkeys", tags=["passkeys"])


def _strip_text(value: object) -> object:
    return value.strip() if isinstance(value, str) else value


PasskeyLabel = Annotated[
    str, BeforeValidator(_strip_text), StringConstraints(min_length=1, max_length=64)
]
TransportName = Annotated[str, StringConstraints(min_length=1, max_length=32)]
RequirementLevel = Literal["discouraged", "preferred", "required"]
PasskeyId = Annotated[int, Path(ge=1, le=1_000_000_000)]


class PasskeyDescriptorOut(BaseModel):
    id: str
    type: Literal["public-key"]
    transports: list[str] = Field(default_factory=list)


class PasskeyRpOut(BaseModel):
    id: str
    name: str


class PasskeyUserOut(BaseModel):
    id: str
    name: str
    displayName: str


class PasskeyPubKeyParamOut(BaseModel):
    type: Literal["public-key"]
    alg: int


class PasskeyAuthenticatorSelectionOut(BaseModel):
    residentKey: RequirementLevel
    requireResidentKey: bool
    userVerification: RequirementLevel


class PasskeyRegisterOptionsOut(BaseModel):
    rp: PasskeyRpOut
    user: PasskeyUserOut
    challenge: str
    pubKeyCredParams: list[PasskeyPubKeyParamOut]
    timeout: int
    excludeCredentials: list[PasskeyDescriptorOut]
    authenticatorSelection: PasskeyAuthenticatorSelectionOut
    attestation: str


class PasskeyLoginOptionsOut(BaseModel):
    challenge: str
    timeout: int
    rpId: str
    allowCredentials: list[PasskeyDescriptorOut]
    userVerification: RequirementLevel


class RegistrationResponseIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    clientDataJSON: str = Field(min_length=1, max_length=8192)
    attestationObject: str = Field(min_length=1, max_length=16384)
    transports: list[TransportName] | None = Field(default=None, max_length=16)


class RegistrationCredentialIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str = Field(min_length=1, max_length=1024)
    rawId: str = Field(min_length=1, max_length=1024)
    type: Literal["public-key"]
    authenticatorAttachment: str | None = Field(default=None, max_length=32)
    response: RegistrationResponseIn


class AuthenticationResponseIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    clientDataJSON: str = Field(min_length=1, max_length=8192)
    authenticatorData: str = Field(min_length=1, max_length=4096)
    signature: str = Field(min_length=1, max_length=2048)
    userHandle: str | None = Field(default=None, max_length=256)


class AuthenticationCredentialIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str = Field(min_length=1, max_length=1024)
    rawId: str = Field(min_length=1, max_length=1024)
    type: Literal["public-key"]
    authenticatorAttachment: str | None = Field(default=None, max_length=32)
    response: AuthenticationResponseIn


class PasskeyRegisterFinishIn(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    label: PasskeyLabel
    credential: RegistrationCredentialIn


class PasskeyOut(BaseModel):
    id: int
    credential_id: str
    label: str
    rp_id: str
    backed_up: bool
    created_at: datetime
    last_used_at: datetime | None


class PasskeyStateOut(BaseModel):
    rp_id: str | None
    user_id: str
    passkeys: list[PasskeyOut]


def _passkey_out(item: PasskeyItem) -> PasskeyOut:
    return PasskeyOut(
        id=item.id,
        credential_id=item.credential_id,
        label=item.label,
        rp_id=item.rp_id,
        backed_up=item.backed_up,
        created_at=item.created_at,
        last_used_at=item.last_used_at,
    )


@router.get("", response_model=PasskeyStateOut)
@log_call
async def get_passkey_state(
    request: Request, factory: SessionFactoryDep
) -> PasskeyStateOut:
    admin = await load_admin(factory)
    if admin is None:
        raise HTTPException(status_code=409, detail="Set up the admin first")
    items = await list_passkeys(factory)
    return PasskeyStateOut(
        rp_id=rp_id_from_host(request.headers.get("host")),
        user_id=admin.passkey_user_id,
        passkeys=[_passkey_out(item) for item in items],
    )


@router.post("/begin", response_model=PasskeyRegisterOptionsOut)
@log_call
async def register_passkey_begin(
    request: Request,
    factory: SessionFactoryDep,
    runtime: AuthRuntimeDep,
) -> PasskeyRegisterOptionsOut:
    admin = await load_admin(factory)
    if admin is None:
        raise HTTPException(status_code=409, detail="Set up the admin first")
    try:
        rp_id, expected_origin = webauthn_origin(
            request.headers.get("origin"), request.headers.get("host")
        )
        options = await begin_registration(
            factory,
            runtime.passkey_challenges,
            admin.passkey_user_id,
            rp_id,
            expected_origin,
        )
    except PasskeyLimitError as error:
        raise HTTPException(status_code=409, detail=str(error)) from None
    except PasskeyError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    return PasskeyRegisterOptionsOut.model_validate(options)


@router.post("/finish", status_code=201, response_model=PasskeyOut)
@log_call
async def register_passkey_finish(
    body: PasskeyRegisterFinishIn,
    factory: SessionFactoryDep,
    runtime: AuthRuntimeDep,
) -> PasskeyOut:
    try:
        item = await finish_registration(
            factory,
            runtime.passkey_challenges,
            body.credential.model_dump(exclude_none=True),
            body.label,
        )
    except (PasskeyLimitError, PasskeyExistsError) as error:
        raise HTTPException(status_code=409, detail=str(error)) from None
    except PasskeyError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    logger.info("passkey registered id=%d rp_id=%s", item.id, item.rp_id)
    return _passkey_out(item)


@router.delete("/{passkey_id}", status_code=204)
@log_call
async def remove_passkey(passkey_id: PasskeyId, factory: SessionFactoryDep) -> None:
    if not await delete_passkey(factory, passkey_id):
        raise HTTPException(status_code=404, detail="Passkey not found")
    logger.info("passkey removed id=%d", passkey_id)
