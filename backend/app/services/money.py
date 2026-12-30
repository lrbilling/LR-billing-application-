from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

PAISE_PER_RUPEE = Decimal("100")
RUPEE_QUANT = Decimal("0.01")


def rupees_to_paise(amount: Decimal | str | int) -> int:
    """Convert a rupee amount to exact integer paise using ROUND_HALF_UP. Rejects floats."""
    if isinstance(amount, float):
        raise TypeError("Floats are not allowed for monetary values; pass Decimal, int, or str.")
    try:
        dec = amount if isinstance(amount, Decimal) else Decimal(str(amount))
    except InvalidOperation as exc:
        raise ValueError(f"Invalid monetary amount: {amount!r}") from exc
    if not dec.is_finite():
        raise ValueError("Monetary amount must be finite.")
    quantized = dec.quantize(RUPEE_QUANT, rounding=ROUND_HALF_UP)
    return int((quantized * PAISE_PER_RUPEE).to_integral_exact(rounding=ROUND_HALF_UP))


def paise_to_rupees(paise: int) -> Decimal:
    """Convert integer paise to an exact 2-decimal Decimal rupee value."""
    return (Decimal(paise) / PAISE_PER_RUPEE).quantize(RUPEE_QUANT, rounding=ROUND_HALF_UP)


def paise_to_json_number(paise: int) -> Decimal:
    """Serialize integer paise as Decimal (exact representation without float math)."""
    return paise_to_rupees(paise)
