"""IP ownership from a registry snapshot. Context, not evidence of location.

Looked up with RDAP (rdap.org, which forwards to ARIN / APNIC) on SNAPSHOT_DATE and stored
here so the code runs offline and gives the same answer every time.

registry_country is the country of the organisation that holds the block. It is a coarse
proxy for where a user is: a CDN (CloudFront) or a VPN exit can sit anywhere. ARIN records
carry no country field; the holders below are US organisations, so they are marked US.

The snapshot shows who holds each block TODAY, not in September 2020 when the transactions
happened. Large, long-held blocks (the Senate /16) rarely change hands; small sub-blocks
(the Comcast business /28 and /29) and cloud ranges can. Read the holders as current, not
as proof of who held the IP at transaction time.
"""
from __future__ import annotations

import ipaddress

SNAPSHOT_DATE = "2026-12-05"

# (network, holder, kind, registry_country)
REGISTRY = [
    ("118.69.0.0/16", "FPT Telecom", "residential ISP", "VN"),
    ("113.160.0.0/11", "VNPT", "residential ISP", "VN"),
    ("14.160.0.0/11", "VNPT", "residential ISP", "VN"),
    ("103.252.200.0/22", "MyRepublic", "residential ISP", "SG"),
    ("156.33.0.0/16", "United States Senate", "government", "US"),
    ("13.32.0.0/15", "Amazon CloudFront", "datacenter / CDN", "US"),
    ("98.136.0.0/14", "Yahoo", "datacenter", "US"),
    ("173.166.164.120/29", "Comcast (business customer)", "ISP", "US"),
    ("173.166.175.112/28", "Comcast (business customer)", "ISP", "US"),
]
_NETWORKS = [(ipaddress.ip_network(n), holder, kind, cc) for n, holder, kind, cc in REGISTRY]


def lookup(ip) -> tuple[str | None, str | None, str | None]:
    """-> (holder, kind, registry_country), or (None, None, None) if invalid or not in the snapshot."""
    try:
        addr = ipaddress.ip_address(str(ip).strip())
    except ValueError:
        return None, None, None
    for net, holder, kind, cc in _NETWORKS:
        if addr in net:
            return holder, kind, cc
    return None, None, None
