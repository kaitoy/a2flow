"""Test helper for the cookies a response sets."""

from http.cookies import Morsel, SimpleCookie

import httpx


def set_cookies(resp: httpx.Response) -> dict[str, Morsel[str]]:
    """Return the cookies a response sets, by name."""
    jar: SimpleCookie = SimpleCookie()
    for header in resp.headers.get_list("set-cookie"):
        jar.load(header)
    return dict(jar)
