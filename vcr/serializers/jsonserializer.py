import json
from collections.abc import Iterator

from ..util import _join_body_chunks


def deserialize(cassette_string):
    return json.loads(cassette_string)


def _body_text(body):
    # Request.body gives back a file or an iterator when the request was sent
    # with one. JSON has no type for those, so store the text of the body.
    if hasattr(body, "read"):
        content = body.read()
    elif isinstance(body, Iterator):
        content = _join_body_chunks(body)
    else:
        raise TypeError(f"Object of type {type(body).__name__} is not JSON serializable")
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError:
        raise TypeError("The body is not valid UTF-8") from None


def serialize(cassette_dict):
    error_message = (
        "Does this HTTP interaction contain binary data? "
        "If so, use a different serializer (like the yaml serializer) "
        "for this request?"
    )

    try:
        return json.dumps(cassette_dict, indent=4, default=_body_text) + "\n"
    except TypeError:
        raise TypeError(error_message) from None
