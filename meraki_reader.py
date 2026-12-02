"""GET-only transport for Meraki Dashboard API v1."""
import json
import os
import re
import time
from email.utils import parsedate_to_datetime
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import unquote, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class ReadError(Exception):
    """A Dashboard resource could not be read completely."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Validate each destination before creating a request with the API key.
        return None


# Regional base URIs from Cisco's Dashboard API "Getting Started" guide.
HOST = re.compile(r"(?:api|dashboard|n[0-9]+)\.(meraki\.(?:com|ca|cn|in)|gov-meraki\.com)")
LINK = re.compile(r"<([^<>]+)>\s*((?:;[^,<>]*)*)")
REL = re.compile(r'(?:^|;)\s*rel\s*=\s*(?:"([^"]*)"|([^;\s]+))', re.I)


def api_region(url):
    try:
        parts = urlsplit(url)
        host = HOST.fullmatch(parts.hostname or "")
        path = unquote(parts.path)
        if (parts.scheme == "https" and host and parts.port in (443, None)
                and parts.username is None and parts.password is None and not parts.fragment
                and path.startswith("/api/v1/") and "\\" not in path
                and not {".", ".."}.intersection(path.split("/"))):
            return host.group(1)
    except ValueError:
        pass
    raise ReadError("Destino de API no válido. Usa una dirección HTTPS oficial de Meraki.")


def retry_delay(header):
    try:
        seconds = int(header)
    except (TypeError, ValueError):
        try:
            seconds = parsedate_to_datetime(header).timestamp() - time.time()
        except (TypeError, ValueError, OverflowError):
            seconds = 1
    if seconds > 60:
        raise ReadError("HTTP 429: la espera indicada por Dashboard supera 60 segundos.")
    return max(0, seconds)


def next_page(url, links):
    for match in LINK.finditer(links):
        rel = REL.search(match.group(2))
        if rel and "next" in (rel.group(1) or rel.group(2) or "").lower().split():
            return urljoin(url, match.group(1))
    return None


class Reader:
    def __init__(self, api_key):
        self.api_key = api_key
        self.base = os.environ.get("MERAKI_BASE_URL", "https://api.meraki.com/api/v1").rstrip("/")
        self.region = api_region(self.base + "/")
        base = urlsplit(self.base)
        if base.path != "/api/v1" or base.query:
            raise ReadError("MERAKI_BASE_URL debe terminar en /api/v1.")
        self.opener = build_opener(_NoRedirect)

    def _page(self, url):
        retries = redirects = 0
        while True:
            if api_region(url) != self.region:
                raise ReadError("El destino de la consulta está fuera de la región seleccionada.")
            req = Request(url, headers={"Authorization": "Bearer " + self.api_key, "Accept": "application/json"})
            try:
                with self.opener.open(req, timeout=30) as response:
                    return json.load(response), response.headers.get("Link", ""), url
            except HTTPError as exc:
                with exc:
                    status = exc.code
                    if status in (301, 302, 303, 307, 308):
                        location = exc.headers.get("Location")
                        if not location or redirects >= 5:
                            raise ReadError("Redirección incompleta de Dashboard.") from None
                        redirects += 1
                        url = urljoin(url, location)
                        continue
                    if status == 429 and retries < 3:
                        time.sleep(retry_delay(exc.headers.get("Retry-After", "1")))
                        retries += 1
                        continue
                    hints = {401: "Comprueba la clave API.", 403: "Comprueba los permisos de lectura.",
                             404: "Comprueba el destino y la disponibilidad de este recurso."}
                    raise ReadError("HTTP {} de Dashboard. {}".format(status, hints.get(status, "")).rstrip()) from None
            except (OSError, HTTPException, ValueError):
                raise ReadError("No se pudo leer la respuesta JSON de Meraki Dashboard.") from None

    def get(self, path):
        if not isinstance(path, str) or not path.startswith("/") or path.startswith("//"):
            raise ReadError("Se requiere una ruta relativa a la API de Meraki.")
        url = self.base + path
        combined, links, url = self._page(url)
        seen = {url}
        while True:
            following = next_page(url, links)
            if not following:
                return combined
            if following in seen:
                raise ReadError("La paginación de Dashboard repite una página.")
            seen.add(following)
            page, links, url = self._page(following)
            if isinstance(combined, list) and isinstance(page, list):
                combined.extend(page)
            elif (isinstance(combined, dict) and isinstance(combined.get("items"), list)
                  and isinstance(page, dict) and isinstance(page.get("items"), list)):
                combined["items"].extend(page["items"])
                # Other envelope fields can be page-specific. Do not report them
                # as if their values applied to the combined result.
                combined = {"items": combined["items"]}
            else:
                raise ReadError("El formato de paginación de esta respuesta no está reconocido.")
