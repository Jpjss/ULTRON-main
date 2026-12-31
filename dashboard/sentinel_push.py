"""Payload-free Web Push for iPhone. Apple receives no photos or incident details."""
import base64
import json
import re
import threading
import time
from urllib.parse import urlsplit

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, utils

from memory.config_manager import load_api_keys, update_config


def encode(data):
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def validate(endpoint):
    if not isinstance(endpoint, str) or not re.fullmatch(
            r"https://(?:[a-zA-Z0-9-]+\.)+push\.apple\.com/[a-zA-Z0-9_./~%?=&+-]{1,3000}", endpoint):
        raise ValueError("Invalid push service")


class Push:
    def __init__(self):
        self.lock = threading.RLock()

    def _key(self):
        with self.lock:
            pem = load_api_keys().get("sentinel_vapid")
            if pem:
                return serialization.load_pem_private_key(pem.encode(), password=None)
            key = ec.generate_private_key(ec.SECP256R1())
            pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                    serialization.NoEncryption())
            update_config(sentinel_vapid=pem.decode())
            return key

    def public_key(self):
        return encode(self._key().public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))

    def update(self, endpoint, remove=False):
        validate(endpoint)
        with self.lock:
            endpoints = set(load_api_keys().get("sentinel_endpoints", []))
            if remove:
                endpoints.discard(endpoint)
            else:
                endpoints.add(endpoint)
                if len(endpoints) > 8:
                    raise ValueError("Too many subscriptions")
            update_config(sentinel_endpoints=sorted(endpoints))

    def clear(self):
        with self.lock:
            update_config(sentinel_endpoints=[])

    def _headers(self, endpoint):
        validate(endpoint)
        host = load_api_keys().get("dashboard_tailscale_host")
        claims = {"aud": "https://" + urlsplit(endpoint).netloc, "exp": int(time.time()) + 3600}
        if host:
            claims["sub"] = "https://" + host
        unsigned = encode(b'{"typ":"JWT","alg":"ES256"}') + "." + encode(json.dumps(claims).encode())
        der = self._key().sign(unsigned.encode(), ec.ECDSA(hashes.SHA256()))
        signature = b"".join(i.to_bytes(32, "big") for i in utils.decode_dss_signature(der))
        token = unsigned + "." + encode(signature)
        return {"Authorization": f"vapid t={token}, k={self.public_key()}", "TTL":"600",
                "Urgency":"high", "Content-Length":"0"}

    def send(self, endpoint):
        response = httpx.post(endpoint, headers=self._headers(endpoint), content=b"",
                              timeout=8, follow_redirects=False, trust_env=False)
        if response.status_code in (404, 410):
            self.update(endpoint, remove=True)
        if not response.is_success:
            print(f"[Sentinela] Push HTTP {response.status_code}")
        return response.is_success

    def notify(self):
        for endpoint in load_api_keys().get("sentinel_endpoints", []):
            try:
                self.send(endpoint)
            except Exception as exc:
                print(f"[Sentinela] Push: {type(exc).__name__}")
