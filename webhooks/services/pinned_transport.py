
import http.client
import socket
import ssl

import httpx

from .security_service import is_public_ip


ALLOWED_PORTS = {
    "http": 80,
    "https": 443,
}


def resolve_public_addresses(hostname, port):
    """
    Resolve a hostname and reject the entire result if any
    resolved address is not globally routable.
    """
    try:
        addresses = socket.getaddrinfo(
            hostname,
            port,
            type=socket.SOCK_STREAM,
        )
    except socket.timeout:
        raise
    except (socket.gaierror, OSError) as error:
        raise OSError(
            "Endpoint hostname could not be resolved."
        ) from error

    if not addresses:
        raise OSError("Endpoint has no resolved IP addresses.")

    validated = []

    for family, socktype, proto, _, sockaddr in addresses:
        address = sockaddr[0]

        if not is_public_ip(address):
            raise OSError(
                "Endpoint resolved to a private or non-public IP address."
            )

        validated.append((family, socktype, proto, sockaddr))

    return validated


class PinnedHTTPConnection(http.client.HTTPConnection):
    """Connect directly to a validated IP address."""

    def connect(self):
        addresses = resolve_public_addresses(
            self.host,
            self.port,
        )

        last_error = None

        for family, socktype, proto, sockaddr in addresses:
            sock = socket.socket(family, socktype, proto)

            try:
                sock.settimeout(self.timeout)
                sock.connect(sockaddr)
                self.sock = sock
                return

            except socket.timeout:
                sock.close()
                raise

            except OSError as error:
                last_error = error
                sock.close()

        raise OSError(
            "Could not connect to any validated IP address."
        ) from last_error


class PinnedHTTPSConnection(http.client.HTTPSConnection):
    """Connect to a validated IP while verifying the original hostname."""

    def connect(self):
        addresses = resolve_public_addresses(
            self.host,
            self.port,
        )

        last_error = None

        for family, socktype, proto, sockaddr in addresses:
            sock = socket.socket(family, socktype, proto)

            try:
                sock.settimeout(self.timeout)
                sock.connect(sockaddr)

                server_hostname = (
                    self.host.encode("idna").decode("ascii")
                )

                self.sock = self._context.wrap_socket(
                    sock,
                    server_hostname=server_hostname,
                )
                return

            except socket.timeout:
                sock.close()
                raise

            except (OSError, ssl.SSLError) as error:
                last_error = error
                sock.close()

        raise OSError(
            "Could not establish a verified HTTPS connection."
        ) from last_error



class PinnedIPTransport(httpx.BaseTransport):
    """
    HTTPX transport that connects directly to validated IP addresses.

    The original hostname is retained for HTTP Host and TLS verification.
    """

    MAX_RESPONSE_BYTES = 10_000

    def __init__(self, timeout=5.0):
        self.timeout = timeout
        self.ssl_context = ssl.create_default_context()

    def handle_request(self, request):
        connection = None

        try:
            scheme = request.url.scheme
            hostname = request.url.host
            port = request.url.port

            if scheme not in ALLOWED_PORTS:
                raise OSError("Only HTTP and HTTPS are supported.")

            expected_port = ALLOWED_PORTS[scheme]

            if port is None:
                port = expected_port

            if port != expected_port:
                raise OSError(
                    "Only HTTP port 80 and HTTPS port 443 are allowed."
                )

            if not hostname:
                raise OSError("A valid hostname is required.")

            if request.url.username or request.url.password:
                raise OSError(
                    "URLs containing credentials are not allowed."
                )

            if scheme == "https":
                connection = PinnedHTTPSConnection(
                    hostname,
                    port,
                    timeout=self.timeout,
                    context=self.ssl_context,
                )
            else:
                connection = PinnedHTTPConnection(
                    hostname,
                    port,
                    timeout=self.timeout,
                )

            target = request.url.raw_path.decode("ascii") or "/"

            body = request.read()

            # Avoid compressed responses because this transport
            # does not perform response decompression.
            headers = {
                key: value
                for key, value in request.headers.multi_items()
                if key.lower() != "accept-encoding"
            }
            headers["Accept-Encoding"] = "identity"

            connection.request(
                request.method,
                target,
                body=body,
                headers=headers,
            )

            try:
                response = connection.getresponse()

                # Read at most 10 KB plus one byte to detect truncation.
                response_body = response.read(
                    self.MAX_RESPONSE_BYTES + 1
                )
                response_headers = response.getheaders()

                if len(response_body) > self.MAX_RESPONSE_BYTES:
                    response_body = response_body[
                        :self.MAX_RESPONSE_BYTES
                    ]

                    # The original Content-Length is no longer accurate.
                    response_headers = [
                        (name, value)
                        for name, value in response_headers
                        if name.lower() != "content-length"
                    ]

            except socket.timeout as error:
                raise httpx.ReadTimeout(
                    "Timed out while receiving the response.",
                    request=request,
                ) from error

            except http.client.HTTPException as error:
                raise httpx.ReadError(
                    str(error),
                    request=request,
                ) from error

            return httpx.Response(
                status_code=response.status,
                headers=response_headers,
                content=response_body,
                request=request,
            )

        except httpx.RequestError:
            raise

        except socket.timeout as error:
            raise httpx.ConnectTimeout(
                "Connection or request transmission timed out.",
                request=request,
            ) from error

        except (OSError, ssl.SSLError, http.client.HTTPException) as error:
            raise httpx.ConnectError(
                str(error),
                request=request,
            ) from error

        finally:
            if connection is not None:
                connection.close()

    def close(self):
        pass
