"""A certificate authority made for one test as it runs, never kept, and a
server on a port of 127.0.0.1 that answers over TLS with its certificates or
over plain HTTP: for a test whose connections reach that server, TLS asking
for and verifying the name of a host no request leaves the machine for."""

from __future__ import annotations

import datetime
import ssl
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


def _key_usage(**granted: bool) -> x509.KeyUsage:
    """A key usage granting the uses named and no other."""
    uses = ("digital_signature", "content_commitment", "key_encipherment", "data_encipherment",
            "key_agreement", "key_cert_sign", "crl_sign", "encipher_only", "decipher_only")
    return x509.KeyUsage(**{use: granted.get(use, False) for use in uses})


class Authority:
    """A certificate authority made for one test in *folder*, which nothing
    else trusts: its certificate, the file :attr:`certificate`, is the one a
    client of the test trusts (:meth:`trusted_by_a_client`, or a client that
    reads the file), and it signs a certificate for each name :meth:`issue`
    is asked for."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder
        self._signer = ec.generate_private_key(ec.SECP256R1())
        self._name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Curio test authority")])
        self._identifier = x509.SubjectKeyIdentifier.from_public_key(self._signer.public_key())
        own = self._signed(
            x509.CertificateBuilder()
            .subject_name(self._name)
            .public_key(self._signer.public_key())
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(_key_usage(key_cert_sign=True, crl_sign=True), critical=True)
            .add_extension(self._identifier, critical=False)
        )
        self.certificate = folder / "authority.pem"
        self.certificate.write_bytes(own.public_bytes(serialization.Encoding.PEM))

    def _signed(self, builder: x509.CertificateBuilder) -> x509.Certificate:
        now = datetime.datetime.now(datetime.timezone.utc)
        return (
            builder.issuer_name(self._name)
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=5))
            .not_valid_after(now + datetime.timedelta(days=1))
            .sign(self._signer, hashes.SHA256())
        )

    def issue(self, name: str) -> tuple[str, str]:
        """A server's certificate for *name*, signed by this authority: the
        paths of its certificate and of its key."""
        pair = ec.generate_private_key(ec.SECP256R1())
        made = self._signed(
            x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)]))
            .public_key(pair.public_key())
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(_key_usage(digital_signature=True), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(pair.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_subject_key_identifier(self._identifier),
                           critical=False)
        )
        certificate = self._folder / f"{name}.crt"
        certificate.write_bytes(made.public_bytes(serialization.Encoding.PEM))
        pair_file = self._folder / f"{name}.pem"
        pair_file.write_bytes(pair.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption(),
        ))
        return str(certificate), str(pair_file)

    def trusted_by_a_client(self) -> ssl.SSLContext:
        """A client's TLS context that trusts this authority alone and checks
        the name it asks for."""
        return ssl.create_default_context(cafile=str(self.certificate))


def server_tls(certs: dict, names: list) -> ssl.SSLContext:
    """The server's TLS: each connection gets the certificate of the name it
    asks for, and each name asked for is kept in *names*."""
    contexts = {}
    for name, (certificate, pair) in certs.items():
        contexts[name] = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        contexts[name].load_cert_chain(certificate, pair)
    first = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    first.load_cert_chain(*next(iter(certs.values())))

    def pick(connection, name, _context):
        names.append(name)
        if name in contexts:
            connection.context = contexts[name]

    first.sni_callback = pick
    return first


class Server:
    """A server on a port of 127.0.0.1 whose requests *handler* answers: with
    *certs* (a name to the paths of its certificate and key), HTTPS
    presenting the certificate of the name each connection asks for;
    without, plain HTTP. :attr:`names` keeps the name each TLS connection
    asked for, and :attr:`requests` what the handler keeps of each request,
    which it reaches as ``self.server.test_server``."""

    def __init__(self, handler, certs: dict | None = None) -> None:
        self.names: list = []
        self.requests: list = []
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.httpd.daemon_threads = True
        self.httpd.test_server = self
        if certs:
            self.httpd.socket = server_tls(certs, self.names).wrap_socket(self.httpd.socket, server_side=True)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(5)
