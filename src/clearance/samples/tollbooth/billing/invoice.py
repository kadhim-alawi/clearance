"""Invoices."""
from billing.tax import tax_for


def total(country: str, lines: list[float]) -> float:
    subtotal = sum(lines)
    return round(subtotal + tax_for(country, subtotal), 2)
