"""HTTPS-only research transport. Resolve once per hop, then connect to the vetted IP."""
import ipaddress
import socket
import time
from urllib.parse import urljoin, urlsplit

import requests
import urllib3

MAX_BYTES = 5 * 1024 * 1024
MAX_REDIRECTS = 4


def public_address(host):
    records = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    addresses = [ipaddress.ip_address(row[4][0]) for row in records]
    for ip in addresses:
        if (not ip.is_global or ip.is_multicast or ip.is_reserved or
                (ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo or
                                      ip in ipaddress.ip_network("64:ff9b::/96")))):
            raise requests.RequestException("Non-public address blocked")
    if not addresses:
        raise requests.RequestException("No public address")
    return str(min(addresses, key=lambda ip: ip.version))


class PublicSession:
    def __init__(self):
        self.headers = {}

    def get(self, url, **kwargs):
        return self.request("GET", url, **kwargs)

    def post(self, url, **kwargs):
        return self.request("POST", url, **kwargs)

    def request(self, method, url, timeout, params=None, data=None, headers=None, allow_redirects=True):
        try:
            request = requests.Request(method, url, params=params, data=data,
                                       headers={**self.headers, **(headers or {})}).prepare()
            deadline = time.monotonic() + timeout
            for _ in range(MAX_REDIRECTS + 1):
                parsed = urlsplit(request.url)
                host = parsed.hostname
                if (parsed.scheme != "https" or not host or parsed.username is not None
                        or parsed.port not in (443, None) or "%" in host):
                    raise requests.RequestException("Only public HTTPS sources are allowed")
                address = public_address(host)
                # Keep the hostname for SNI and certificate verification. Only the
                # numeric address goes to the socket, preventing a second DNS lookup.
                with urllib3.HTTPSConnectionPool(address, port=443, server_hostname=host,
                        assert_hostname=host, cert_reqs="CERT_REQUIRED",
                        ca_certs=requests.certs.where()) as pool:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise requests.Timeout("Source timed out")
                    with pool.urlopen(method, request.path_url, body=request.body,
                            headers={**request.headers, "Host": host, "Accept-Encoding": "identity"},
                            timeout=remaining, redirect=False, retries=False, preload_content=False) as raw:
                        location = raw.get_redirect_location()
                        if location:
                            if method != "GET" or not allow_redirects:
                                raise requests.RequestException("Redirect blocked")
                            # Never forward cookies, custom headers or bodies across redirects.
                            request = requests.Request("GET", urljoin(request.url, location),
                                                       headers=self.headers).prepare()
                            continue
                        if raw.headers.get("Content-Encoding", "identity").lower() != "identity":
                            raise requests.RequestException("Unexpected compressed response")
                        body = bytearray()
                        for chunk in raw.stream(65536, decode_content=False):
                            if len(body) + len(chunk) > MAX_BYTES or time.monotonic() > deadline:
                                raise requests.RequestException("Source exceeded size or time limit")
                            body.extend(chunk)
                        response = requests.Response()
                        response.url = request.url
                        response.status_code = raw.status
                        response.headers.update(raw.headers)
                        response.encoding = requests.utils.get_encoding_from_headers(response.headers)
                        response._content = bytes(body)
                        return response
            raise requests.TooManyRedirects("Redirect limit reached")
        except (urllib3.exceptions.HTTPError, OSError, ValueError) as exc:
            raise requests.RequestException("Source unavailable or blocked") from exc
