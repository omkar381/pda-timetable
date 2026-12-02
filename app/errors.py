"""Small exception types shared by modules (kept here so importing them is cheap)."""


class ImportErrors(Exception):
    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors[:5]))
        self.errors = errors
