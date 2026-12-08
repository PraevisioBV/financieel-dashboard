"""Minimal QR code generator (ISO/IEC 18004), standard library only.

Used for the two-step login setup: the otpauth link is shown as a QR code that the authenticator app scans.
Generated on the server, so the secret key never goes to an outside service.
Byte mode, error correction level M, version 1-40 chosen automatically, best of the 8 masks.
Follows the structure of Project Nayuki's reference implementation (MIT licence).
Copied unchanged from AmbuMetric (ambumetric/qr.py at 5a7f07c).
"""
from __future__ import annotations

import base64

# per version 1-40, error correction level M (index 0 unused)
_ECC_PER_BLOCK = [-1, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26, 30, 22, 22, 24, 24, 28, 28, 26, 26, 26,
                  26, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28]
_NUM_BLOCKS = [-1, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5, 5, 8, 9, 9, 10, 10, 11, 13, 14, 16,
               17, 17, 18, 20, 21, 23, 25, 26, 28, 29, 31, 33, 35, 37, 38, 40, 43, 45, 47, 49]
_ECL_BITS_M = 0  # format bits for level M


def _raw_modules(ver: int) -> int:
    n = (16 * ver + 128) * ver + 64
    if ver >= 2:
        na = ver // 7 + 2
        n -= (25 * na - 10) * na - 55
        if ver >= 7:
            n -= 36
    return n


def _data_codewords(ver: int) -> int:
    return _raw_modules(ver) // 8 - _ECC_PER_BLOCK[ver] * _NUM_BLOCKS[ver]


def _gf_mul(x: int, y: int) -> int:
    z = 0
    for i in reversed(range(8)):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z


def _rs_divisor(degree: int) -> list[int]:
    res = [0] * (degree - 1) + [1]
    root = 1
    for _ in range(degree):
        for j in range(degree):
            res[j] = _gf_mul(res[j], root)
            if j + 1 < degree:
                res[j] ^= res[j + 1]
        root = _gf_mul(root, 0x02)
    return res


def _rs_remainder(data: list[int], divisor: list[int]) -> list[int]:
    res = [0] * len(divisor)
    for b in data:
        factor = b ^ res.pop(0)
        res.append(0)
        for i, coef in enumerate(divisor):
            res[i] ^= _gf_mul(coef, factor)
    return res


def _bit(x: int, i: int) -> bool:
    return (x >> i) & 1 != 0


def _codewords(data: bytes) -> tuple[int, list[int]]:
    for ver in range(1, 41):
        cc = 8 if ver <= 9 else 16
        if 4 + cc + 8 * len(data) <= _data_codewords(ver) * 8:
            break
    else:
        raise ValueError("te veel gegevens voor een QR-code")
    bits: list[int] = []
    add = lambda val, n: bits.extend((val >> i) & 1 for i in reversed(range(n)))
    add(0b0100, 4)
    add(len(data), cc)
    for b in data:
        add(b, 8)
    cap = _data_codewords(ver) * 8
    add(0, min(4, cap - len(bits)))
    add(0, -len(bits) % 8)
    pad = 0xEC
    while len(bits) < cap:
        add(pad, 8)
        pad ^= 0xEC ^ 0x11
    dat = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]

    # split into blocks, add error correction, interleave
    nblocks, ecclen = _NUM_BLOCKS[ver], _ECC_PER_BLOCK[ver]
    raw = _raw_modules(ver) // 8
    nshort = nblocks - raw % nblocks
    shortlen = raw // nblocks
    div = _rs_divisor(ecclen)
    blocks, k = [], 0
    for i in range(nblocks):
        d = dat[k:k + shortlen - ecclen + (0 if i < nshort else 1)]
        k += len(d)
        ecc = _rs_remainder(d, div)
        if i < nshort:
            d = d + [0]
        blocks.append(d + ecc)
    out = []
    for i in range(len(blocks[0])):
        for j, blk in enumerate(blocks):
            if i != shortlen - ecclen or j >= nshort:
                out.append(blk[i])
    assert len(out) == raw
    return ver, out


def _align_positions(ver: int, size: int) -> list[int]:
    if ver == 1:
        return []
    na = ver // 7 + 2
    step = (ver * 8 + na * 3 + 5) // (na * 4 - 4) * 2
    return list(reversed([size - 7 - i * step for i in range(na - 1)] + [6]))


_MASKS = [
    lambda x, y: (x + y) % 2 == 0,
    lambda x, y: y % 2 == 0,
    lambda x, y: x % 3 == 0,
    lambda x, y: (x + y) % 3 == 0,
    lambda x, y: (x // 3 + y // 2) % 2 == 0,
    lambda x, y: x * y % 2 + x * y % 3 == 0,
    lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
    lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0,
]


class _Matrix:
    def __init__(self, ver: int):
        self.ver = ver
        self.size = ver * 4 + 17
        self.m = [[False] * self.size for _ in range(self.size)]
        self.fn = [[False] * self.size for _ in range(self.size)]

    def setf(self, x: int, y: int, dark: bool) -> None:
        self.m[y][x] = dark
        self.fn[y][x] = True

    def function_patterns(self) -> None:
        s = self.size
        for i in range(s):
            self.setf(6, i, i % 2 == 0)
            self.setf(i, 6, i % 2 == 0)
        for cx, cy in ((3, 3), (s - 4, 3), (3, s - 4)):
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    x, y = cx + dx, cy + dy
                    if 0 <= x < s and 0 <= y < s:
                        self.setf(x, y, max(abs(dx), abs(dy)) not in (2, 4))
        pos = _align_positions(self.ver, s)
        n = len(pos)
        for i in range(n):
            for j in range(n):
                if (i == 0 and j == 0) or (i == 0 and j == n - 1) or (i == n - 1 and j == 0):
                    continue
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        self.setf(pos[i] + dx, pos[j] + dy, max(abs(dx), abs(dy)) != 1)
        self.format_bits(0)
        if self.ver >= 7:
            rem = self.ver
            for _ in range(12):
                rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
            bits = self.ver << 12 | rem
            for i in range(18):
                a, b = s - 11 + i % 3, i // 3
                self.setf(a, b, _bit(bits, i))
                self.setf(b, a, _bit(bits, i))

    def format_bits(self, mask: int) -> None:
        data = _ECL_BITS_M << 3 | mask
        rem = data
        for _ in range(10):
            rem = (rem << 1) ^ ((rem >> 9) * 0x537)
        bits = (data << 10 | rem) ^ 0x5412
        s = self.size
        for i in range(6):
            self.setf(8, i, _bit(bits, i))
        self.setf(8, 7, _bit(bits, 6))
        self.setf(8, 8, _bit(bits, 7))
        self.setf(7, 8, _bit(bits, 8))
        for i in range(9, 15):
            self.setf(14 - i, 8, _bit(bits, i))
        for i in range(8):
            self.setf(s - 1 - i, 8, _bit(bits, i))
        for i in range(8, 15):
            self.setf(8, s - 15 + i, _bit(bits, i))
        self.setf(8, s - 8, True)

    def place(self, cw: list[int]) -> None:
        s, i = self.size, 0
        right = s - 1
        while right >= 1:
            if right == 6:
                right = 5
            for vert in range(s):
                for j in range(2):
                    x = right - j
                    up = ((right + 1) & 2) == 0
                    y = s - 1 - vert if up else vert
                    if not self.fn[y][x] and i < len(cw) * 8:
                        self.m[y][x] = _bit(cw[i >> 3], 7 - (i & 7))
                        i += 1
            right -= 2
        assert i == len(cw) * 8

    def apply_mask(self, mask: int) -> None:
        f = _MASKS[mask]
        for y in range(self.size):
            for x in range(self.size):
                if not self.fn[y][x] and f(x, y):
                    self.m[y][x] = not self.m[y][x]

    def penalty(self) -> int:
        s, m, p = self.size, self.m, 0
        lines = [m[y] for y in range(s)] + [[m[y][x] for y in range(s)] for x in range(s)]
        for line in lines:
            run, prev = 0, None
            for v in line:
                if v == prev:
                    run += 1
                else:
                    if run >= 5:
                        p += run - 2
                    run, prev = 1, v
            if run >= 5:
                p += run - 2
            txt = "0000" + "".join("1" if v else "0" for v in line) + "0000"  # quiet zone counts as light
            for pat in ("10111010000", "00001011101"):
                start = txt.find(pat)
                while start != -1:
                    p += 40
                    start = txt.find(pat, start + 1)
        for y in range(s - 1):
            for x in range(s - 1):
                if m[y][x] == m[y][x + 1] == m[y + 1][x] == m[y + 1][x + 1]:
                    p += 3
        dark = sum(sum(r) for r in m)
        total = s * s
        k = (abs(dark * 20 - total * 10) + total - 1) // total - 1
        return p + max(k, 0) * 10


def matrix(text: str) -> list[list[bool]]:
    """QR code as rows of booleans (True = dark), without quiet zone."""
    ver, cw = _codewords(text.encode("utf-8"))
    best, best_pen = None, None
    for mask in range(8):
        q = _Matrix(ver)
        q.function_patterns()
        q.place(cw)
        q.apply_mask(mask)
        q.format_bits(mask)
        pen = q.penalty()
        if best_pen is None or pen < best_pen:
            best, best_pen = q, pen
    return best.m


def svg(text: str, quiet: int = 4) -> str:
    m = matrix(text)
    n = len(m) + 2 * quiet
    d = "".join(f"M{x + quiet},{y + quiet}h1v1h-1z" for y, row in enumerate(m) for x, v in enumerate(row) if v)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n} {n}" shape-rendering="crispEdges">'
            f'<rect width="{n}" height="{n}" fill="#fff"/><path d="{d}" fill="#000"/></svg>')


def svg_data_uri(text: str) -> str:
    return "data:image/svg+xml;base64," + base64.b64encode(svg(text).encode()).decode()
