from app.core.security import decrypt_token, encrypt_token, hash_password, verify_password


def test_password():
    value = hash_password("secret")
    assert value != "secret" and verify_password("secret", value)


def test_encryption_roundtrip():
    encrypted = encrypt_token("123:telegram-token")
    assert "telegram-token" not in encrypted
    assert decrypt_token(encrypted) == "123:telegram-token"
