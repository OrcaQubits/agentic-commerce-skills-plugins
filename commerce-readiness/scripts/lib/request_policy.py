"""Decide which requests an assessment may send.

Default mode: GET, HEAD and OPTIONS without a body, plus POST bodies that are
themselves a documented read-only protocol method (MCP tools/list). The body is
inspected, so a label cannot turn a mutation into a read.

Active mode: additionally the enumerated operations, only at authorized hosts.
No operation completes a checkout, delegates a credential, approves or pays.
"""
import ipaddress
import json
import os
import socket
from urllib.parse import urlparse

NAT64 = ipaddress.ip_network("64:ff9b::/96")
NAT64_LOCAL = ipaddress.ip_network("64:ff9b:1::/48")
IPV4_COMPATIBLE = ipaddress.ip_network("::/96")
SAFE_METHODS = frozenset(("GET", "HEAD", "OPTIONS"))
READ_ONLY_RPC = frozenset(("tools/list",))
CHECKS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "contract", "checks.json")


def load_operations():
    with open(CHECKS_PATH, encoding="utf-8") as f:
        return json.load(f)["operations"]


class RequestRefused(Exception):
    """The policy stopped a request before it was sent."""


class AddressRefused(RequestRefused):
    """The URL, a redirect or the connected peer is not an allowed address."""


def host_of(url):
    """Lower-case host[:port], so a default port and its absence compare equal."""
    parts = urlparse(url if "://" in url else "https://" + url)
    host = (parts.hostname or "").lower()
    default = {"https": 443, "http": 80}.get(parts.scheme)
    return host if parts.port in (None, default) else "{}:{}".format(host, parts.port)


def address_reason(address):
    """Non-empty when an address is not public."""
    ip = ipaddress.ip_address(address.split("%")[0])
    if ip.version == 6:
        low = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if ip.ipv4_mapped or ip in NAT64:
            ip = low  # judge the IPv4 host that would be reached
        elif ip.is_site_local or ip in IPV4_COMPATIBLE or ip in NAT64_LOCAL:
            return "target resolves to a non-public address ({}) - refusing to probe internal networks".format(ip)
    if not ip.is_global or ip.is_multicast:
        return ("target resolves to a non-public address ({}) - refusing to probe "
                "internal networks".format(ip))
    return None


class RequestPolicy:
    def __init__(self, operations=(), targets=(), block_private=False):
        known = load_operations()
        unknown = sorted(set(operations) - set(known))
        if unknown:
            raise ValueError("unknown active operations: {}; known: {}".format(
                ", ".join(unknown), ", ".join(sorted(known))))
        if bool(operations) != bool(targets):
            raise ValueError("active testing needs both an authorized target and enumerated operations")
        self.operations = frozenset(operations)
        self.targets = frozenset(host_of(t) for t in targets)
        self.block_private = block_private

    @property
    def mode(self):
        return "active" if self.operations else "default"

    def operation_reason(self, operation, url):
        """Why an active operation is not authorized here, or None."""
        if operation not in self.operations:
            return "authorization for active operation {}".format(operation)
        if host_of(url) not in self.targets:
            return "authorization to send {} to {}".format(operation, host_of(url))
        return None

    def check_url(self, url):
        """Raise unless the URL may be contacted. Applied to redirects as well."""
        try:
            parts = urlparse(url)
            valid = parts.scheme in ("http", "https") and parts.hostname and (parts.port or True)
        except ValueError:
            valid = False
        if not valid or any(ch.isspace() for ch in url):
            raise AddressRefused("only valid http(s) targets are allowed")
        if not self.block_private:
            return
        try:
            infos = socket.getaddrinfo(parts.hostname, parts.port or 443, type=socket.SOCK_STREAM)
        except (socket.gaierror, UnicodeError):
            raise AddressRefused("hostname does not resolve")
        for info in infos:
            self.check_peer(info[4][0])

    def check_peer(self, address):
        """Raise for a non-public address; also run on the connected socket."""
        if self.block_private:
            reason = address_reason(address)
            if reason:
                raise AddressRefused(reason)

    def check(self, method, url, body=None, operation=None):
        self.check_url(url)
        if method in SAFE_METHODS and body is None and operation is None:
            return "read"
        if method == "POST" and operation is None:
            try:
                message = json.loads(body)
            except (TypeError, ValueError):
                message = None
            if (isinstance(message, dict) and message.get("jsonrpc") == "2.0"
                    and message.get("method") in READ_ONLY_RPC):
                return "read-only-rpc"
        if operation is None:
            raise RequestRefused("{} is not a read-only request and names no active operation".format(method))
        reason = self.operation_reason(operation, url)
        if reason:
            raise RequestRefused("missing " + reason)
        return "active"
