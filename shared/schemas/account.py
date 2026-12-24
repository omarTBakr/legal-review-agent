from dataclasses import dataclass


@dataclass(frozen=True)
class Account:
    """Somebody who can sign in. Never carries the password or its hash."""

    id: str
    email: str
    name: str = ""
    is_admin: bool = False

    def to_dict(self) -> dict:
        return {"id": self.id, "email": self.email, "name": self.name, "is_admin": self.is_admin}


# a script holding API_KEY: it is not a person, and sees everything
SERVICE = Account(id="", email="", name="API key", is_admin=True)
