"""Inspect Meraki Dashboard configuration and verify selected fields using GET requests."""

import argparse
import json
import os
import re
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from string import Formatter
from urllib.parse import urlencode, urlsplit

from meraki_expect import REDACTED, compare, is_sensitive, redact
from meraki_reader import ReadError, Reader


# The first path component identifies the resource owner in the Dashboard API.
CHECKS = {
    "mx.vlan-mode": "networks/{network}/appliance/vlans/settings",
    "mx.single-lan": "networks/{network}/appliance/singleLan",
    "mx.vlans": "networks/{network}/appliance/vlans",
    "mx.vlan": "networks/{network}/appliance/vlans/{vlan}",
    "mx.ports": "networks/{network}/appliance/ports",
    "mx.port": "networks/{network}/appliance/ports/{port}",
    "mx.firewall-l3": "networks/{network}/appliance/firewall/l3FirewallRules",
    "mx.firewall-l7": "networks/{network}/appliance/firewall/l7FirewallRules",
    "mx.intrusion": "networks/{network}/appliance/security/intrusion",
    "mx.vpn": "networks/{network}/appliance/vpn/siteToSiteVpn",
    "ms.settings": "networks/{network}/switch/settings",
    "ms.stp": "networks/{network}/switch/stp",
    "ms.acls": "networks/{network}/switch/accessControlLists",
    "ms.ports": "devices/{serial}/switch/ports",
    "ms.port": "devices/{serial}/switch/ports/{port}",
    "mr.settings": "networks/{network}/wireless/settings",
    "mr.ssids": "networks/{network}/wireless/ssids",
    "mr.ssid": "networks/{network}/wireless/ssids/{number}",
    "mr.rf-profiles": "networks/{network}/wireless/rfProfiles",
    "mr.radio": "devices/{serial}/wireless/radio/settings",
    "mv.profiles": "networks/{network}/camera/qualityRetentionProfiles",
    "mv.quality": "devices/{serial}/camera/qualityAndRetention",
    "mv.video": "devices/{serial}/camera/video/settings",
    "mv.sense": "devices/{serial}/camera/sense",
    "mv.wireless": "devices/{serial}/camera/wirelessProfiles",
}
PRODUCTS = {"mx": "appliance", "ms": "switch", "mr": "wireless", "mv": "camera"}
TARGETS = {"network", "serial", "org"}
PARAMETERS = {"number", "vlan", "port"}
UNSET = object()


@dataclass
class Check:
    path: str
    expected: object
    device: str = ""
    network: str = ""

    @property
    def label(self):
        return self.path.partition("?")[0]


def parameters(template):
    return [name for _, name, _, _ in Formatter().parse(template) if name]


def identifier(value, name):
    if type(value) not in (str, int) or not re.fullmatch(r"[A-Za-z0-9_-]+", str(value)):
        raise ValueError("Se requiere un identificador válido para --" + name)
    return str(value)


def suffix_path(suffix):
    if not isinstance(suffix, str) or any(ord(c) <= 32 or ord(c) == 127 for c in suffix):
        raise ValueError("--path requiere una ruta relativa de la API.")
    parts = urlsplit(suffix)
    if (parts.scheme or parts.netloc or parts.fragment or "#" in suffix
            or not re.fullmatch(r"[a-zA-Z0-9_.:-]+(?:/[a-zA-Z0-9_.:-]+)*", parts.path)
            or any(seg in (".", "..") for seg in parts.path.split("/"))):
        raise ValueError("--path requiere una ruta relativa, por ejemplo wireless/settings.")
    return suffix


def validate_expected(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if is_sensitive(key):
                raise ValueError("El plan contiene un campo sensible que Dashboard no permite verificar aquí.")
            validate_expected(item)
    elif isinstance(value, list):
        for item in value:
            validate_expected(item)
    elif isinstance(value, str) and (value == REDACTED or redact(value) == REDACTED):
        raise ValueError("Un valor sensible u oculto no puede utilizarse como valor esperado.")


def prepare(entry, defaults):
    if not isinstance(entry, dict):
        raise ValueError("Cada comprobación debe ser un objeto JSON.")
    if set(entry) - (TARGETS | PARAMETERS | {"check", "path", "expect"}):
        raise ValueError("La comprobación contiene una opción desconocida.")
    target = {**defaults, **entry}
    if ("check" in entry) == ("path" in entry):
        raise ValueError("Selecciona exactamente uno entre check y path.")
    if "check" in entry:
        name = entry["check"]
        if not isinstance(name, str) or name not in CHECKS:
            raise ValueError("Comprobación desconocida. Consulta verify --list.")
        template = CHECKS[name]
    else:
        suffix = suffix_path(entry["path"])
        if "serial" in target:
            template = "devices/{serial}/"
        elif "network" in target:
            template = "networks/{network}/"
        elif "org" in target:
            template = "organizations/{org}/"
        else:
            raise ValueError("--path requiere --network, --serial o --org.")
    required = parameters(template)
    if (set(entry) & PARAMETERS) - set(required):
        raise ValueError("Sobran parámetros para el recurso seleccionado.")
    # A network supplied alongside a device constrains that device's membership.
    allowed_targets = set(required) & TARGETS
    if "serial" in required:
        allowed_targets.add("network")
    if (set(entry) & TARGETS) - allowed_targets:
        raise ValueError("El destino indicado no corresponde al recurso seleccionado.")
    values = {key: identifier(target.get(key), key) for key in required}
    path = "/" + template.format(**values)
    if "path" in entry:
        path += suffix
    expected = entry.get("expect", UNSET)
    validate_expected(expected)
    network = ""
    if "serial" in required and "network" in target:
        network = identifier(target["network"], "network")
    return Check(path, expected, values.get("serial", ""), network)


def parse_json(raw):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("El JSON contiene un campo duplicado.")
            result[key] = value
        return result

    def invalid_number(_):
        raise ValueError("El JSON contiene un número no válido.")

    return json.loads(raw, object_pairs_hook=unique, parse_constant=invalid_number)


def load_plan(filename, defaults):
    data = parse_json(Path(filename).read_text(encoding="utf-8-sig"))
    if (not isinstance(data, dict) or set(data) != {"checks"}
            or not isinstance(data["checks"], list) or not data["checks"]):
        raise ValueError("El plan debe contener una lista checks con al menos una comprobación.")
    checks = []
    for index, entry in enumerate(data["checks"], 1):
        try:
            if not isinstance(entry, dict) or "expect" not in entry:
                raise ValueError("Se requiere expect para verificar el resultado.")
            checks.append(prepare(entry, defaults))
        except ValueError as exc:
            raise ValueError("Comprobación {}: {}".format(index, exc)) from exc
    return checks


def execute(reader, checks, plan=False):
    counts = Counter()
    memberships = {}
    for check in checks:
        try:
            if check.network:
                if check.device not in memberships:
                    record = reader.get("/devices/" + check.device)
                    memberships[check.device] = record.get("networkId") if isinstance(record, dict) else None
                if memberships[check.device] != check.network:
                    raise ReadError("El dispositivo no pertenece a la red indicada o no se pudo confirmar la red.")
            actual = reader.get(check.path)
        except ReadError as exc:
            print("ERROR {} — {}".format(check.label, exc), file=sys.stderr)
            counts["error"] += 1
            continue
        if check.expected is UNSET:
            print(json.dumps(redact(actual), indent=2, ensure_ascii=True))
            continue
        differences = compare(check.expected, actual)
        if differences:
            counts["fail"] += 1
            print("FAIL " + check.label)
            for difference in differences:
                print("  " + difference)
        else:
            counts["pass"] += 1
            print("PASS " + check.label)
    if plan:
        print("PASS {} | FAIL {} | ERROR {}".format(counts["pass"], counts["fail"], counts["error"]))
    if counts["error"]:
        return 2
    return 1 if counts["fail"] else 0


def choose(label, rows):
    if not rows:
        raise ValueError("No hay opciones disponibles para " + label + ".")
    for i, (description, _) in enumerate(rows, 1):
        print("{}  {}".format(i, description))
    while True:
        selection = input(label + " [1-{}]: ".format(len(rows))).strip()
        if selection.isascii() and selection.isdigit() and 1 <= int(selection) <= len(rows):
            return rows[int(selection) - 1][1]
        print("Introduce uno de los números de la lista.")


def select_resource(reader, path, label, key):
    records = reader.get(path)
    if not isinstance(records, list):
        raise ReadError("Dashboard devolvió una lista de recursos no válida.")
    return choose(label, [
        ("{} ({})".format(row.get("name") or row.get("model") or "", row[key]), row)
        for row in records if isinstance(row, dict) and row.get(key)
    ])


def guided(reader, org=None):
    if org is None:
        org = select_resource(reader, "/organizations", "Organización", "id")["id"]
    org_path = "/organizations/" + identifier(org, "org")
    network = select_resource(reader, org_path + "/networks", "Red", "id")
    network_id = identifier(network["id"], "network")
    products = network.get("productTypes", [])
    available = [name for name in CHECKS if not products or PRODUCTS[name[:2]] in products]
    name = choose("Configuración", [(name, name) for name in available])
    entry = {"check": name}
    for key in parameters(CHECKS[name]):
        if key == "network":
            entry[key] = network_id
        elif key == "serial":
            filters = urlencode({"networkIds[]": network_id, "productTypes[]": PRODUCTS[name[:2]]})
            entry[key] = select_resource(reader, org_path + "/devices?" + filters, "Equipo", "serial")["serial"]
        else:
            entry[key] = input(key + ": ").strip()
    raw = input("Campos esperados en JSON (Enter para consultar): ").strip()
    if raw:
        entry["expect"] = parse_json(raw)
    return execute(reader, [prepare(entry, {"network": network_id})])


def parser():
    cli = argparse.ArgumentParser(prog="rid_meraki.py verify", description=__doc__)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--list", action="store_true", help="listar las comprobaciones disponibles")
    mode.add_argument("--check", metavar="NOMBRE", help="usar una comprobación de --list")
    mode.add_argument("--path", help="ruta GET relativa a una red, equipo u organización")
    mode.add_argument("--plan", metavar="ARCHIVO", help="verificar varias configuraciones con un plan JSON")
    cli.add_argument("--network", help="ID de la red")
    cli.add_argument("--serial", help="número de serie del equipo")
    cli.add_argument("--org", help="ID de la organización para una ruta relativa")
    cli.add_argument("--vlan", help="ID de la VLAN")
    cli.add_argument("--port", help="ID del puerto")
    cli.add_argument("--number", help="número de SSID (empieza en 0)")
    cli.add_argument("--expect", help="valor JSON esperado (objeto, lista o escalar)")
    return cli


def main(argv=None, selected_org=None):
    args = vars(parser().parse_args(argv))
    listing = args.pop("list")
    filename = args.pop("plan")
    entry = {k: v for k, v in args.items() if v is not None}
    try:
        if listing:
            if entry:
                raise ValueError("--list se ejecuta sin filtros.")
            for name, template in CHECKS.items():
                print("{:<16}  {}".format(name, " ".join("--" + k for k in parameters(template))))
            return 0
        if filename is not None:
            if set(entry) - TARGETS:
                raise ValueError("--plan solo admite destinos predeterminados.")
            checks = load_plan(filename, entry)
        elif entry:
            if "expect" in entry:
                entry["expect"] = parse_json(entry["expect"])
            checks = [prepare(entry, {})]
        else:
            checks = None
        key = os.environ.get("MERAKI_DASHBOARD_API_KEY")
        if not key:
            raise ValueError("Define MERAKI_DASHBOARD_API_KEY para consultar Dashboard.")
        reader = Reader(key)
        if checks is None:
            return guided(reader, selected_org)
        return execute(reader, checks, plan=filename is not None)
    except (ReadError, ValueError, OSError, EOFError) as exc:
        print("ERROR: {}".format(exc), file=sys.stderr)
        return 2
