"""Tax rates."""
RATES = {"SA": 0.15, "GB": 0.20, "US": 0.0}


def tax_for(country: str, amount: float) -> float:
    return round(amount * RATES.get(country, 0.0), 2)
