import pytest

from platform_core.strict_json import StrictJsonError, parse_json


@pytest.mark.parametrize(
    "payload",
    [
        b'{"nested":{"key":1,"key":2}}',
        b'{"value":NaN}',
        b'{"value":Infinity}',
        b'{"value":1e999}',
        b"{} {}",
        b'"\\ud800"',
        b'"\xff"',
    ],
)
def test_parser_rejects_malformed_json(payload: bytes) -> None:
    with pytest.raises(StrictJsonError):
        parse_json(payload)


def test_parser_enforces_byte_depth_and_node_limits() -> None:
    assert parse_json(b"[1,2]", max_bytes=5, max_depth=2, max_nodes=3) == [1, 2]
    with pytest.raises(StrictJsonError, match="byte limit"):
        parse_json(b"[1,2]", max_bytes=4)
    with pytest.raises(StrictJsonError, match="structure limit"):
        parse_json(b"[[1]]", max_depth=2)
    with pytest.raises(StrictJsonError, match="node limit"):
        parse_json(b"[1,2]", max_nodes=2)
