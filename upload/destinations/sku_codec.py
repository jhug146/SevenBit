from __future__ import annotations

import re

_MOD   = 1_000_000
_A     = 234_571
_B     = 517_834
_A_INV = pow(_A, -1, _MOD)


def encode_sku(sku: str) -> str:
    """SK-123456  →  1AF3C  (5-char hex wash code)"""
    n = int(sku.split("-", 1)[-1])
    m = (_A * n + _B) % _MOD
    return format(m, "05X")


def decode_sku(hex_code: str) -> str:
    """1AF3C  →  SK-123456"""
    m = int(hex_code, 16)
    n = (_A_INV * (m - _B)) % _MOD
    return f"SK-{n:06d}"


def sku_to_code(text: str) -> str | None:
    """encode_sku for typed input: the prefix is optional and, as in encode_sku, ignored (SK-, SL-).
    None if it isn't a SKU."""
    match = re.fullmatch(r"(?:[A-Z]{2}-)?([0-9]{1,6})", text.strip(), re.IGNORECASE)
    return encode_sku(match[1]) if match else None


def code_to_sku(text: str) -> str | None:
    """decode_sku for typed input: a leading # is allowed. None if no SKU has this code."""
    match = re.fullmatch(r"#?([0-9A-F]{5})", text.strip(), re.IGNORECASE)
    return decode_sku(match[1]) if match and int(match[1], 16) < _MOD else None


def convert_lines(text: str, convert) -> tuple[str, int]:
    """Convert each line, keeping blank lines. Returns the result and how many lines failed (shown as ?)."""
    results = [convert(line) if line.strip() else "" for line in text.split("\n")]
    return "\n".join("?" if r is None else r for r in results), results.count(None)
