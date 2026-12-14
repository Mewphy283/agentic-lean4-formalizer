"""Reproducible per-request estimates. Charges are supplied separately by the operator."""
from datetime import date
from decimal import Decimal, InvalidOperation


def amount(value):
    try:
        n = Decimal(str(value))
    except InvalidOperation:
        raise ValueError("invalid monetary amount") from None
    if not n.is_finite() or n < 0:
        raise ValueError("expected a finite nonnegative amount")
    return n


def string(value):
    return format(value.normalize(), "f")


def estimate(row, model):
    if not isinstance(model, dict):
        raise ValueError("unmapped model")
    if row.get("usage_status") != "known" or row.get("usage_note") == "reported_total_differs":
        raise ValueError("incomplete or inconsistent receipt")
    if row["kind"] == "host" and "threshold" in model:
        raise ValueError("host window lacks per-request boundaries")
    def count(key):
        n = row.get(key)
        if type(n) is not int or n < 0:
            raise ValueError("missing or invalid " + key)
        return n
    inp, out, cached = (count(k) for k in ("prompt_tokens", "completion_tokens", "cached_tokens"))
    written = count("cache_write_tokens")
    if cached + written > inp or row.get("tokens", inp+out) != inp+out:
        raise ValueError("inconsistent inclusive token counts")
    tier = "standard"
    if "threshold" in model:
        limit = model["threshold"]
        if type(limit) is not int or limit < 0:
            raise ValueError("invalid threshold")
        if inp > limit:
            tier = "long"
    rates = model.get(tier)
    if not isinstance(rates, dict):
        raise ValueError("missing rates for " + tier)
    quantities = dict(input=inp-cached-written, cached=cached, output=out)
    short, long = row.get("ttl_30m_tokens"), row.get("ttl_12h_tokens")
    if short is not None or long is not None:
        if any(type(n) is not int or n < 0 for n in (short, long)) or short+long != written:
            raise ValueError("inconsistent cache retention split")
    if written:
        if "write" in rates:
            quantities.update(write=written)
        elif short is not None:
            quantities.update(write_30m=short, write_12h=long)
        else:
            raise ValueError("missing cache retention split")
    total = sum((n * amount(rates.get(k)) for k, n in quantities.items() if n), Decimal(0))
    return total / 1_000_000, tier, quantities


def costs(rows, book):
    if not isinstance(book, dict) or not isinstance(book.get("models"), dict):
        raise ValueError("expected a price book with models")
    info = {}
    for field in ("version", "date", "source", "currency", "service_tier"):
        if not isinstance(book.get(field), str) or not book[field].strip():
            raise ValueError("missing price " + field)
        info[field] = book[field]
    date.fromisoformat(book["date"])
    entries, missing, subtotal = [], [], Decimal(0)
    # Identity mapping is explicit. Alias a model only by giving it a price entry.
    for row in rows:
        if row["kind"] not in ("call", "host") or row.get("backend") == "mock" or row.get("usage_status") == "n/a":
            continue
        model = row.get("server_model") or row.get("wire_model") or row.get("model")
        line = dict(event_id=row["event_id"], role=row.get("role"), model=model, requested=row.get("model"))
        try:
            cost, tier, quantities = estimate(row, book["models"].get(model))
            entries.append(dict(line, equivalent=string(cost), quantities=quantities, tier=tier))
            subtotal += cost
        except ValueError as exc:
            missing.append(dict(line, reason=str(exc)))
    expected = book.get("expected_requests")
    if expected is not None and (type(expected) is not int or expected != len(entries)+len(missing)):
        missing.append(dict(reason="request count differs from expected_requests"))
    result = dict(price_book=info, priced=entries, missing=missing, subtotal=string(subtotal) if entries else None,
                  api_equivalent=string(subtotal) if entries and not missing else None,
                  metered_paid=None, subscription=None)
    for key in ("metered_paid", "subscription"):
        if key not in book:
            continue
        receipt = book[key]
        if (not isinstance(receipt, dict) or receipt.get("run_id") != rows[0]["run_id"] or
                not all(isinstance(receipt.get(k), str) and receipt[k].strip()
                        for k in ("evidence", "currency", "scope"))):
            raise ValueError("expected run-specific evidence, currency and scope for "+key)
        result[key] = dict(receipt, amount=string(amount(receipt.get("amount"))))
    return result
