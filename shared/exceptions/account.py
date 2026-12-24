from shared.exceptions.base import AIAgentError


class AccountError(AIAgentError):
    """Something about signing in or who may see what."""


class SignInError(AccountError):
    """Wrong email or password, or nobody is signed in. Never says which."""


class TooManyAttemptsError(AccountError):
    """Too many wrong passwords in a short time."""


class NotAllowedError(AccountError):
    """Signed in, and this needs an administrator."""


class AccountStoreError(AccountError):
    """The accounts could not be read, so nobody can be let in."""
