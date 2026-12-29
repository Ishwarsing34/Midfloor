import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from uuid import UUID

from cryptography.fernet import Fernet

from .config import settings

_fernet = Fernet(settings.key_encryption_key)


@dataclass(frozen=True)
class Visitor:
    session_id: UUID
    role: str  # "visitor" can do everything in its session; "staff" cannot start calls or add keys


def _sign(body: str) -> str:
    mac = hmac.new(settings.session_secret.encode(), body.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).decode().rstrip("=")


def make_token(session_id: UUID, role: str, expires_at: float) -> str:
    raw = json.dumps({"s": str(session_id), "r": role, "e": int(expires_at)}).encode()
    body = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    return f"{body}.{_sign(body)}"


def read_token(token: str) -> Visitor | None:
    body, _, mac = token.partition(".")
    if not mac.isascii() or not hmac.compare_digest(mac, _sign(body)):
        return None
    data = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    return Visitor(UUID(data["s"]), data["r"]) if data["e"] > time.time() else None


def is_agent(token: str) -> bool:
    return hmac.compare_digest(token.encode(), settings.agent_service_token.encode())


def hash_ip(ip: str) -> str:
    return hmac.new(settings.session_secret.encode(), ip.encode(), hashlib.sha256).hexdigest()[:32]


def encrypt(key: str) -> bytes:
    return _fernet.encrypt(key.encode())


def decrypt(ciphertext: bytes) -> str:
    return _fernet.decrypt(bytes(ciphertext)).decode()
