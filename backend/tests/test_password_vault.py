import pytest

from app.ingestion.password_vault import PDFPasswordVault, StatementSecurityAndDriftError

MASTER_KEY = bytes(range(32))
OTHER_KEY = bytes(range(1, 33))
USER_PASSWORD = "statement-secret-123"


def test_encrypted_password_round_trips_through_vault():
    # Arrange
    vault = PDFPasswordVault(MASTER_KEY)

    # Act
    encrypted = vault.encrypt_password_rule(USER_PASSWORD)
    decrypted = vault.decrypt_password_rule(encrypted)

    # Assert
    assert decrypted == USER_PASSWORD


def test_two_encryptions_of_same_password_produce_different_ciphertexts():
    # Arrange
    vault = PDFPasswordVault(MASTER_KEY)

    # Act
    first = vault.encrypt_password_rule(USER_PASSWORD)
    second = vault.encrypt_password_rule(USER_PASSWORD)

    # Assert
    assert first != second
    assert vault.decrypt_password_rule(first) == vault.decrypt_password_rule(second) == USER_PASSWORD


def test_decrypting_with_wrong_key_raises_without_leaking_password():
    # Arrange
    encrypted = PDFPasswordVault(MASTER_KEY).encrypt_password_rule(USER_PASSWORD)
    wrong_key_vault = PDFPasswordVault(OTHER_KEY)

    # Act / Assert
    with pytest.raises(StatementSecurityAndDriftError, match="PASSWORD_RULE_DECRYPTION_FAILED") as exc_info:
        wrong_key_vault.decrypt_password_rule(encrypted)
    assert USER_PASSWORD not in str(exc_info.value)


def test_tampered_ciphertext_raises_decryption_failed():
    # Arrange
    vault = PDFPasswordVault(MASTER_KEY)
    encrypted = vault.encrypt_password_rule(USER_PASSWORD)
    last_nibble = encrypted[-1]
    tampered = encrypted[:-1] + ("0" if last_nibble != "0" else "1")

    # Act / Assert
    with pytest.raises(StatementSecurityAndDriftError, match="PASSWORD_RULE_DECRYPTION_FAILED"):
        vault.decrypt_password_rule(tampered)


def test_malformed_hex_raises_decryption_failed():
    # Arrange
    vault = PDFPasswordVault(MASTER_KEY)

    # Act / Assert
    with pytest.raises(StatementSecurityAndDriftError, match="PASSWORD_RULE_DECRYPTION_FAILED"):
        vault.decrypt_password_rule("not-hex-at-all")


def test_master_key_of_wrong_length_raises_value_error():
    # Arrange
    short_key = bytes(16)

    # Act / Assert
    with pytest.raises(ValueError, match="32 bytes"):
        PDFPasswordVault(short_key)
