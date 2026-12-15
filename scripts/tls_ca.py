"""Generate and maintain ResiliNet's local Demo Root CA and SAN leaf TLS certificate.

All private keys (``resilinet-ca.key``, ``server.key``) are stored exclusively inside
the caller-supplied local state directory outside Git (never committed, never served
over HTTP/HTTPS). Only the public Root CA certificate (``resilinet-ca.crt``) may be
shared for optional Windows / Android local trust setup.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import socket
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


def _load_or_create_ca(tls_dir: Path) -> tuple[ec.EllipticCurvePrivateKey, x509.Certificate]:
    ca_key_path = tls_dir / "resilinet-ca.key"
    ca_crt_path = tls_dir / "resilinet-ca.crt"
    if ca_key_path.exists() and ca_crt_path.exists():
        key = serialization.load_pem_private_key(ca_key_path.read_bytes(), password=None)
        cert = x509.load_pem_x509_certificate(ca_crt_path.read_bytes())
        if isinstance(key, ec.EllipticCurvePrivateKey) and cert.not_valid_after_utc > (
            datetime.now(UTC) + timedelta(days=30)
        ):
            return key, cert

    key = ec.generate_private_key(ec.SECP256R1())
    subject = issuer = x509.Name(
        [
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "ResiliNet Prototype"),
            x509.NameAttribute(NameOID.COMMON_NAME, "ResiliNet Local Demo CA"),
        ]
    )
    now_dt = datetime.now(UTC) - timedelta(minutes=5)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now_dt)
        .not_valid_after(now_dt + timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                key_encipherment=False,
                content_commitment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False
        )
        .sign(key, hashes.SHA256())
    )
    tls_dir.mkdir(parents=True, exist_ok=True)
    ca_key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    ca_crt_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return key, cert


def _current_sans(cert: x509.Certificate) -> tuple[set[str], set[str]]:
    try:
        ext = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        return set(), set()
    dns = set(ext.get_values_for_type(x509.DNSName))
    ips = {str(ip) for ip in ext.get_values_for_type(x509.IPAddress)}
    return dns, ips


def ensure_server_cert(
    tls_dir: Path,
    *,
    lan_ips: list[str],
    dns_names: list[str],
) -> tuple[Path, Path, Path, Path]:
    ca_key, ca_cert = _load_or_create_ca(tls_dir)
    srv_key_path = tls_dir / "server.key"
    srv_crt_path = tls_dir / "server.crt"
    ca_crt_path = tls_dir / "resilinet-ca.crt"
    ca_key_path = tls_dir / "resilinet-ca.key"

    desired_ips = {"127.0.0.1", *(ip.strip() for ip in lan_ips if ip.strip())}
    desired_dns = {"localhost", *(d.strip() for d in dns_names if d.strip())}

    if srv_key_path.exists() and srv_crt_path.exists():
        existing = x509.load_pem_x509_certificate(srv_crt_path.read_bytes())
        ex_dns, ex_ips = _current_sans(existing)
        if (
            desired_ips <= ex_ips
            and desired_dns <= ex_dns
            and existing.not_valid_after_utc > datetime.now(UTC) + timedelta(days=2)
            and existing.issuer == ca_cert.subject
        ):
            return ca_crt_path, ca_key_path, srv_crt_path, srv_key_path

    srv_key = ec.generate_private_key(ec.SECP256R1())
    san_entries: list[x509.GeneralName] = [x509.DNSName(name) for name in sorted(desired_dns)]
    for ip_str in sorted(desired_ips):
        san_entries.append(x509.IPAddress(ipaddress.ip_address(ip_str)))

    now_dt = datetime.now(UTC) - timedelta(minutes=5)
    common_ip = next((ip for ip in sorted(desired_ips) if ip != "127.0.0.1"), "localhost")
    srv_cert = (
        x509.CertificateBuilder()
        .subject_name(
            x509.Name(
                [
                    x509.NameAttribute(NameOID.ORGANIZATION_NAME, "ResiliNet Prototype"),
                    x509.NameAttribute(NameOID.COMMON_NAME, common_ip),
                ]
            )
        )
        .issuer_name(ca_cert.subject)
        .public_key(srv_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now_dt)
        .not_valid_after(now_dt + timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                key_encipherment=True,
                content_commitment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False
        )
        .add_extension(x509.SubjectAlternativeName(san_entries), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256())
    )
    srv_key_path.write_bytes(
        srv_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    srv_crt_path.write_bytes(srv_cert.public_bytes(serialization.Encoding.PEM))
    return ca_crt_path, ca_key_path, srv_crt_path, srv_key_path


def _git_short_commit(repo_root: Path) -> str:
    try:
        res = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=5,
        )
        return res.stdout.strip() if res.returncode == 0 else "unknown"
    except Exception:
        return "unknown"


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare local HTTPS certificates & Caddy config")
    parser.add_argument("--tls-dir", type=Path, required=True)
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--repo-root", type=Path, required=True)
    parser.add_argument("--dist-dir", type=Path, required=True)
    parser.add_argument("--backend-port", type=int, default=8000)
    parser.add_argument("--https-port", type=int, default=8443)
    parser.add_argument("--lan-ip", default="")
    parser.add_argument("--extra-ip", action="append", default=[])
    parser.add_argument("--wifi-ssid", default="")
    parser.add_argument("--network-category", default="")
    args = parser.parse_args()

    host_dns = [socket.gethostname()]
    ips = [ip for ip in [args.lan_ip, *args.extra_ip] if ip]
    ca_crt, _ca_key, srv_crt, srv_key = ensure_server_cert(
        args.tls_dir, lan_ips=ips, dns_names=host_dns
    )

    primary_ip = args.lan_ip or next((ip for ip in ips if ip != "127.0.0.1"), "127.0.0.1")
    https_origin = f"https://{primary_ip}:{args.https_port}"
    ssid_lower = args.wifi_ssid.lower()
    isolation_risk = (
        args.network_category.lower() == "public"
        or "aruba" in ssid_lower
        or "eduroam" in ssid_lower
        or "guest" in ssid_lower
    )

    wireless_info = {
        "https_origin": https_origin,
        "lan_ip": primary_ip,
        "port": args.https_port,
        "wifi_ssid": args.wifi_ssid or None,
        "network_category": args.network_category or None,
        "client_isolation_risk": isolation_risk,
        "ca_cert_url": f"{https_origin}/resilinet-ca.crt",
        "git_commit": _git_short_commit(args.repo_root),
        "updated_at_utc": datetime.now(UTC).isoformat(),
    }
    info_path = args.state_dir / "wireless_info.json"
    info_path.write_text(json.dumps(wireless_info, indent=2) + "\n", encoding="utf-8")

    # Note: strictly uses forward slashes inside Caddyfile on Windows.
    dist_fwd = args.dist_dir.as_posix()
    srv_crt_fwd = srv_crt.as_posix()
    srv_key_fwd = srv_key.as_posix()
    ca_crt_fwd = ca_crt.as_posix()
    info_fwd = info_path.as_posix()

    caddy_lines = [
        "{",
        "  auto_https disable_redirects",
        "  admin off",
        "}",
        "",
        f":{args.https_port} {{",
        f"  tls {srv_crt_fwd} {srv_key_fwd}",
        "",
        "  handle /resilinet-ca.crt {",
        f'    root * "{os.path.dirname(ca_crt_fwd)}"',
        "    rewrite * /resilinet-ca.crt",
        '    header Content-Type "application/x-x509-ca-cert"',
        '    header Content-Disposition "attachment; filename=resilinet-ca.crt"',
        "    file_server",
        "  }",
        "",
        "  handle /wireless-info.json {",
        f'    root * "{os.path.dirname(info_fwd)}"',
        "    rewrite * /wireless_info.json",
        '    header Cache-Control "no-store"',
        '    header Content-Type "application/json"',
        "    file_server",
        "  }",
        "",
        "  handle /api/* {",
        f"    reverse_proxy 127.0.0.1:{args.backend_port}",
        "  }",
        "",
        "  handle {",
        f'    root * "{dist_fwd}"',
        "    @sw path /sw.js /manifest.webmanifest",
        '    header @sw Cache-Control "no-cache"',
        "    try_files {path} /index.html",
        "    file_server",
        "  }",
        "}",
    ]
    caddyfile_path = args.state_dir / "Caddyfile"
    caddyfile_path.write_text("\n".join(caddy_lines) + "\n", encoding="utf-8")

    print(
        json.dumps(
            {
                "https_origin": https_origin,
                "ca_crt": str(ca_crt),
                "server_crt": str(srv_crt),
                "caddyfile": str(caddyfile_path),
                "wireless_info": wireless_info,
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
