#!/bin/sh
# Makes the server's own certificate, for its name and ten years, with its private key: certificate.sh <name> <folder>
set -eu
umask 077
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -noenc -days 3650 -out "$2/server.crt" -keyout "$2/new.key" -config /dev/stdin << END
[req]
prompt = no
distinguished_name = subject
x509_extensions = extensions
[subject]
CN = WRF server
[extensions]
subjectAltName = DNS:$1
basicConstraints = critical, CA:FALSE
keyUsage = critical, digitalSignature
extendedKeyUsage = serverAuth
subjectKeyIdentifier = hash
END
mv "$2/new.key" "$2/server.key"
