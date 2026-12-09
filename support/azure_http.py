"""Shared Azure HTTP requests, separate from the customer-facing Search flow."""

import requests


SEARCH_API_VERSION = "2025-09-01"


def send(method, url, *, token, expected, **kwargs):
    """Send an authenticated request and check its HTTP status.

    Input: request details, access token, and accepted status codes.
    Output: the response, or an error if the request fails.
    """
    headers = kwargs.pop("headers", {})
    response = requests.request(method, url, headers={**headers, "Authorization": f"Bearer {token}"},
                                timeout=60, allow_redirects=False, **kwargs)
    if response.status_code not in expected:
        raise RuntimeError(f"{method} {url.split('?')[0]} returned HTTP {response.status_code}: {response.text[:1000]}")
    return response
