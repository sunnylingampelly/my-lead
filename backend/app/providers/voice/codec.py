"""G.711 μ-law <-> 16-bit linear PCM (little-endian, mono, 8 kHz), for providers that stream μ-law (Twilio, Plivo).
Python 3.13 removed audioop, so the standard tables are built here once."""
import array
import sys

_BIAS, _CLIP = 0x84, 32635


def _decode_byte(u: int) -> int:
    u = ~u & 0xFF
    t = ((u & 0x0F) << 3) + _BIAS
    t <<= (u & 0x70) >> 4
    return (_BIAS - t) if u & 0x80 else (t - _BIAS)


def _encode_sample(s: int) -> int:
    sign = 0x80 if s < 0 else 0
    if sign:
        s = -s
    s = min(s, _CLIP) + _BIAS
    exponent, mask = 7, 0x4000
    while exponent > 0 and not s & mask:
        exponent -= 1
        mask >>= 1
    mantissa = (s >> (exponent + 3)) & 0x0F
    return ~(sign | (exponent << 4) | mantissa) & 0xFF


_DECODE = array.array("h", [_decode_byte(i) for i in range(256)])
_ENCODE = bytes(_encode_sample(s - 32768) for s in range(65536))  # index: sample + 32768


def ulaw_to_pcm(data: bytes) -> bytes:
    out = array.array("h", (_DECODE[b] for b in data))
    if sys.byteorder == "big":
        out.byteswap()
    return out.tobytes()


def pcm_to_ulaw(data: bytes) -> bytes:
    samples = array.array("h")
    samples.frombytes(data[: len(data) // 2 * 2])
    if sys.byteorder == "big":
        samples.byteswap()
    return bytes(_ENCODE[s + 32768] for s in samples)
