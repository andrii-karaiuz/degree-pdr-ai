from enum import Enum


class VehicleCategory(str, Enum):
    A='A'; A1='A1'; B='B'; B1='B1'; BE='BE'; C='C'; C1='C1'
    CE='CE'; C1E='C1E'; D='D'; D1='D1'; DE='DE'; D1E='D1E'; T='T'


def category_codes(categories):
    """Canonical order and uniqueness; unknown query values are rejected by FastAPI."""
    selected=set(categories or [])
    return [c.value for c in VehicleCategory if c in selected]
