import math
from dataclasses import dataclass


@dataclass(frozen=True)
class DilutionInput:
    current_shares: float
    new_capital_needed: float
    issuance_price: float
    current_value_per_share: float


def run_dilution(inputs: DilutionInput) -> dict:
    """Dilution pro-forma, con credito por el capital captado.

    Una emision a valor de mercado es neutra: si se captan C dolares a un
    precio igual al valor por accion, el equity pasa a (E + C) y las acciones
    a (S + C/P), de modo que el valor por accion no cambia. Repartir el equity
    *pre-emision* sobre las acciones pro-forma (la version anterior) trata el
    capital captado como si tuviera valor cero, que es equivalente a emitir
    siempre con descuento y destruye valor en cualquier caso.
    """
    if not all(
        math.isfinite(v)
        for v in (
            inputs.current_shares, inputs.new_capital_needed,
            inputs.issuance_price, inputs.current_value_per_share,
        )
    ):
        # NaN pasa los <= de abajo y producía acciones/valor NaN con pinta
        # de resultado; inf en capital daba dilución del 100 % silenciosa.
        raise ValueError("dilution inputs must be finite")
    if inputs.current_shares <= 0:
        raise ValueError("current_shares must be positive")
    if inputs.issuance_price <= 0:
        raise ValueError("issuance_price must be positive")

    capital_raised = max(inputs.new_capital_needed, 0.0)
    new_shares = capital_raised / inputs.issuance_price
    pro_forma_shares = inputs.current_shares + new_shares
    dilution_pct = new_shares / pro_forma_shares if pro_forma_shares else 0

    pre_equity = inputs.current_value_per_share * inputs.current_shares
    post_equity = pre_equity + capital_raised
    diluted_value_per_share = post_equity / pro_forma_shares

    # Sin credito por la emission (comportamiento anterior, expuesto para
    # poder auditar cuanto valor destruia el supuesto).
    value_erosion_per_share = (
        pre_equity / pro_forma_shares if pro_forma_shares else None
    )
    # >1 = emision por encima del valor (acretiva), <1 = por debajo (dilutiva).
    # Con valor por acción <= 0 la prima no significa nada (emitir a 5 sobre
    # un valor de -3 daba prima -1,67, que se lee como descuento): None.
    issuance_premium = (
        inputs.issuance_price / inputs.current_value_per_share
        if inputs.current_value_per_share > 0
        else None
    )

    return {
        "new_shares": new_shares,
        "pro_forma_shares": pro_forma_shares,
        "dilution_pct": dilution_pct,
        "diluted_value_per_share": diluted_value_per_share,
        "capital_raised": capital_raised,
        "pre_equity_value": pre_equity,
        "post_equity_value": post_equity,
        "issuance_premium_to_value": issuance_premium,
        "value_per_share_without_issuance_credit": value_erosion_per_share,
        "trace": {
            "method": "pro_forma_equity_with_issuance_credit",
            "inputs": dict(inputs.__dict__),
            "note": (
                "value_per_share = (pre_equity + capital_raised) / pro_forma_shares. "
                "A market-price issuance is value-neutral; a discount dilutes."
            ),
        },
    }



def apply_dilution_to_value(
    value_per_share: float,
    dilution_pct: float,
    issuance_price: float | None = None,
) -> float:
    """Valor por acción tras una ampliación, con crédito por el capital.

    ``dilution_pct`` es ``new_shares / pro_forma_shares``. La forma
    pro-forma de :func:`run_dilution` es ``(E + C) / (S + N)``; con
    ``d = N / (S + N)`` y ``C = N * issuance_price`` equivale a
    ``value * (1 - d) + issuance_price * d``. El recorte anterior
    ``value * (1 - d)`` trataba el capital captado como si valiera cero:
    una ampliación a precio de mercado destruía valor en el papel, el
    objetivo caía cuando caía el precio (más acciones nuevas para el
    mismo hueco, recorte mayor) y subía cuando subía, sin que cambiara
    ningún fundamental. Con crédito, emitir al valor es neutro y emitir
    con descuento solo cuesta el descuento.

    Sin precio de emisión conocido no hay crédito que reconocer: queda
    el recorte puro, declarado por quien llama en su traza. Un valor no
    positivo no se diluye (acercarlo a cero rompería el orden de
    escenarios); la dilución se acota al 80 % como hasta ahora.
    """
    if not math.isfinite(value_per_share) or value_per_share <= 0:
        return value_per_share
    if not math.isfinite(dilution_pct):
        return value_per_share
    d = min(max(dilution_pct, 0.0), 0.80)
    if d == 0.0:
        return value_per_share
    if issuance_price is not None and math.isfinite(issuance_price) and issuance_price > 0:
        return value_per_share * (1.0 - d) + issuance_price * d
    return value_per_share * (1.0 - d)
