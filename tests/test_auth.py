"""JWT configuration and expiry."""
from datetime import timedelta

import pytest
from jose import jwt, ExpiredSignatureError

from api import auth


def test_requires_secret(monkeypatch):
    """Invalid signing settings must not start the service."""
    monkeypatch.delenv("SECRET_KEY")
    with pytest.raises(ValueError, match="SECRET_KEY"):
        auth.signing_key()
    for invalid in ("", " ", "your_jwt_secret_key", "x" * 32):
        monkeypatch.setenv("SECRET_KEY", invalid)
        with pytest.raises(ValueError, match="SECRET_KEY"):
            auth.signing_key()


def test_expiry():
    """Verify expiration with an isolated key."""
    token = auth.create_access_token({"sub": "fixture"}, timedelta(seconds=-60))
    with pytest.raises(ExpiredSignatureError):
        jwt.decode(token, auth.SECRET_KEY, algorithms=[auth.ALGORITHM])
    fresh = auth.create_access_token({"sub": "fixture"})
    assert jwt.decode(fresh, auth.SECRET_KEY, algorithms=[auth.ALGORITHM])["sub"] == "fixture"
