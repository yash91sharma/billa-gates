"""/api/passkeys: list, register, and delete admin WebAuthn passkeys."""

from fastapi import APIRouter, HTTPException, Request

from app.api.deps import AuthRuntimeDep, SessionFactoryDep
from app.api.schemas.passkeys import (
    AuthenticationCredentialIn,
    AuthenticationResponseIn,
    PasskeyAuthenticatorSelectionOut,
    PasskeyDescriptorOut,
    PasskeyId,
    PasskeyLabel,
    PasskeyLoginOptionsOut,
    PasskeyOut,
    PasskeyPubKeyParamOut,
    PasskeyRegisterFinishIn,
    PasskeyRegisterOptionsOut,
    PasskeyRpOut,
    PasskeyStateOut,
    PasskeyUserOut,
    RegistrationCredentialIn,
    RegistrationResponseIn,
    RequirementLevel,
    TransportName,
)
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

__all__ = [
    "AuthenticationCredentialIn",
    "AuthenticationResponseIn",
    "PasskeyAuthenticatorSelectionOut",
    "PasskeyDescriptorOut",
    "PasskeyId",
    "PasskeyLabel",
    "PasskeyLoginOptionsOut",
    "PasskeyOut",
    "PasskeyPubKeyParamOut",
    "PasskeyRegisterFinishIn",
    "PasskeyRegisterOptionsOut",
    "PasskeyRpOut",
    "PasskeyStateOut",
    "PasskeyUserOut",
    "RegistrationCredentialIn",
    "RegistrationResponseIn",
    "RequirementLevel",
    "TransportName",
    "router",
]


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
