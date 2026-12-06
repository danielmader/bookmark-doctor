# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Python ports of the SQL functions Firefox registers on its places.sqlite connection.

Firefox computes url_hash, origins and GUIDs in C++ and registers them as SQL
functions only on its own connection. A plain sqlite3 connection lacks them, so
any write must supply exact equivalents. Ported from mozilla-firefox/firefox
(MPL-2.0): toolkit/components/places/Helpers.cpp (HashURL, GenerateGUID),
toolkit/components/places/SQLFunctions.cpp (get_prefix, get_host_and_port),
mfbt/HashFunctions.h (AddU32ToHash).
"""

import base64
import os

import ada_url

from bookmark_doctor.i18n import t

_GOLDEN_RATIO_U32 = 0x9E3779B9
_MASK32 = 0xFFFFFFFF
_MAX_CHARS_TO_HASH = 1500


def _hash_bytes(data: bytes) -> int:
    h = 0
    for byte in data:
        rotated = ((h << 5) | (h >> 27)) & _MASK32
        h = (_GOLDEN_RATIO_U32 * (rotated ^ byte)) & _MASK32
    return h


def hash_url(spec: str, mode: str = "") -> int:
    """Firefox's hash(url[, mode]) as stored in moz_places.url_hash."""
    data = spec.encode("utf-8")
    if mode == "":
        str_hash = _hash_bytes(data[:_MAX_CHARS_TO_HASH])
        colon = data[:50].find(b":")
        if colon < 0:
            return str_hash
        return ((_hash_bytes(data[:colon]) & 0xFFFF) << 32) + str_hash
    prefix = (_hash_bytes(data[:_MAX_CHARS_TO_HASH]) & 0xFFFF) << 32
    if mode == "prefix_lo":
        return prefix
    if mode == "prefix_hi":
        return prefix + _MASK32
    raise ValueError(f"unknown hash mode {mode!r}")


def _prefix_length(data: bytes) -> int:
    for i in range(min(64, len(data))):
        if data[i : i + 1] == b":":
            if data[i + 1 : i + 3] == b"//":
                i += 2
            return i + 1
    return 0


def get_prefix(spec: str) -> str:
    data = spec.encode("utf-8")
    return data[: _prefix_length(data)].decode("utf-8")


def get_host_and_port(spec: str) -> str:
    data = spec.encode("utf-8")
    start = _prefix_length(data)
    i = start
    while i < len(data) and data[i : i + 1] not in (b"/", b"?", b"#"):
        if data[i : i + 1] == b"@":
            start = i + 1
        i += 1
    return data[start:i].decode("utf-8")


def reversed_host(url: str) -> str:
    """PlacesUtils.getReversedHost: URL.host (with port) reversed, plus a dot.

    Pages that history inserted carry rev_host without the port; Firefox accepts
    both. This follows the bookmark path, PlacesUtils.maybeInsertPlace.
    """
    host = ada_url.URL(url).host if ada_url.check_url(url) else ""
    return host[::-1] + "."


def make_guid() -> str:
    """12-character base64url GUID, as Places' GenerateGUID makes them."""
    return base64.urlsafe_b64encode(os.urandom(9)).decode("ascii")


def normalize_url(raw: str) -> str:
    """Return the WHATWG href Firefox would store for a typed URL."""
    raw = raw.strip()
    if not ada_url.check_url(raw):
        raise ValueError(t("err.invalid_url", url=repr(raw)))
    return ada_url.URL(raw).href
