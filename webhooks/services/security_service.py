
import ipaddress
import socket
from urllib.parse import urlparse


ALLOWED_PORTS = {
    "http": 80,
    "https": 443,
}


def is_public_ip(address):
    """Return True only for globally routable public IP addresses."""

    try:
        ip = ipaddress.ip_address(address)

        return (
            ip.is_global
            and not ip.is_private
            and not ip.is_loopback
            and not ip.is_link_local
            and not ip.is_multicast
            and not ip.is_reserved
            and not ip.is_unspecified
        )

    except ValueError:
        return False


def validate_endpoint_url(url):
    try:
        parsed = urlparse(url)

        scheme = parsed.scheme.lower()

        if scheme not in ALLOWED_PORTS:
            return False, "Only HTTP and HTTPS URLs are allowed."

        if not parsed.hostname:
            return False, "A valid hostname is required."

        if parsed.username or parsed.password:
            return False, "URLs containing credentials are not allowed."

        hostname = parsed.hostname.rstrip(".").lower()

        if hostname == "localhost" or hostname.endswith(".localhost"):
            return False, "Localhost destinations are not allowed."

        expected_port = ALLOWED_PORTS[scheme]
        port = parsed.port

        if port is not None and port != expected_port:
            return False, (
                "HTTP must use port 80 and HTTPS must use port 443."
            )

        addresses = socket.getaddrinfo(
            hostname,
            expected_port,
            type=socket.SOCK_STREAM,
        )

        if not addresses:
            return False, "Hostname could not be resolved."

        for address in addresses:
            ip = address[4][0]

            if not is_public_ip(ip):
                return False, (
                    "Private or non-public IP addresses are not allowed."
                )

        return True, None

    except (ValueError, socket.gaierror, OSError):
        return False, "Invalid URL or hostname could not be resolved."
