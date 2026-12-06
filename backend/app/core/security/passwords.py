from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError


class PasswordPolicyError(ValueError):
    """Raised when a submitted password fails minimum or maximum length policy."""


class PasswordService:
    """Argon2id password hashing and constant-time verification service."""

    def __init__(
        self,
        *,
        min_length: int = 12,
        max_length: int = 1024,
        time_cost: int = 3,
        memory_cost_kib: int = 65536,
        parallelism: int = 2,
    ) -> None:
        self._min_length = min_length
        self._max_length = max_length
        self._hasher = PasswordHasher(
            time_cost=time_cost,
            memory_cost=memory_cost_kib,
            parallelism=parallelism,
            hash_len=32,
            salt_len=16,
            type=Type.ID,
        )
        # Precomputed dummy hash derived at construction time for constant-time unknown-user checks.
        self._dummy_hash = self._hasher.hash("MedSupply-Dummy-Timing-Guard-Passphrase")

    def validate_password_policy(self, plaintext_password: str) -> None:
        """Enforce documented min/max length bounds while allowing arbitrary passphrases."""
        if not isinstance(plaintext_password, str) or len(plaintext_password) < self._min_length:
            raise PasswordPolicyError(
                f"Password must be at least {self._min_length} characters long."
            )
        if len(plaintext_password) > self._max_length:
            raise PasswordPolicyError(f"Password cannot exceed {self._max_length} characters.")

    def hash_password(self, plaintext_password: str) -> str:
        """Validate length policy and hash with Argon2id (never returns or logs plaintext)."""
        self.validate_password_policy(plaintext_password)
        return self._hasher.hash(plaintext_password)

    def verify_password(self, password_hash: str, plaintext_password: str) -> bool:
        """Constant-time Argon2id verification; malformed hashes safely evaluate False."""
        if (
            not password_hash
            or not plaintext_password
            or len(plaintext_password) > self._max_length
        ):
            return False
        try:
            return self._hasher.verify(password_hash, plaintext_password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False

    def verify_dummy_timing(self, plaintext_password: str) -> None:
        """Execute an equivalent Argon2id check when username does not exist."""
        _ = self.verify_password(self._dummy_hash, plaintext_password)

    def needs_rehash(self, password_hash: str) -> bool:
        """Return True when stored Argon2id parameters lag current configured policy."""
        try:
            return self._hasher.check_needs_rehash(password_hash)
        except InvalidHashError:
            return True
