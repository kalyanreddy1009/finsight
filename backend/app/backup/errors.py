"""The one error type of the backup package."""


class BackupError(Exception):
    """A backup, verify or restore step failed; the message says what a person can do about it.

    Messages never include key material.
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def os_reason(exc: OSError) -> str:
    """The operating system's reason without the file path."""
    return exc.strerror or type(exc).__name__
