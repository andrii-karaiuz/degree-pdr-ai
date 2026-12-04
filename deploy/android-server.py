"""Serve the shared web client and API on one HTTPS origin for an Android pilot."""
import argparse
from datetime import datetime, timedelta, timezone
import ipaddress
from pathlib import Path
import sys

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
import uvicorn

ROOT = Path(__file__).resolve().parents[1]
TLS = ROOT / 'database/data/degree-pdr-ai-local/android-tls'
sys.path.insert(0, str(ROOT))
from backend.app.config import Settings
from backend.app.main import create_app


def certificate(ip):
    TLS.mkdir(mode=0o700, exist_ok=True)
    ca = TLS / 'ca.crt'
    ca_key = TLS / 'ca.key'
    now = datetime.now(timezone.utc)
    if not ca.exists() and not ca_key.exists():
        key = ec.generate_private_key(ec.SECP256R1())
        ca_key.write_bytes(private_key(key))
    else:
        key = serialization.load_pem_private_key(ca_key.read_bytes(), password=None)
    issuer = x509.load_pem_x509_certificate(ca.read_bytes()) if ca.exists() else None
    if issuer is None or not any(isinstance(ext.value, x509.SubjectKeyIdentifier) for ext in issuer.extensions):
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Degree PDR Android Local Test CA')])
        issuer = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=5))
                .not_valid_after(now + timedelta(days=365)).add_extension(x509.BasicConstraints(ca=True, path_length=0), True)
                .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), True)
                .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), False)
                .sign(key, hashes.SHA256()))
        ca.write_bytes(issuer.public_bytes(serialization.Encoding.PEM))
    leaf_key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, str(ip))])
    leaf = (x509.CertificateBuilder().subject_name(name).issuer_name(issuer.subject).public_key(leaf_key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=5))
            .not_valid_after(min(issuer.not_valid_after_utc, now + timedelta(days=30)))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip)]), False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(key.public_key()), False)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False)
            .sign(key, hashes.SHA256()))
    path = TLS / str(ip)
    path.with_suffix(path.suffix + '.crt').write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
    path.with_suffix(path.suffix + '.key').write_bytes(private_key(leaf_key))
    return str(path) + '.crt', str(path) + '.key'


def private_key(key):
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())


def app_for(ip, port, dist, settings_class=Settings):
    origin = f'https://{ip}:{port}'
    if not (dist / 'index.html').is_file():
        raise SystemExit('Build the frontend before starting the Android endpoint')
    settings = settings_class(public_origin=origin, allowed_origins=[origin], cookie_secure=True,
                              public_mode=not ip.is_loopback, accounts_enabled=True, smtp_local_test=False,
                              android_offline_enabled=ip.is_loopback,
                              smtp_host='', admin_alert_email='', google_client_id='',
                              liqpay_mode='off', liqpay_checkout_enabled=False)
    app = create_app(settings)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[str(ip)], www_redirect=False)

    @app.middleware('http')
    async def hide_docs(request, call_next):
        if request.url.path in {'/docs', '/docs/oauth2-redirect', '/redoc', '/openapi.json'}:
            return Response(status_code=404)
        return await call_next(request)

    app.mount('/assets', StaticFiles(directory=dist / 'assets'))
    app.mount('/brand', StaticFiles(directory=dist / 'brand'))

    @app.get('/{path:path}', include_in_schema=False)
    def shell(path: str):
        if path.split('/')[0] in {'api', 'docs', 'redoc', 'openapi.json', 'sw.js', 'manifest.webmanifest'}:
            return Response(status_code=404)
        return FileResponse(dist/'index.html', headers={
            'Content-Security-Policy': "frame-ancestors 'none'", 'X-Frame-Options': 'DENY',
        })

    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ip', type=ipaddress.IPv4Address, required=True)
    parser.add_argument('--port', type=int, default=8443)
    parser.add_argument('--certificate-only', action='store_true')
    args = parser.parse_args()
    if not (args.ip.is_loopback or any(args.ip in ipaddress.ip_network(cidr) for cidr in (
        '10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'
    ))):
        parser.error('Use a specific loopback or private IPv4 address')
    cert, key = certificate(args.ip)
    if not args.certificate_only:
        uvicorn.run(app_for(args.ip, args.port, ROOT/'frontend/dist-android'), host=str(args.ip),
                    port=args.port, ssl_certfile=cert, ssl_keyfile=key, proxy_headers=False, access_log=False)


if __name__ == '__main__':
    main()
