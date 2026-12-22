from upload.destinations.sku_codec import encode_sku, decode_sku, sku_to_code, code_to_sku, convert_lines


# Known value: SK-000001 → "B7B15"  (234571*1 + 517834 = 752405 = 0xB7B15)
def test_encode_known_value():
    assert encode_sku("SK-000001") == "B7B15"


def test_decode_known_value():
    assert decode_sku("B7B15") == "SK-000001"


def test_roundtrip_single():
    assert decode_sku(encode_sku("SK-123456")) == "SK-123456"


def test_roundtrip_zero():
    assert decode_sku(encode_sku("SK-000000")) == "SK-000000"


def test_roundtrip_max():
    assert decode_sku(encode_sku("SK-999999")) == "SK-999999"


def test_typed_sku_formats():
    assert [sku_to_code(s) for s in ("SK-000001", " sk-000001 ", "SL-000001", "1")] == ["B7B15"] * 4


def test_typed_code_formats():
    assert [code_to_sku(c) for c in ("B7B15", "#b7b15 ")] == ["SK-000001"] * 2


def test_typed_input_rejected():
    assert [sku_to_code(s) for s in ("hello", "SK-1234567", "-5")] == [None] * 3
    # FFFFF is valid hex but above the highest possible code
    assert [code_to_sku(c) for c in ("B7B1", "GGGGG", "FFFFF")] == [None] * 3


def test_convert_lines_keeps_blanks_and_marks_failures():
    assert convert_lines("SK-000001\n\nbad\n", sku_to_code) == ("B7B15\n\n?\n", 1)
