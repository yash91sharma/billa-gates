"""In-memory authentication runtime state attached to `app.state.auth`."""

from dataclasses import dataclass, field

from app.auth.limit import LoginLimit, WindowLimit
from app.auth.passkeys import PasskeyChallenges
from app.auth.setup_token import SetupToken


@dataclass
class AuthRuntime:
    setup_token: SetupToken = field(default_factory=lambda: SetupToken(None))
    login_limit: LoginLimit = field(default_factory=LoginLimit)
    passkey_begin_limit: WindowLimit = field(default_factory=WindowLimit)
    passkey_challenges: PasskeyChallenges = field(default_factory=PasskeyChallenges)
