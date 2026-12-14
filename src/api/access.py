"""The local API only serves native clients on loopback."""
from ipaddress import ip_address


def local_native(ws):
    try:
        return (ws.client is not None and ip_address(ws.client.host).is_loopback
                and all(h not in ws.headers for h in ("origin", "forwarded", "x-forwarded-for")))
    except ValueError:
        return False
