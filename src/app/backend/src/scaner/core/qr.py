"""A QR encoder, byte mode, versions 1-10, error correction L and M.

F-MOB-007: pairing displayed ``scaner://pair?token=...`` as text and called
it a QR payload. A phone cannot scan a string, and that custom scheme is
not something a mobile browser will open, so the pairing step had no
working path at all.

Written here rather than taken as a dependency because the product already
carries OpenCV, whose QRCodeDetector is an independent decoder: generating
with this module and decoding with that one is two implementations
disagreeing or agreeing, which is evidence. A single library doing both
would only prove it round-trips with itself.

The implementation follows ISO/IEC 18004. Versions above 10 are not needed:
version 10-L holds 271 bytes and a pairing URL is about sixty.
"""
from __future__ import annotations

import io

#: Total codewords (data + error correction) by version, 1-indexed.
TOTAL_CODEWORDS = (None, 26, 44, 70, 100, 134, 172, 196, 242, 292, 346)

#: (ec codewords per block, blocks in group 1, data codewords per block in
#: group 1, blocks in group 2, data codewords per block in group 2)
EC_BLOCKS = {
    "L": {1: (7, 1, 19, 0, 0), 2: (10, 1, 34, 0, 0), 3: (15, 1, 55, 0, 0),
          4: (20, 1, 80, 0, 0), 5: (26, 1, 108, 0, 0), 6: (18, 2, 68, 0, 0),
          7: (20, 2, 78, 0, 0), 8: (24, 2, 97, 0, 0), 9: (30, 2, 116, 0, 0),
          10: (18, 2, 68, 2, 69)},
    "M": {1: (10, 1, 16, 0, 0), 2: (16, 1, 28, 0, 0), 3: (26, 1, 44, 0, 0),
          4: (18, 2, 32, 0, 0), 5: (24, 2, 43, 0, 0), 6: (16, 4, 27, 0, 0),
          7: (18, 4, 31, 0, 0), 8: (22, 2, 38, 2, 39),
          9: (22, 3, 36, 2, 37), 10: (26, 4, 43, 1, 44)},
}

#: Centres of the alignment patterns, by version.
ALIGNMENT = {1: (), 2: (6, 18), 3: (6, 22), 4: (6, 26), 5: (6, 30),
             6: (6, 34), 7: (6, 22, 38), 8: (6, 24, 42), 9: (6, 26, 46),
             10: (6, 28, 50)}

#: Bits of padding after the last codeword, by version.
REMAINDER_BITS = {1: 0, 2: 7, 3: 7, 4: 7, 5: 7, 6: 7, 7: 0, 8: 0, 9: 0,
                  10: 0}

#: Error-correction level indicators, as they appear in the format string.
EC_INDICATOR = {"L": 0b01, "M": 0b00, "Q": 0b11, "H": 0b10}


# --- GF(256) --------------------------------------------------------------
# Primitive polynomial x^8 + x^4 + x^3 + x^2 + 1 = 0x11D, as the standard
# specifies. Tables are built once at import.

_EXP = [0] * 512
_LOG = [0] * 256


def _build_tables() -> None:
    value = 1
    for i in range(255):
        _EXP[i] = value
        _LOG[value] = i
        value <<= 1
        if value & 0x100:
            value ^= 0x11D
    for i in range(255, 512):
        _EXP[i] = _EXP[i - 255]


_build_tables()


def _mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _EXP[_LOG[a] + _LOG[b]]


def _generator(degree: int) -> list[int]:
    """The generator polynomial for `degree` error-correction codewords."""
    poly = [1]
    for i in range(degree):
        nxt = [0] * (len(poly) + 1)
        for j, coeff in enumerate(poly):
            nxt[j] ^= coeff
            nxt[j + 1] ^= _mul(coeff, _EXP[i])
        poly = nxt
    return poly


def _ec_codewords(data: list[int], count: int) -> list[int]:
    """Reed-Solomon remainder of `data` for `count` check symbols."""
    gen = _generator(count)
    remainder = list(data) + [0] * count
    for i in range(len(data)):
        factor = remainder[i]
        if factor == 0:
            continue
        for j, coeff in enumerate(gen):
            remainder[i + j] ^= _mul(coeff, factor)
    return remainder[len(data):]


# --- bit assembly ---------------------------------------------------------

class _Bits:
    def __init__(self) -> None:
        self.bits: list[int] = []

    def put(self, value: int, length: int) -> None:
        for shift in range(length - 1, -1, -1):
            self.bits.append((value >> shift) & 1)

    def __len__(self) -> int:
        return len(self.bits)


def _choose_version(length: int, ec_level: str) -> int:
    """Smallest version that holds `length` bytes at this level."""
    for version in range(1, 11):
        _ec, g1, d1, g2, d2 = EC_BLOCKS[ec_level][version]
        capacity_bits = (g1 * d1 + g2 * d2) * 8
        count_bits = 8 if version <= 9 else 16
        if 4 + count_bits + length * 8 <= capacity_bits:
            return version
    raise ValueError(
        f"{length} bytes does not fit in a version 1-10 QR code at level "
        f"{ec_level}; this encoder is scoped to short pairing payloads")


def _codewords(data: bytes, version: int, ec_level: str) -> list[int]:
    ec_per_block, g1, d1, g2, d2 = EC_BLOCKS[ec_level][version]
    total_data = g1 * d1 + g2 * d2

    bits = _Bits()
    bits.put(0b0100, 4)                       # byte mode
    bits.put(len(data), 8 if version <= 9 else 16)
    for byte in data:
        bits.put(byte, 8)
    # Terminator, up to four zero bits, then pad to a byte boundary.
    for _ in range(min(4, total_data * 8 - len(bits))):
        bits.bits.append(0)
    while len(bits) % 8:
        bits.bits.append(0)

    stream = bytearray()
    for i in range(0, len(bits), 8):
        byte = 0
        for bit in bits.bits[i:i + 8]:
            byte = (byte << 1) | bit
        stream.append(byte)
    # Alternating pad codewords, as the standard specifies.
    pad = (0xEC, 0x11)
    while len(stream) < total_data:
        stream.append(pad[(len(stream) - len(bits) // 8) % 2])

    blocks: list[list[int]] = []
    offset = 0
    for count, size in ((g1, d1), (g2, d2)):
        for _ in range(count):
            blocks.append(list(stream[offset:offset + size]))
            offset += size
    ec_blocks = [_ec_codewords(block, ec_per_block) for block in blocks]

    # Interleave data, then interleave error correction.
    out: list[int] = []
    for i in range(max(len(b) for b in blocks)):
        for block in blocks:
            if i < len(block):
                out.append(block[i])
    for i in range(ec_per_block):
        for block in ec_blocks:
            out.append(block[i])
    return out


# --- matrix ---------------------------------------------------------------

class _Matrix:
    def __init__(self, size: int) -> None:
        self.size = size
        self.modules: list[list[int | None]] = [
            [None] * size for _ in range(size)]
        #: True where a module belongs to a function pattern and must not be
        #: overwritten by data or flipped by the mask.
        self.reserved = [[False] * size for _ in range(size)]

    def set(self, x: int, y: int, value: int, *, reserve: bool = True) -> None:
        self.modules[y][x] = value
        if reserve:
            self.reserved[y][x] = True


def _place_finder(matrix: _Matrix, x: int, y: int) -> None:
    for dy in range(-1, 8):
        for dx in range(-1, 8):
            px, py = x + dx, y + dy
            if not (0 <= px < matrix.size and 0 <= py < matrix.size):
                continue
            inside = 0 <= dx <= 6 and 0 <= dy <= 6
            ring = inside and (dx in (0, 6) or dy in (0, 6))
            core = 2 <= dx <= 4 and 2 <= dy <= 4
            matrix.set(px, py, 1 if (ring or core) else 0)


def _place_alignment(matrix: _Matrix, version: int) -> None:
    centres = ALIGNMENT[version]
    for cy in centres:
        for cx in centres:
            # Skip the three corners occupied by finder patterns.
            if (cx, cy) in ((6, 6), (6, centres[-1]), (centres[-1], 6)):
                continue
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    edge = max(abs(dx), abs(dy))
                    matrix.set(cx + dx, cy + dy, 1 if edge != 1 else 0)


def _place_function_patterns(matrix: _Matrix, version: int) -> None:
    size = matrix.size
    _place_finder(matrix, 0, 0)
    _place_finder(matrix, size - 7, 0)
    _place_finder(matrix, 0, size - 7)
    _place_alignment(matrix, version)
    for i in range(8, size - 8):
        bit = 1 if i % 2 == 0 else 0
        matrix.set(i, 6, bit)
        matrix.set(6, i, bit)
    # The dark module, always set, always at (8, 4*version + 9).
    matrix.set(8, 4 * version + 9, 1)
    # Reserve the format-information areas.
    for i in range(9):
        if matrix.modules[8][i] is None:
            matrix.set(i, 8, 0)
        if matrix.modules[i][8] is None:
            matrix.set(8, i, 0)
    for i in range(8):
        if matrix.modules[8][size - 1 - i] is None:
            matrix.set(size - 1 - i, 8, 0)
        if matrix.modules[size - 1 - i][8] is None:
            matrix.set(8, size - 1 - i, 0)
    if version >= 7:
        for i in range(18):
            row, col = i // 3, i % 3
            matrix.set(col + size - 11, row, 0)
            matrix.set(row, col + size - 11, 0)


def _place_data(matrix: _Matrix, codewords: list[int],
                remainder: int) -> None:
    bits: list[int] = []
    for word in codewords:
        for shift in range(7, -1, -1):
            bits.append((word >> shift) & 1)
    bits.extend([0] * remainder)

    index = 0
    size = matrix.size
    col = size - 1
    upward = True
    while col > 0:
        if col == 6:       # the vertical timing pattern is not a data column
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for row in rows:
            for dx in (0, 1):
                x = col - dx
                if matrix.reserved[row][x]:
                    continue
                matrix.modules[row][x] = bits[index] if index < len(bits) else 0
                index += 1
        col -= 2
        upward = not upward


_MASKS = (
    lambda r, c: (r + c) % 2 == 0,
    lambda r, c: r % 2 == 0,
    lambda r, c: c % 3 == 0,
    lambda r, c: (r + c) % 3 == 0,
    lambda r, c: (r // 2 + c // 3) % 2 == 0,
    lambda r, c: (r * c) % 2 + (r * c) % 3 == 0,
    lambda r, c: ((r * c) % 2 + (r * c) % 3) % 2 == 0,
    lambda r, c: ((r + c) % 2 + (r * c) % 3) % 2 == 0,
)


def _apply_mask(matrix: _Matrix, mask: int) -> list[list[int]]:
    rule = _MASKS[mask]
    out = []
    for r in range(matrix.size):
        row = []
        for c in range(matrix.size):
            value = matrix.modules[r][c] or 0
            if not matrix.reserved[r][c] and rule(r, c):
                value ^= 1
            row.append(value)
        out.append(row)
    return out


def _penalty(grid: list[list[int]]) -> int:
    """The four penalty rules of the standard, summed."""
    size = len(grid)
    score = 0

    # Rule 1: runs of five or more of the same colour, in both directions.
    for line in list(grid) + [list(col) for col in zip(*grid)]:
        run, previous = 1, line[0]
        for value in line[1:]:
            if value == previous:
                run += 1
            else:
                if run >= 5:
                    score += 3 + (run - 5)
                run, previous = 1, value
        if run >= 5:
            score += 3 + (run - 5)

    # Rule 2: 2x2 blocks of one colour.
    for r in range(size - 1):
        for c in range(size - 1):
            if grid[r][c] == grid[r][c + 1] == grid[r + 1][c] == \
                    grid[r + 1][c + 1]:
                score += 3

    # Rule 3: the finder-like 1:1:3:1:1 pattern with four light modules.
    patterns = ([1, 0, 1, 1, 1, 0, 1, 0, 0, 0, 0],
                [0, 0, 0, 0, 1, 0, 1, 1, 1, 0, 1])
    for line in list(grid) + [list(col) for col in zip(*grid)]:
        for i in range(size - 10):
            window = line[i:i + 11]
            if window in patterns:
                score += 40

    # Rule 4: deviation from an even split of dark and light.
    dark = sum(sum(row) for row in grid)
    ratio = dark * 100 // (size * size)
    score += 10 * (abs(ratio - 50) // 5)
    return score


def _format_bits(ec_level: str, mask: int) -> int:
    """BCH(15,5) format information, XORed with the standard's 0x5412."""
    data = (EC_INDICATOR[ec_level] << 3) | mask
    value = data << 10
    generator = 0b10100110111
    for shift in range(4, -1, -1):
        if value & (1 << (shift + 10)):
            value ^= generator << shift
    return ((data << 10) | value) ^ 0b101010000010010


def _version_bits(version: int) -> int:
    """BCH(18,6) version information, for versions 7 and above."""
    value = version << 12
    generator = 0b1111100100101
    for shift in range(5, -1, -1):
        if value & (1 << (shift + 12)):
            value ^= generator << shift
    return (version << 12) | value


def _place_format(grid: list[list[int]], ec_level: str, mask: int,
                  version: int) -> None:
    size = len(grid)
    bits = _format_bits(ec_level, mask)
    for i in range(15):
        bit = (bits >> i) & 1
        if i < 6:
            grid[i][8] = bit
        elif i == 6:
            grid[7][8] = bit
        elif i == 7:
            grid[8][8] = bit
        elif i == 8:
            grid[8][7] = bit
        else:
            grid[8][14 - i] = bit
    for i in range(15):
        bit = (bits >> i) & 1
        if i < 8:
            grid[8][size - 1 - i] = bit
        else:
            grid[size - 15 + i][8] = bit
    grid[size - 8][8] = 1        # the dark module, restated after masking
    if version >= 7:
        vbits = _version_bits(version)
        for i in range(18):
            bit = (vbits >> i) & 1
            row, col = i // 3, i % 3
            grid[row][col + size - 11] = bit
            grid[col + size - 11][row] = bit


def candidates(payload: str | bytes, *,
               ec_level: str = "M") -> list[tuple[int, int, list[list[int]]]]:
    """Every masked variant, best penalty score first.

    The standard picks the lowest-scoring mask. That is what ``encode``
    returns, and all eight are returned here because of a measured problem
    described on ``to_png``.
    """
    if ec_level not in EC_BLOCKS:
        raise ValueError(f"unsupported error-correction level {ec_level!r}")
    data = payload.encode("utf-8") if isinstance(payload, str) else payload
    version = _choose_version(len(data), ec_level)
    size = 17 + 4 * version

    codewords = _codewords(data, version, ec_level)
    matrix = _Matrix(size)
    _place_function_patterns(matrix, version)
    _place_data(matrix, codewords, REMAINDER_BITS[version])

    out = []
    for mask in range(8):
        grid = _apply_mask(matrix, mask)
        _place_format(grid, ec_level, mask, version)
        out.append((_penalty(grid), mask, grid))
    out.sort(key=lambda item: item[0])
    return out


def encode(payload: str | bytes, *, ec_level: str = "M") -> list[list[int]]:
    """Return the QR matrix for `payload` as rows of 0 and 1.

    The quiet zone is not included; callers that render an image add it,
    because a QR code without four modules of margin is frequently
    unreadable and that is a rendering concern, not an encoding one.
    """
    return candidates(payload, ec_level=ec_level)[0][2]


def _render(grid: list[list[int]], scale: int, quiet: int) -> bytes:
    from PIL import Image

    size = len(grid) + quiet * 2
    image = Image.new("1", (size, size), 1)
    for y, row in enumerate(grid):
        for x, value in enumerate(row):
            if value:
                image.putpixel((x + quiet, y + quiet), 0)
    if scale > 1:
        image = image.resize((size * scale, size * scale),
                             Image.Resampling.NEAREST)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _decodes(png: bytes, expected: str | bytes) -> bool:
    """Can an independent decoder read this image back?

    OpenCV is already a dependency of this product, and its QR detector is
    a separate implementation from everything above.
    """
    try:
        import cv2
        import numpy as np
    except ImportError:          # pragma: no cover - cv2 is a dependency
        return True
    array = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_GRAYSCALE)
    if array is None:
        return False
    decoded, _points, _straight = cv2.QRCodeDetector().detectAndDecode(array)
    text = expected if isinstance(expected, str) else expected.decode("utf-8")
    return decoded == text


def to_png(payload: str | bytes, *, ec_level: str = "M", scale: int = 8,
           quiet: int = 4, verify: bool = True) -> bytes:
    """Render `payload` as a PNG that a decoder has actually read back.

    Measured, over several hundred random pairing URLs: about two per cent
    of the symbols this encoder produces are valid -- they decode at a
    larger module size, and seven of the eight mask variants of the same
    payload decode at any size -- but cannot be *located* by OpenCV's
    detector at an ordinary size. Detection, not decoding: ``detect``
    returns false, and raising the scale fixes some of them and not others.

    A pairing code that a scanner cannot find is an operator standing in
    front of a screen with a phone that does nothing, so the renderer
    checks its own output and moves to the next-best mask when the first
    cannot be read back. The standard's choice is tried first and wins
    almost always; the fallback exists for the two per cent.

    ``verify=False`` renders the standard's choice without checking, for
    tests that need to see what the unverified path produces.
    """
    options = candidates(payload, ec_level=ec_level)
    if not verify:
        return _render(options[0][2], scale, quiet)
    first: bytes | None = None
    for _score, _mask, grid in options:
        png = _render(grid, scale, quiet)
        if first is None:
            first = png
        if _decodes(png, payload):
            return png
    # Nothing verified. Return the standard's choice rather than nothing,
    # because a code that one decoder cannot find may still scan on a
    # phone -- but say so, so it is not silent.
    import logging
    logging.getLogger("scaner.qr").warning(
        "no mask variant of this QR payload could be read back by the "
        "local decoder; returning the standard's choice")
    assert first is not None
    return first
