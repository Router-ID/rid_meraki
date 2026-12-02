"""Compare selected JSON fields and mask credentials in verification output."""
import json
import re
from urllib.parse import urlsplit

REDACTED = "[REDACTED]"
SENSITIVE_FIELDS = {
    "key", "keys", "authorization", "credentials", "community", "communities",
    "oldvalue", "newvalue", "rtspurl", "visionurl", "videolink",
}
SENSITIVE_SUFFIXES = (
    "password", "passwords", "passphrase", "secret", "secrets", "token", "tokens",
    "psk", "psks", "communitystring", "communitystrings", "communityname",
    "apikey", "privatekey", "sharedkey", "radiuskey", "authkey", "privkey",
    "encryptionkey", "streamurl", "signedurl", "signature",
)


def is_sensitive(key):
    normalized = re.sub(r"[^a-z0-9]", "", key.lower())
    return normalized in SENSITIVE_FIELDS or normalized.endswith(SENSITIVE_SUFFIXES)


def redact(value):
    if isinstance(value, dict):
        return {k: REDACTED if is_sensitive(k) else redact(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    if isinstance(value, str):
        if "-----BEGIN " in value and "PRIVATE KEY-----" in value:
            return REDACTED
        if "://" in value:
            try:
                url = urlsplit(value)
                if url.username or url.password or url.query or url.scheme.lower() in {"rtsp", "rtsps"}:
                    return REDACTED
            except ValueError:
                return REDACTED
    return value


def display(value):
    return json.dumps(redact(value), ensure_ascii=True)


def compare(expected, actual):
    """Match object subsets and ordered arrays. Return field-level diagnostics."""
    differences = []

    def walk(wanted, found, path):
        if isinstance(wanted, dict) and isinstance(found, dict):
            for key, value in wanted.items():
                field = path + "[" + json.dumps(key) + "]"
                if is_sensitive(key):
                    differences.append(field + ": campo sensible no verificable")
                elif key not in found:
                    differences.append("{}: esperado {}, campo ausente".format(field, display(value)))
                else:
                    walk(value, found[key], field)
        elif isinstance(wanted, list) and isinstance(found, list):
            if len(wanted) != len(found):
                differences.append("{}: longitud esperada {}, actual {}".format(path, len(wanted), len(found)))
            for index, (left, right) in enumerate(zip(wanted, found)):
                walk(left, right, "{}[{}]".format(path, index))
        elif isinstance(wanted, bool) != isinstance(found, bool) or wanted != found:
            differences.append("{}: esperado {}, actual {}".format(path, display(wanted), display(found)))

    walk(expected, actual, "$")
    return differences
