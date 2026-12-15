import math
from dataclasses import dataclass


@dataclass(frozen=True)
class DCFInputs:
    revenue: float
    revenue_growth: float
    fcf_margin: float
    wacc: float
    terminal_growth: float
    net_debt: float
    shares_outstanding: float
    years: int = 5
    # Otros derechos sobre el EV que no son del accionista común (puente
    # completo EV -> equity: Damodaran, *Investment Valuation*, cap. 16; CFA
    # Level II, "Free Cash Flow Valuation"). Valor contable reportado; 0 si el
    # emisor no los declara (lo habitual cuando no existen).
    minority_interest: float = 0.0
    preferred_stock: float = 0.0


@dataclass(frozen=True)
class ConvergenceDCFInputs:
    """DCF con convergencia de margen (empresas de alto crecimiento con el
    margen aún inmaduro, p. ej. RKLB: quema hoy, margen objetivo de madurez).

    El margen FCF parte del REPORTADO (puede ser negativo: es un hecho, no se
    maquilla) y converge linealmente al margen objetivo en ``years`` años. El
    objetivo debe venir con fuente (InferredInput validado): nunca se inventa.
    El valor terminal se calcula sobre el margen YA convergido del último año.
    """

    revenue: float
    revenue_growth: float
    initial_fcf_margin: float
    target_fcf_margin: float
    wacc: float
    terminal_growth: float
    net_debt: float
    shares_outstanding: float
    years: int = 5
    minority_interest: float = 0.0
    preferred_stock: float = 0.0


@dataclass(frozen=True)
class DCFResult:
    enterprise_value: float
    equity_value: float
    value_per_share: float
    forecast: list[dict]
    trace: dict


class WaccNotAboveTerminalGrowthError(ValueError):
    """WACC <= crecimiento terminal: la perpetuidad de Gordon no está definida.

    Es una condición de los DATOS (p. ej. una empresa muy apalancada con
    deuda barata y WACC calculado bajo), no un fallo de programación. Sigue
    siendo ``ValueError`` con el mismo mensaje para las funciones puras; los
    motores y ``ValuationService`` la distinguen para declarar ese camino de
    valoración no válido sin tumbar la valoración (ni la tesis) entera.
    """

    def __init__(self) -> None:
        super().__init__("wacc must be greater than terminal_growth")


class TerminalFCFNotPositiveError(ValueError):
    """El flujo terminal no sostiene una perpetuidad de Gordon positiva."""

    def __init__(self, message: str = "terminal fcf must be positive") -> None:
        super().__init__(message)


def _validate_common(
    *, revenue: float, revenue_growth: float, wacc: float,
    terminal_growth: float, net_debt: float, shares_outstanding: float,
    years: int, minority_interest: float, preferred_stock: float,
    margins: tuple[float, ...],
) -> None:
    # NaN pasa cualquier comparación (<= da False): sin este chequeo un
    # ingreso NaN producía un valor por acción NaN con status ok aguas
    # arriba. Ingresos negativos con margen negativo daban FCF positivo
    # inventado, y un crecimiento <= -100 % alterna el signo de los
    # ingresos año a año. (Minoritarios negativos NO se rechazan: un
    # déficit atribuible a minoritarios es un saldo contable real y suma
    # al equity en el puente.)
    numeric = (
        revenue, revenue_growth, wacc, terminal_growth, net_debt,
        shares_outstanding, minority_interest, preferred_stock, *margins,
    )
    if not all(math.isfinite(v) for v in numeric):
        raise ValueError("dcf inputs must be finite")
    if revenue <= 0:
        # Subclase histórica: los motores capturan TerminalFCFNotPositiveError
        # para declarar el camino no válido sin tumbar la valoración.
        raise TerminalFCFNotPositiveError("revenue must be positive for a fcff dcf")
    if revenue_growth <= -1:
        raise ValueError("revenue_growth must be greater than -1")
    if shares_outstanding <= 0:
        raise ValueError("shares_outstanding must be positive")
    if wacc <= terminal_growth:
        raise WaccNotAboveTerminalGrowthError()
    if years < 1:
        raise ValueError("years must be at least 1")
    if 1 + wacc <= 0:
        # (1 + wacc) ** year alternaria de signo con un WACC <= -1: los
        # factores de descuento darian negativos y el valor presente, inventado.
        raise ValueError("wacc must be greater than -1")


def run_dcf(inputs: DCFInputs) -> DCFResult:
    _validate_common(
        revenue=inputs.revenue, revenue_growth=inputs.revenue_growth,
        wacc=inputs.wacc, terminal_growth=inputs.terminal_growth,
        net_debt=inputs.net_debt, shares_outstanding=inputs.shares_outstanding,
        years=inputs.years, minority_interest=inputs.minority_interest,
        preferred_stock=inputs.preferred_stock, margins=(inputs.fcf_margin,),
    )

    forecast = []
    present_value = 0.0
    revenue = inputs.revenue

    for year in range(1, inputs.years + 1):
        revenue *= 1 + inputs.revenue_growth
        fcf = revenue * inputs.fcf_margin
        discount_factor = (1 + inputs.wacc) ** year
        pv_fcf = fcf / discount_factor
        present_value += pv_fcf
        forecast.append(
            {
                "year": year,
                "revenue": revenue,
                "fcf": fcf,
                "discount_factor": discount_factor,
                "pv_fcf": pv_fcf,
            }
        )

    terminal_fcf = forecast[-1]["fcf"] * (1 + inputs.terminal_growth)
    if terminal_fcf <= 0:
        raise TerminalFCFNotPositiveError()
    terminal_value = terminal_fcf / (inputs.wacc - inputs.terminal_growth)
    pv_terminal_value = terminal_value / ((1 + inputs.wacc) ** inputs.years)
    enterprise_value = present_value + pv_terminal_value
    equity_value = (
        enterprise_value - inputs.net_debt - inputs.minority_interest - inputs.preferred_stock
    )
    value_per_share = equity_value / inputs.shares_outstanding

    # El valor terminal se lleva la mayor parte del EV en casi cualquier DCF de
    # 5 años, y su peso crece sin límite al acercarse el WACC al g. Con un
    # spread de 1 pp, el mismo modelo da 96x más de valor. Se expone el peso
    # y el spread para que quien lee el resultado vea de cuanto depende.
    terminal_share = (
        pv_terminal_value / enterprise_value if enterprise_value > 0 else None
    )
    spread = inputs.wacc - inputs.terminal_growth

    return DCFResult(
        enterprise_value=enterprise_value,
        equity_value=equity_value,
        value_per_share=value_per_share,
        forecast=forecast,
        trace={
            "method": "fcff_dcf",
            "inputs": inputs.__dict__,
            "terminal_fcf": terminal_fcf,
            "terminal_value": terminal_value,
            "pv_terminal_value": pv_terminal_value,
            "pv_explicit_fcf": present_value,
            "wacc_minus_growth": spread,
            "pv_terminal_share_of_ev": terminal_share,
            "equity_bridge": {
                "enterprise_value": enterprise_value,
                "net_debt": inputs.net_debt,
                "minority_interest": inputs.minority_interest,
                "preferred_stock": inputs.preferred_stock,
                "equity_value": equity_value,
            },
        },
    )



def run_dcf_margin_convergence(inputs: ConvergenceDCFInputs) -> DCFResult:
    """run_dcf con margen convergente en vez de constante.

    Misma matemática de descuento y puente EV -> equity que ``run_dcf``; el
    terminal usa el margen del último año explícito (ya convergido al objetivo).
    Si el FCF del último año (el que alimenta el terminal) no es positivo, la
    perpetuidad no tiene sentido y se rechaza: convergir no alcanza madurez.
    """
    _validate_common(
        revenue=inputs.revenue, revenue_growth=inputs.revenue_growth,
        wacc=inputs.wacc, terminal_growth=inputs.terminal_growth,
        net_debt=inputs.net_debt, shares_outstanding=inputs.shares_outstanding,
        years=inputs.years, minority_interest=inputs.minority_interest,
        preferred_stock=inputs.preferred_stock,
        margins=(inputs.initial_fcf_margin, inputs.target_fcf_margin),
    )

    forecast = []
    present_value = 0.0
    revenue = inputs.revenue
    step = (inputs.target_fcf_margin - inputs.initial_fcf_margin) / inputs.years

    for year in range(1, inputs.years + 1):
        revenue *= 1 + inputs.revenue_growth
        margin = inputs.initial_fcf_margin + step * year
        fcf = revenue * margin
        discount_factor = (1 + inputs.wacc) ** year
        pv_fcf = fcf / discount_factor
        present_value += pv_fcf
        forecast.append(
            {
                "year": year,
                "revenue": revenue,
                "fcf_margin": margin,
                "fcf": fcf,
                "discount_factor": discount_factor,
                "pv_fcf": pv_fcf,
            }
        )

    if forecast[-1]["fcf"] <= 0:
        raise TerminalFCFNotPositiveError(
            "converged fcf must be positive: the terminal year still burns cash"
        )

    terminal_fcf = forecast[-1]["fcf"] * (1 + inputs.terminal_growth)
    if terminal_fcf <= 0:
        raise TerminalFCFNotPositiveError()
    terminal_value = terminal_fcf / (inputs.wacc - inputs.terminal_growth)
    pv_terminal_value = terminal_value / ((1 + inputs.wacc) ** inputs.years)
    enterprise_value = present_value + pv_terminal_value
    equity_value = (
        enterprise_value - inputs.net_debt - inputs.minority_interest - inputs.preferred_stock
    )
    value_per_share = equity_value / inputs.shares_outstanding
    terminal_share = (
        pv_terminal_value / enterprise_value if enterprise_value > 0 else None
    )

    return DCFResult(
        enterprise_value=enterprise_value,
        equity_value=equity_value,
        value_per_share=value_per_share,
        forecast=forecast,
        trace={
            "method": "fcff_dcf_margin_convergence",
            "inputs": inputs.__dict__,
            "terminal_fcf": terminal_fcf,
            "terminal_value": terminal_value,
            "pv_explicit_fcf": present_value,
            "pv_terminal_value": pv_terminal_value,
            "terminal_value_share": terminal_share,
            "wacc_terminal_spread": inputs.wacc - inputs.terminal_growth,
        },
    )
