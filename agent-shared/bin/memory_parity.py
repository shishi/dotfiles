from hashlib import sha256


_PAGE = 4096
_BLOCK = 16 * _PAGE


def _parity(data: bytes) -> bytes:
    if len(data) <= 2 * _PAGE:
        return data
    parity = 0
    for start in range(0, len(data), 2 * _PAGE):
        parity ^= int.from_bytes(data[start:start + 2 * _PAGE], "little")
    return parity.to_bytes(2 * _PAGE, "little")


def _checksums(data: bytes) -> bytes:
    if len(data) <= _BLOCK:
        return b""
    return b"".join(sha256(data[i:i + _BLOCK]).digest() for i in range(0, len(data), _BLOCK))


def protect(data: bytes) -> bytes:
    return sha256(data).digest() + _checksums(data) + _parity(data)


def recover(data: bytes, protection: bytes) -> bytes:
    digest = protection[:32]
    if sha256(data).digest() == digest:
        return data

    checksums = _checksums(data)
    first = 0
    for i in range(0, len(checksums), 32):
        if checksums[i:i + 32] != protection[32 + i:64 + i]:
            first = i // 32 * _BLOCK
            break

    # 連続する 4096 バイトが壊れても、偶数・奇数の各組で壊れるのは最大 1 ページ。
    parity = protection[32 + len(checksums):]
    delta = bytes(a ^ b for a, b in zip(_parity(data), parity, strict=True))
    candidate = bytearray(data)
    for start in range(first, min(first + _BLOCK, len(data)), _PAGE):
        end = start + len(delta)
        candidate[start:end] = bytes(a ^ b for a, b in zip(data[start:end], delta))
        if sha256(candidate).digest() == digest:
            return bytes(candidate)
        candidate[start:end] = data[start:end]
        delta = delta[_PAGE:] + delta[:_PAGE]
    raise ValueError("共有辞書の SHA-256 が一致しません。バックアップから復元してください。")
