"""Safe errors for the offline preparation workflow."""


class TaskError(ValueError):
    def __init__(self, code: str, message: str, *, exit_code: int = 2) -> None:
        super().__init__(message)
        self.code = code
        self.exit_code = exit_code
