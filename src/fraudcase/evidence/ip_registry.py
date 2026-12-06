"""IP ownership from a registry snapshot. Context, not evidence of location.

Looked up with RDAP (rdap.org, which forwards to ARIN / APNIC) on SNAPSHOT_DATE and stored in
data/lookups/ip_registry.csv, so the code runs offline and gives the same answer every time.
The interface (lookups.ip_intel) also carries VPN / hosting flags and the source date.

registry_country is the country of the organisation that holds the block. It is a coarse
proxy for where a user is: a CDN (CloudFront) or a VPN exit can sit anywhere. ARIN records
carry no country field; the holders below are US organisations, so they are marked US.

The snapshot shows who holds each block TODAY, not in September 2020 when the transactions
happened. Large, long-held blocks (the Senate /16) rarely change hands; small sub-blocks
(the Comcast business /28 and /29) and cloud ranges can. Read the holders as current, not
as proof of who held the IP at transaction time.
"""
from __future__ import annotations

from fraudcase.evidence.lookups import DEFAULT, IpIntel

# The snapshot itself lives in data/lookups/ip_registry.csv (one line per block).
_ROWS = DEFAULT.ip_intel.rows
SNAPSHOT_DATE = max(_ROWS["as_of"]) if len(_ROWS) else "n/a"

# (network, holder, kind, registry_country)
REGISTRY = list(zip(_ROWS["network"], _ROWS["holder"], _ROWS["kind"], _ROWS["registry_country"]))


def lookup(ip, intel: IpIntel | None = None) -> tuple[str | None, str | None, str | None]:
    """-> (holder, kind, registry_country), or (None, None, None) if invalid or not in the snapshot."""
    info = (intel or DEFAULT.ip_intel)(ip)
    return (info.holder, info.kind, info.registry_country) if info else (None, None, None)
