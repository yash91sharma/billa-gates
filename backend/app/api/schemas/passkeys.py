"""Pydantic schemas for /api/passkeys WebAuthn endpoints."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.api.schemas.base import PositiveId, StrippedLabel

PasskeyLabel = StrippedLabel
TransportName = Annotated[str, StringConstraints(min_length=1, max_length=32)]
RequirementLevel = Literal["discouraged", "preferred", "required"]
PasskeyId = PositiveId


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
