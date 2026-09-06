"""
Stand-in for a real Distribution Company (DisCo) / smart-meter API.

In the real product, this module would be replaced by an actual client
that talks to a DisCo's token-vending API and/or IoT meter gateway.
Every function here is deterministic/fake so the rest of the backend
(wallet debit, ledger entries, meter state) can be built and tested
today, and swapped for a real integration later without touching
anything else.
"""
import random
import string

# Naira-per-kWh used only to make the mock token math plausible.
MOCK_TARIFF_NAIRA_PER_KWH = 209.5


def generate_mock_token() -> str:
    """Return a fake 20-digit token, matching the real STS token format."""
    return "".join(random.choices(string.digits, k=20))


def purchase_token(meter_number: str, amount_naira: float) -> dict:
    """
    Simulate sending a top-up request to the DisCo and receiving a
    token + kWh units back. Always 'succeeds' for MVP purposes.
    """
    units_kwh = round(amount_naira / MOCK_TARIFF_NAIRA_PER_KWH, 3)
    return {
        "meter_number": meter_number,
        "token_code": generate_mock_token(),
        "units_kwh": units_kwh,
        "status": "completed",
    }


def fetch_meter_snapshot(meter_number: str, current_units_kwh: float) -> dict:
    """
    Simulate a telemetry pull from the meter. Applies a small random
    amount of usage since last check, never below zero.
    """
    simulated_usage = round(random.uniform(0.1, 1.5), 3)
    new_units = max(0.0, round(current_units_kwh - simulated_usage, 3))
    return {"meter_number": meter_number, "units_kwh_remaining": new_units}
