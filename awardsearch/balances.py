"""Load and validate the user's points/miles balances from a YAML file."""
from __future__ import annotations

from pathlib import Path

from .models import PointsBalance
from . import transfers

try:
    import yaml
except ImportError:  # pragma: no cover - dependency guard
    yaml = None


class BalancesError(Exception):
    pass


def load_balances(path: str | Path) -> list[PointsBalance]:
    if yaml is None:
        raise BalancesError(
            "PyYAML is not installed. Run: pip install -r requirements.txt"
        )
    p = Path(path)
    if not p.exists():
        raise BalancesError(
            f"Balances file not found: {p}\n"
            f"Copy config/balances.example.yaml to {p.name} and fill in your numbers."
        )
    data = yaml.safe_load(p.read_text()) or {}
    raw = data.get("balances", data)  # allow a top-level 'balances:' or a bare map
    if not isinstance(raw, dict):
        raise BalancesError("Expected a mapping of program-code: amount in the balances file.")

    balances: list[PointsBalance] = []
    unknown: list[str] = []
    for code, amount in raw.items():
        code = str(code).strip().upper()
        if code not in transfers.PROGRAMS:
            unknown.append(code)
            continue
        try:
            amt = int(amount)
        except (TypeError, ValueError):
            raise BalancesError(f"Balance for {code} is not a whole number: {amount!r}")
        if amt < 0:
            raise BalancesError(f"Balance for {code} is negative: {amt}")
        if amt > 0:
            balances.append(PointsBalance(code, amt))

    if unknown:
        known = ", ".join(sorted(transfers.PROGRAMS))
        raise BalancesError(
            "Unknown program code(s): "
            + ", ".join(unknown)
            + f"\nValid codes are: {known}"
        )
    return balances
