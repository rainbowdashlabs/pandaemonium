import uuid


def as_uuid(text: str | None) -> str | None:
    """The text as a UUID in canonical form, None if it is no UUID."""
    if not text:
        return None
    try:
        return str(uuid.UUID(text))
    except ValueError:
        return None
