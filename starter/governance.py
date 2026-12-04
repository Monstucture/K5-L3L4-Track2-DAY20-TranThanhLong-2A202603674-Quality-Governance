import re

from lib.types import (AccessRequest, Classification, Decision, GatewayConnection,
                       PiiSpan, PiiType, Principal)
from lib.vn_codes import PROVINCE_CODES

_EMAIL = r"[A-Za-z0-9!#$%&'*+/=?^_\x60{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_\x60{|}~-]+)*@[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)*\.[A-Za-z]{2,63}"
_PHONE = r"(?:0|\+84)[ .-]?[35789](?:[ .-]?\d){8}"
_NATIONAL_ID = r"\d{12}"

_EMAIL_RE = re.compile(_EMAIL)
_PHONE_RE = re.compile(_PHONE)
_NATIONAL_ID_RE = re.compile(_NATIONAL_ID)

_SPAN_RE = re.compile(
    rf"(?P<EMAIL>(?<![A-Za-z0-9_.@]){_EMAIL}(?![A-Za-z0-9_@-]))"
    rf"|(?P<PHONE>(?<![A-Za-z0-9_.+-]){_PHONE}(?![A-Za-z0-9_]|[ .-]\d))"
    rf"|(?P<NATIONAL_ID>(?<![A-Za-z0-9_.-]){_NATIONAL_ID}(?![A-Za-z0-9_]|[ .-]\d))"
)

_QUERY = ("SELECT order_id, region, order_status, amount_vnd, masked_email, delivery_note "
          "FROM serving.orders_agent WHERE region = ? ORDER BY order_id")


def detect_pii(value: str | None) -> PiiType | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if _EMAIL_RE.fullmatch(text):
        return "EMAIL"
    if _PHONE_RE.fullmatch(text):
        return "PHONE"
    if _NATIONAL_ID_RE.fullmatch(text) and text[:3] in PROVINCE_CODES:
        return "NATIONAL_ID"
    return None


def find_pii_spans(text: str) -> list[PiiSpan]:
    if not text:
        return []
    spans: list[PiiSpan] = []
    for match in _SPAN_RE.finditer(text):
        pii_type = match.lastgroup
        if pii_type == "NATIONAL_ID" and match.group(pii_type)[:3] not in PROVINCE_CODES:
            continue
        spans.append(PiiSpan(start=match.start(), end=match.end(), type=pii_type))
    return spans


def classify_columns(samples: dict[str, list[str | None]],
                     threshold: float = 0.8) -> dict[str, Classification]:
    result: dict[str, Classification] = {}
    for col, values in samples.items():
        usable = [v for v in values if isinstance(v, str) and v.strip()]
        if not usable:
            result[col] = "restricted"
            continue
        hits = sum(1 for v in usable if detect_pii(v) is not None)
        result[col] = "restricted" if hits / len(usable) >= threshold else "internal"
    return result


def decide(principal: Principal | None, request: AccessRequest) -> Decision:
    if principal is None or principal.principal_id != request.principal_id:
        return Decision(allow=False, reason="UNKNOWN_PRINCIPAL", region=None)
    if principal.role != "agent":
        return Decision(allow=False, reason="ROLE_DENIED", region=None)
    if request.action != "read":
        return Decision(allow=False, reason="ACTION_DENIED", region=None)
    if request.resource != "orders_agent":
        return Decision(allow=False, reason="RESOURCE_DENIED", region=None)
    if not principal.region or request.region != principal.region:
        return Decision(allow=False, reason="REGION_DENIED", region=None)
    return Decision(allow=True, reason="ALLOW_REGION", region=principal.region)


def read_orders(con: GatewayConnection, decision: Decision) -> list[dict]:
    if not decision.allow or not decision.region:
        return []
    cursor = con.execute(_QUERY, [decision.region])
    columns = [col[0] for col in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]