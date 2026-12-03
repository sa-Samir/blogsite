"""Helper for the success envelope (see Envelope in schemas.py).

Endpoints return  ok("Post created", post)  instead of  post.
The endpoint's response_model, e.g. Envelope[PostRead], then checks and
converts `data`, including turning database objects into JSON and
leaving out fields that aren't in the schema (like hashed_password).
"""

from typing import Any


def ok(message: str, data: Any = None) -> dict[str, Any]:
    return {"message": message, "data": data}
