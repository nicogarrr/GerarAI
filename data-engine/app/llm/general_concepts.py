"""Reviewed local glossary. No model output, provider call or private context."""
from __future__ import annotations

import re
import unicodedata

# Public definitions, not current market data or personalized recommendations.
DEFINITIONS: dict[str, str] = {
    "PER": "El PER relaciona el precio de una acción con el beneficio por acción: PER = precio por acción / beneficio por acción. Indica cuánto precio corresponde a cada unidad de beneficio. Con beneficios negativos o muy pequeños pierde utilidad. No incorpora por sí solo deuda, crecimiento ni calidad del beneficio; un PER bajo no demuestra que una acción esté barata.",
    "EBITDA": "El EBITDA es el resultado antes de intereses, impuestos, depreciaciones y amortizaciones. Ayuda a comparar resultados operativos, pero no equivale al flujo de caja: no descuenta inversiones, cambios en el capital circulante ni pagos de deuda. Los ajustes del EBITDA ajustado pueden variar entre empresas y deben comprobarse en su definición.",
    "ETF": "Un ETF es un fondo cuyas participaciones cotizan en bolsa. Puede seguir un índice o una estrategia propia. Su exposición depende de lo que contiene, no de la etiqueta ETF. Tiene costes y riesgos; algunos usan derivados o apalancamiento. El precio de negociación puede diferir de su valor liquidativo.",
    "dividendo": "Un dividendo es una distribución a los accionistas, normalmente en efectivo, acordada por la empresa. No está garantizado y puede reducirse o suspenderse. La rentabilidad por dividendo relaciona el dividendo por acción con su precio, pero no mide por sí sola la rentabilidad total ni la sostenibilidad de los pagos.",
    "deuda": "La deuda es financiación que debe devolverse según unas condiciones, habitualmente con intereses. Para entenderla importan importe, vencimientos, tipo de interés, garantías y capacidad de generar caja. La deuda bruta no descuenta el efectivo; la deuda neta sí lo hace según la definición utilizada. No todo pasivo contable es deuda financiera.",
    "ingresos": "Los ingresos son los importes reconocidos por la actividad de una empresa durante un periodo según sus normas contables. No son beneficio: todavía deben descontarse costes y otros gastos. Tampoco equivalen necesariamente a cobros, porque el reconocimiento del ingreso y la entrada de efectivo pueden ocurrir en momentos distintos.",
    "beneficio": "El beneficio es el resultado de restar los gastos a los ingresos del periodo según el nivel considerado. Beneficio bruto, operativo y neto descuentan partidas diferentes. Un beneficio contable no equivale necesariamente a efectivo disponible y puede incluir partidas extraordinarias o sin movimiento de caja.",
    "margen": "Un margen expresa un resultado como proporción de los ingresos: margen = resultado / ingresos. El margen bruto, operativo y neto usan resultados distintos. Compararlo exige mantener la misma definición, periodo y actividad. Un margen alto por sí solo no demuestra crecimiento, rentabilidad sobre el capital ni generación de caja.",
    "inflación": "La inflación es el aumento del nivel general de precios durante un periodo, medido mediante un índice de una cesta de bienes y servicios. Reduce el poder adquisitivo del dinero cuando los ingresos no aumentan al mismo ritmo. El índice agregado puede diferir de la experiencia de una persona. Desinflación significa que los precios crecen más despacio, no necesariamente que bajen.",
    "interés compuesto": "El interés compuesto acumula rendimientos sobre el capital inicial y sobre rendimientos anteriores que permanecen invertidos. Con una tasa constante por periodo, el capital final es capital inicial multiplicado por (1 + tasa) elevado al número de periodos. Es un modelo simplificado: tasas variables, costes, impuestos y pérdidas cambian el resultado real.",
    "diversificación": "La diversificación reparte exposición entre activos, emisores o factores de riesgo distintos. Puede reducir el riesgo concentrado, pero no elimina las pérdidas ni todos los riesgos del mercado. Tener muchos activos no basta si responden de forma parecida. Sus correlaciones pueden cambiar, especialmente durante periodos de tensión.",
    "precio de mercado": "El precio de mercado es el precio al que un activo se negocia en un momento dado. Depende de las órdenes y condiciones del mercado. No es necesariamente su valor económico estimado ni el importe al que podría negociarse una posición grande. Liquidez, diferencial entre oferta y demanda y momento de ejecución influyen.",
    "capitalización bursátil": "La capitalización bursátil es el precio por acción multiplicado por las acciones en circulación. Mide el valor de mercado del capital de los accionistas, no el valor de toda la empresa incluyendo deuda. Puede cambiar por el precio y por emisiones o recompras de acciones. La cifra depende del momento y del recuento usado.",
    "BPA": "El beneficio por acción (BPA) divide el beneficio atribuible a los accionistas ordinarios entre el número medio ponderado de acciones del periodo. El BPA diluido incorpora instrumentos potencialmente dilutivos cuando procede. No equivale a efectivo por acción. Recompras, emisiones y partidas extraordinarias pueden afectar a su evolución.",
    "flujo de caja libre": "El flujo de caja libre suele calcularse como flujo de caja operativo menos inversiones de capital, aunque no tiene una única definición universal. Conviene distinguir el flujo disponible para toda la empresa del disponible para accionistas. Puede diferir mucho del beneficio contable por inversiones, capital circulante y partidas sin salida de efectivo.",
    "ROE": "El ROE relaciona el beneficio neto atribuible a los accionistas con sus fondos propios, a menudo medios del periodo. Mide rentabilidad contable sobre ese capital. La deuda, las recompras y unos fondos propios reducidos pueden elevarlo sin mejorar el negocio. Con patrimonio negativo su interpretación es especialmente problemática.",
    "ROIC": "El ROIC relaciona el resultado operativo después de impuestos con el capital invertido en la actividad. Busca medir la rentabilidad del capital empleado. Su cálculo varía según los ajustes del resultado y la definición de capital invertido, por lo que las comparaciones exigen criterios consistentes.",
    "valor de empresa": "El valor de empresa suele partir de la capitalización bursátil, añadir deuda financiera y otras reclamaciones sobre el negocio y restar efectivo. Los ajustes por arrendamientos, minoritarios y otros activos pueden variar. No es lo mismo que el valor de mercado de las acciones ni una valoración intrínseca demostrada.",
    "balance": "El balance muestra activos, pasivos y patrimonio neto en una fecha. Su identidad básica es activo = pasivo + patrimonio neto. Es una fotografía contable, no una medida directa del valor de mercado ni un registro de todos los cobros y pagos. Las notas explican criterios y partidas que el resumen puede ocultar.",
    "flujo de caja": "El flujo de caja describe entradas y salidas de efectivo durante un periodo. El estado de flujos las agrupa en actividades operativas, de inversión y de financiación. Una entrada de efectivo puede proceder de nueva deuda y no de beneficios; por eso el cambio total de caja no mide por sí solo el desempeño del negocio.",
    "bono": "Un bono es un instrumento de deuda con condiciones de intereses y devolución. Su precio puede variar por tipos de interés, riesgo de crédito y liquidez. Cupón y rentabilidad no son lo mismo: la rentabilidad depende también del precio y de los pagos que finalmente se reciban. Mantenerlo hasta vencimiento no elimina el riesgo de impago.",
    "acción": "Una acción representa una participación en el capital de una empresa, con derechos que dependen de su clase y de las normas aplicables. Su precio y sus dividendos pueden variar. En una liquidación los accionistas cobran después de los acreedores, por lo que pueden perder toda su aportación.",
    "índice bursátil": "Un índice bursátil resume la evolución de una cesta de valores mediante unas reglas de selección y ponderación. No todos ponderan por capitalización ni reinvierten dividendos. Un índice de precios y otro de rentabilidad total pueden mostrar resultados distintos. El índice es una medida; los productos que lo siguen tienen costes y posibles diferencias de seguimiento.",
    "tipo de interés": "El tipo de interés expresa el coste o rendimiento del dinero por periodo respecto al capital. Para compararlo importan periodicidad, capitalización y comisiones. El tipo nominal no siempre coincide con la tasa anual efectiva. El tipo real considera el efecto de la inflación, con resultados distintos según la medida utilizada.",
    "deuda neta": "La deuda neta suele ser deuda financiera menos efectivo y equivalentes disponibles. No existe una definición única: pueden variar el tratamiento de arrendamientos, inversiones líquidas y efectivo restringido. Una cifra negativa indica más caja que la deuda incluida en ese cálculo, pero no prueba por sí sola ausencia de otros compromisos.",
    "activo": "Un activo contable es un recurso económico controlado por una entidad como resultado de hechos pasados. Puede ser efectivo, una cuenta a cobrar, un inmueble o un derecho intangible, entre otros. Su importe contable no tiene por qué coincidir con su valor de mercado ni con el efectivo recuperable.",
    "pasivo": "Un pasivo es una obligación presente de transferir un recurso económico derivada de hechos pasados. Incluye, entre otras partidas, deudas, cuentas a pagar y determinadas provisiones. No todos los pasivos tienen intereses ni el mismo plazo. Importe, vencimientos y condiciones ayudan a interpretar la obligación.",
    "patrimonio neto": "El patrimonio neto es la diferencia contable entre activos y pasivos. Incluye aportaciones de los propietarios y resultados acumulados, entre otras partidas. No equivale a capitalización bursátil ni al importe que recibirían necesariamente los accionistas si se liquidara la empresa.",
    "amortización": "En contabilidad, la amortización distribuye el coste de ciertos activos a lo largo de su vida útil; según el contexto puede distinguirse de la depreciación de activos materiales. No representa necesariamente una salida de caja en ese periodo. En deuda, amortizar significa devolver principal, que es un uso distinto del término.",
    "rentabilidad": "La rentabilidad relaciona el resultado obtenido con el capital o precio inicial durante un periodo. En un activo, la rentabilidad total incluye cambios de precio y distribuciones recibidas, con ajustes cuando procede. Compararla exige el mismo plazo y criterio de costes e impuestos. Una rentabilidad pasada no garantiza resultados futuros.",
    "volatilidad": "La volatilidad mide la variación de una serie de rendimientos durante un periodo y suele expresarse con una desviación típica. Depende de la frecuencia y ventana elegidas. Describe fluctuaciones, no todas las formas de riesgo: no mide por sí sola impago, liquidez o pérdida permanente.",
    "liquidez": "La liquidez puede referirse a la capacidad de negociar un activo con rapidez y sin alterar mucho su precio, o a la capacidad de una entidad para afrontar pagos próximos. Son sentidos distintos. Un activo cotizado no siempre es líquido y una empresa rentable puede tener dificultades de caja.",
    "apalancamiento": "El apalancamiento amplía una exposición mediante deuda, derivados u otros compromisos. Puede aumentar tanto ganancias como pérdidas respecto al capital propio. Sus riesgos dependen de garantías, vencimientos y condiciones de financiación. No se limita a la deuda que aparece de forma evidente en el balance.",
    "dilución": "La dilución es la reducción de la participación relativa o de ciertas magnitudes por acción al aumentar las acciones o los derechos que pueden convertirse en ellas. Su efecto económico depende del precio y del uso de los recursos obtenidos. No toda emisión destruye valor, aunque sí puede cambiar el reparto de propiedad.",
    "valor contable": "El valor contable es el importe registrado de un activo, pasivo o patrimonio según las normas contables. Para acciones suele usarse el patrimonio atribuible por acción. No es una estimación automática del valor de mercado o de liquidación. Activos no reconocidos, deterioros y criterios contables pueden afectar a la comparación.",
    # El DCA de GerarAI (app/services/dca_signal_engine.py): niveles 1X-4X y recortes.
    "DCA": "El DCA (dollar-cost averaging, o promediar el coste) es invertir una cantidad fija cada cierto tiempo, normalmente cada mes, compre caro o barato, para no depender de acertar el momento. En GerarAI el DCA va por niveles: cada mes, con cierres mensuales y sin mirar al futuro, la fórmula da a cada valor un nivel de 1X a 4X, que es el múltiplo de tu aportación base que tocaría ese mes. Sube cuanto más lejos está el precio de su media larga, ajustado por volatilidad, y cuanto más cae desde máximos (4X es la zona de compra extrema). Cuando el precio se estira mucho al alza, marca un recorte suave o fuerte (Light/Strong Trim). Es una regla de ritmo de compra, no una valoración de la empresa ni una orden.",
    # Tanda 2026-10-20 (apuntes manuscritos de Nico): mismas reglas - definiciones
    # revisadas, sin LLM, sin datos de mercado ni recomendaciones.
    "WACC": "El WACC (coste medio ponderado de capital) es el coste de financiar una empresa ponderando el coste de los fondos propios y el de la deuda según su peso en la financiación. Se usa como tasa de descuento y como referencia para el ROIC: si la rentabilidad del capital invertido no supera el WACC, la empresa no crea valor. Su cálculo depende de hipótesis como la beta o la prima de riesgo; dos analistas pueden obtener WACC distintos y defendibles.",
    "CFROI": "El CFROI (cash flow return on investment) estima la rentabilidad de la inversión a partir de sus flujos de caja. Su formulación completa usa una tasa interna de rentabilidad sobre la inversión bruta, con ajustes por inflación y vida útil de los activos. No es simplemente flujo de caja dividido por activos. Las aproximaciones deben declarar fórmula y límites antes de compararse con el coste de capital.",
    "foso competitivo": "Un foso competitivo (moat) es una ventaja que protege los beneficios de una empresa frente a la competencia durante años: marca, costes menores, costes de cambio, efectos de red o barreras regulatorias, entre otras. El término lo popularizó Buffett. No toda ventaja dura: conviene preguntarse qué la sostiene y si seguirá existiendo dentro de diez años. Un foso sin buen precio de compra no garantiza una buena inversión.",
    "beneficio del propietario": "El beneficio del propietario (owner earnings), descrito por Buffett en 1986, parte del beneficio contable, suma depreciación, amortización y ciertos cargos sin salida de caja, y resta la inversión media necesaria para mantener la posición competitiva y el volumen del negocio, incluidas las necesidades adicionales de capital circulante. La inversión de mantenimiento exige juicio y no siempre se publica por separado. No equivale automáticamente al FCF ni a beneficio neto más D&A menos capex total.",
    "capex de mantenimiento y de crecimiento": "El capex de mantenimiento busca conservar la capacidad y la posición competitiva actuales; el de crecimiento busca ampliarlas. Ambos suponen salidas de caja y pueden capitalizarse contablemente. Separarlos ayuda a estimar la caja que generaría el negocio sin expansión, pero no hay una regla universal: muchas empresas no publican el desglose. D&A puede servir de aproximación, no prueba cuánto mantenimiento necesita el negocio.",
    "trampa de valor": "Una trampa de valor es una acción que parece barata por sus múltiplos pero cuyo negocio se deteriora de forma permanente: beneficios que caen, ventaja competitiva perdida o deuda excesiva. El precio bajo descuenta un empeoramiento real, no una oportunidad. Para distinguirla de una ganga hay que comprobar si la generación de caja y la posición competitiva se mantienen. Que una acción haya caído mucho no es evidencia de que esté barata.",
    "ciclo económico": "El ciclo económico es la alternancia de fases de expansión y contracción de la actividad, el empleo y los beneficios. No tiene duración fija ni se puede predecir con precisión. Afecta de forma distinta a cada sector: las empresas cíclicas amplifican el ciclo y las defensivas lo atenúan. Valorar una cíclica con los beneficios del mejor momento del ciclo sobreestima su capacidad normal de generar caja.",
    "curva de tipos": "La curva de tipos relaciona rendimientos y vencimientos de instrumentos de deuda comparables en una fecha. Para deuda pública suele usarse un mismo emisor o una curva de referencia homogénea. Puede tener pendiente positiva, plana o invertida. Refleja expectativas de tipos futuros y primas por plazo y riesgo. Una inversión de la curva no es un calendario seguro de recesión.",
    "deflación": "La deflación es el descenso sostenido del nivel general de precios, distinto de la desinflación, que es una menor tasa de subida. Puede deberse a una demanda débil o a mejoras de oferta y productividad; sus efectos dependen de la causa. Puede aumentar el peso real de deudas nominales y, cuando se espera que continúe, aplazar parte del gasto. Una bajada aislada de un producto no demuestra deflación.",
    "banco central": "Un banco central es la institución pública que emite la moneda, fija los tipos de interés oficiales y vela por la estabilidad de precios y del sistema financiero; en la zona euro es el BCE y en Estados Unidos la Reserva Federal. Sus decisiones de tipos afectan al coste de la deuda, a la valoración de los activos y a la inflación. Su independencia formal no elimina el debate sobre sus criterios y errores.",
    "compounder": "Un compounder (componedor) es una empresa capaz de reinvertir sus beneficios a rentabilidades altas durante muchos años, de modo que su valor crece de forma compuesta. La clave no es solo que crezca, sino que cada euro retenido rinda por encima de su coste de capital. Son negocios poco frecuentes; el riesgo es pagar de más por ellos o confundir crecimiento pasado con capacidad futura.",
    "spin-off": "Un spin-off es la separación de una división o filial como empresa independiente, repartiendo sus acciones entre los accionistas existentes, normalmente sin que paguen por ellas. El motivo declarado suele ser dar foco a cada negocio. Puede crear o destruir valor según la calidad de lo escindido, la deuda que se le cargue y las condiciones de la operación. Recibir acciones de un spin-off no es un ingreso gratuito: el precio de la empresa matriz se ajusta.",
    "asignación de capital": "La asignación de capital es la decisión de qué hacer con la caja que genera una empresa: reinvertir, reducir deuda, repartir dividendos, recomprar acciones o comprar otras empresas. A largo plazo es una de las decisiones que más explican la rentabilidad para el accionista. Se juzga comparando la rentabilidad de cada euro destinado con sus alternativas, no por el tamaño de las operaciones. Una adquisición cara puede destruir años de buen negocio.",
    "poder de precios": "El poder de precios es la capacidad de una empresa de aumentar sus precios sin perder suficiente demanda como para perjudicar la rentabilidad. Puede apoyarse en diferenciación, costes de cambio u otras barreras y no es ilimitado. Conviene comprobar precios, volúmenes, competencia y márgenes conjuntamente. Trasladar una subida de costes a clientes puede mostrarlo, pero una subida de precios por sí sola no lo demuestra.",
    "segundas derivadas": "Pensar en segundas derivadas (efectos de segundo orden) es preguntarse no solo qué provoca un acontecimiento, sino qué provocan esas primeras consecuencias. Una subida de tipos encarece la deuda; de segundo orden, puede reducir recompras, presionar el sector inmobiliario o cambiar el gasto público. El mercado suele descontar la primera derivada rápido; la ventaja analítica está en mapear las siguientes sin inventar certezas sobre su magnitud.",
    "interés simple": "El interés simple calcula el rendimiento solo sobre el capital inicial: interés del periodo = capital inicial por tasa. No acumula rendimientos sobre rendimientos anteriores como el interés compuesto, así que a igual tasa y plazo produce un capital final menor. Es el modelo habitual de algunos préstamos y descuentos a corto plazo; conviene comprobar la base de cálculo del periodo antes de comparar.",
    "TIR": "La TIR (tasa interna de retorno) es la tasa de descuento que iguala el valor actual de los cobros y pagos esperados de una inversión. Resumir una corriente de flujos en una sola tasa pierde información: con cambios de signo en los flujos puede haber varias TIR o ninguna, y reinvertir a la propia TIR es una hipótesis, no un hecho. Compararla exige los mismos flujos y fechas.",
    "prima de riesgo": "La prima de riesgo es el rendimiento adicional que se pide a un activo por asumir más riesgo que la alternativa considerada segura. En deuda soberana suele medirse como diferencia de rendimiento frente a un bono de referencia. No es una probabilidad medida de impago: mezcla riesgo, liquidez y condiciones del mercado, y cambia con ellas.",
    "recompra de acciones": "Una recompra de acciones (buyback) es la adquisición por la empresa de sus propias acciones, que reduce las acciones en circulación o las mantiene como autocartera. Con el mismo beneficio, menos acciones elevan el beneficio por acción, lo que no equivale a crear valor: depende del precio pagado y del uso alternativo de esa caja. Financiarla con deuda añade riesgo.",
    "coste de oportunidad": "El coste de oportunidad es el rendimiento de la mejor alternativa a la que se renuncia al elegir una opción. No aparece en la contabilidad: comparar una inversión con su coste de oportunidad exige definir esa alternativa y sus supuestos. Una rentabilidad positiva puede ser insuficiente si la alternativa comparable ofrecía más.",
    "efecto Ricardo": "El efecto Ricardo relaciona el coste relativo del trabajo y del capital con la elección entre métodos más intensivos en trabajo o en maquinaria: si el trabajo se encarece relativamente, puede convenir sustituirlo por capital, y a la inversa. La interpretación del mecanismo dentro de la teoría austríaca del ciclo es discutida. No debe confundirse con la equivalencia ricardiana sobre impuestos y deuda pública.",
    # Tanda 2026-12-10 (sonda de cobertura del glosario): mismas reglas.
    "ROA": "El ROA relaciona el beneficio con los activos totales: ROA = beneficio / activos. Mide cuánto rinde el conjunto del activo, sin distinguir cómo se financia. Compararlo exige la misma definición de beneficio (neto u operativo) y de activos (medios o al cierre). Un ROA alto no indica por sí solo poca deuda ni buena generación de caja.",
    "VAN": "El VAN (valor actual neto) descuenta los cobros y pagos esperados de una inversión a una tasa y suma el resultado. Un VAN positivo indica que, bajo esos supuestos, la inversión rinde por encima de la tasa usada. El resultado depende por completo de los flujos estimados y de la tasa; pequeños cambios en ellos pueden cambiar el signo.",
    "TAE": "La TAE (tasa anual equivalente) expresa el coste o rendimiento efectivo anual de una operación, incluyendo la capitalización de intereses y, en préstamos, ciertas comisiones. Sirve para comparar ofertas con la misma base anual. No todas las comisiones entran en su cálculo, así que conviene revisar qué incluye cada contrato.",
    "EBIT": "El EBIT es el resultado antes de intereses e impuestos; se aproxima al beneficio operativo. A diferencia del EBITDA, sí descuenta depreciaciones y amortizaciones. Las partidas clasificadas como extraordinarias o ajenas a la actividad pueden variar entre empresas, así que la comparación exige revisar la definición usada.",
    "OPEX": "El OPEX son los gastos operativos del periodo: personal, alquileres, suministros y demás costes de la actividad, sin incluir inversiones de capital (CAPEX) ni intereses e impuestos. Su clasificación exacta varía según la cuenta de resultados. Que el OPEX crezca más despacio que los ingresos mejora el margen operativo, pero no dice nada sobre la calidad de esos gastos.",
    "capital circulante": "El capital circulante (working capital) es la diferencia entre activos y pasivos de corto plazo ligados a la operación: inventario, clientes, tesorería y proveedores. Mide la holgura para financiar el día a día. Un circulante negativo no es malo en todos los negocios: algunos cobran antes de pagar. Los cambios del circulante mueven caja sin pasar por beneficio.",
    "rentabilidad por dividendo": "La rentabilidad por dividendo es el dividendo por acción dividido entre el precio de la acción. Una rentabilidad alta puede deberse a un dividendo generoso o a un precio que descuenta recortes futuros. No incluye la revalorización del precio ni mide la sostenibilidad del pago; conviene cruzarla con el payout y la generación de caja.",
    "payout": "El payout es la proporción del beneficio que una empresa reparte como dividendo: payout = dividendo total / beneficio neto. Un payout cercano o superior al 100% se financia con caja acumulada o deuda y es menos sostenible. Un payout bajo puede indicar prudencia o que la empresa prefiere reinvertir; no es una señal de calidad por sí solo.",
    "goodwill": "El goodwill (fondo de comercio) es el exceso pagado en una adquisición sobre el valor contable de los activos netos identificables comprados. Refleja intangibles no reconocidos por separado, como marca o clientela. No se amortiza, pero se somete a pruebas de deterioro; un deterioro reconoce que se pagó de más. Un goodwill grande respecto al balance señala una historia de adquisiciones caras.",
    "beta": "La beta mide cuánto se mueve históricamente el rendimiento de una acción respecto al de su mercado: beta 1 se mueve con el mercado, por encima de 1 amplifica y por debajo atenúa. Es una medida estadística del pasado, no una previsión: cambia con la ventana y la frecuencia elegidas. Una beta baja no elimina el riesgo propio de la empresa.",
    "venta en corto": "Una venta en corto es vender un activo prestado para recomprarlo después, ganando si el precio baja y perdiendo si sube. La pérdida potencial no tiene tope, porque el precio puede subir sin límite. Exige garantías y puede verse forzada a cerrar (short squeeze). No es lo contrario exacto de comprar: hay costes de préstamo y riesgo de que retiren los títulos.",
    "fondo de inversión": "Un fondo de inversión agrupa el dinero de muchos partícipes bajo una gestora que lo invierte según la política del fondo. Las participaciones se valoran por liquidación, normalmente a final del día, a diferencia de un ETF que cotiza en tiempo real. Tiene comisiones de gestión y a veces de suscripción o reembolso. La rentabilidad pasada del fondo no garantiza la futura.",
    # Tanda 2026-12-10 (segunda sonda: fondos, bonos y operativa): mismas reglas.
    "PEG": "El PEG relaciona el PER con la tasa de crecimiento esperada del beneficio: PEG = PER / crecimiento anual en porcentaje. Un PEG de 1 se lee como equilibrio entre precio y crecimiento, pero la lectura depende de la estimación de crecimiento usada, que es hipotética. No sirve con beneficios negativos ni con crecimientos muy bajos o insostenibles.",
    "valor liquidativo": "El valor liquidativo (NAV) es el valor de los activos de un fondo menos sus pasivos, dividido entre las participaciones. Se calcula normalmente a final del día y es el precio al que se suscriben o reembolsan participaciones. En un ETF, el precio de cotización puede desviarse del valor liquidativo; la diferencia depende de la liquidez y del mercado.",
    "OPV": "Una OPV (oferta pública de venta; IPO en inglés) es la salida a bolsa de una empresa: vende acciones al público y empieza a cotizar. El precio de salida lo fija la operación y no garantiza el comportamiento posterior. Las primeras jornadas suelen ser muy volátiles y la información histórica como empresa cotizada es escasa.",
    "ADR": "Un ADR (American Depositary Receipt) es un certificado que cotiza en Estados Unidos y representa acciones de una empresa extranjera depositadas en un banco. Facilita operar esas acciones en dólares y con horario americano. Su precio sigue al de la acción original con el cambio de divisa; puede haber diferencias puntuales y el ratio ADR-acción varía de un programa a otro.",
    "acción preferente": "Una acción preferente tiene prioridad sobre la ordinaria en el reparto de dividendos o en la liquidación, normalmente a cambio de derechos de voto limitados. Su dividendo suele ser fijo, pero no siempre está garantizado: conviene leer las condiciones de cada emisión. Se parece en parte a deuda, pero sigue siendo capital.",
    "plusvalía": "La plusvalía es la ganancia obtenida al vender un activo por encima de su precio de compra. No es lo mismo que la rentabilidad total: no incluye dividendos ni otros ingresos del periodo. Su tratamiento fiscal depende del país, del plazo y del tipo de activo.",
    "minusvalía": "La minusvalía es la pérdida obtenida al vender un activo por debajo de su precio de compra. En muchos regímenes fiscales puede compensar plusvalías, con reglas y plazos concretos. Una minusvalía realizada no es lo mismo que una caída latente mientras se mantiene la posición.",
    "dividendo a cuenta": "Un dividendo a cuenta es un pago parcial del dividendo previsto, repartido antes de que cierre el ejercicio o de que se apruebe el definitivo. No es un dividendo extra: el definitivo descuenta lo ya pagado. Como todo dividendo, puede modificarse si cambian los resultados o la política de la empresa.",
    "scrip dividend": "Un scrip dividend ofrece al accionista cobrar el dividendo en acciones nuevas en lugar de efectivo. No es un dividendo extra: quien elige acciones aumenta su número de títulos mientras el valor se reparte entre más acciones (dilución). Suele permitir elegir efectivo; la opción por defecto y la fiscalidad dependen de cada programa.",
    "ETF sintético": "Un ETF sintético replica un índice con derivados (swaps) en lugar de comprar los valores que lo componen. Añade riesgo de contraparte, normalmente mitigado con garantías. Frente a la réplica física puede seguir mejor índices poco líquidos, pero conviene revisar la estructura, las garantías y los costes.",
    "réplica física": "La réplica física es la forma en que un fondo o ETF sigue un índice comprando directamente sus valores, todos (réplica completa) o una muestra representativa (muestreo). El muestreo reduce costes pero puede desviar el seguimiento. Es la alternativa a la réplica sintética con derivados.",
    "tracking error": "El tracking error mide cuánto se desvía la rentabilidad de un fondo de la de su índice de referencia, normalmente como desviación típica de la diferencia. Procede de comisiones, muestreo, caja y costes de operar. Un tracking error bajo no significa buena rentabilidad: significa seguimiento fiel del índice, sea este bueno o malo.",
    "TER": "El TER (total expense ratio) es la comisión anual total de un fondo o ETF expresada como porcentaje del patrimonio: gestión, administración y otros costes recurrentes. No incluye los costes de transacción internos ni posibles comisiones de suscripción o reembolso. A igual índice, un TER menor suele traducirse en mejor rentabilidad para el partícipe.",
    "fondo indexado": "Un fondo indexado replica un índice concreto, con comisiones bajas y sin intentar elegir valores ni momento: es la forma habitual de gestión pasiva. Su rentabilidad será la del índice menos los costes, ni mejor ni peor por decisión del gestor. Seguir un índice no elimina el riesgo de lo que ese índice contiene.",
    "gestión activa": "La gestión activa intenta batir a un índice eligiendo valores y momentos, frente a la gestión pasiva que se limita a replicarlo. Tiene comisiones más altas y la mayoría de los fondos activos no bate a su índice de forma consistente a largo plazo. Que un gestor haya ganado en el pasado no demuestra que vaya a hacerlo después.",
    "punto básico": "Un punto básico es la centésima parte de un punto porcentual: 100 puntos básicos equivalen a un 1%. Se usa para tipos de interés, comisiones y diferenciales de deuda, donde los cambios suelen ser pequeños. Una subida de 25 puntos básicos es una subida de 0,25 puntos porcentuales, no del 25%.",
    "duration": "La duration de un bono mide la sensibilidad de su precio a los cambios en los tipos de interés: una duration de 5 implica que una subida de tipos de 1 punto baja el precio en torno a un 5%. Es una aproximación lineal que empeora con movimientos grandes. Cuanto mayor es la duration, mayor es el riesgo de tipo de interés.",
    "cupón": "El cupón de un bono es el interés periódico que paga el emisor, expresado como porcentaje del nominal. Puede ser fijo, variable o cero (bonos cupón cero). El cupón no es la rentabilidad de la inversión: esta depende también del precio pagado y de los pagos que finalmente se reciban.",
    "bono basura": "Un bono basura (high yield) es deuda de emisores con rating por debajo de grado de inversión: paga más rendimiento porque la probabilidad de impago es mayor. El rendimiento extra no es un regalo: compensa más impagos esperados y mayor caída en las crisis. La diversificación reduce pero no elimina ese riesgo.",
    "rating crediticio": "El rating crediticio es la opinión de una agencia (S&P, Moody's, Fitch) sobre la capacidad de un emisor para pagar su deuda, en escalas que van de AAA hacia abajo; por debajo de BBB- se considera grado especulativo. Es una opinión, no una garantía: las agencias se han equivocado de forma relevante. Los cambios de rating suelen llegar con el deterioro ya descontado en precio.",
    "default": "Un default es el incumplimiento de pago de un emisor de deuda, en intereses o en principal. No siempre equivale a quiebra: puede reestructurarse la deuda con quitas o ampliaciones de plazo. La recuperación tras un default varía mucho según la legislación, las garantías y la posición del acreedor.",
    "quiebra": "La quiebra es el proceso legal de una empresa que no puede pagar sus deudas: liquidación o reestructuración bajo supervisión judicial. Los accionistas cobran los últimos, después de todos los acreedores, y lo habitual es que pierdan toda la inversión. No toda suspensión de pagos termina en la desaparición del negocio.",
    # Tanda 2026-12-10 (tercera sonda: operativa, fondos y múltiplos): mismas reglas.
    "comisión de gestión": "La comisión de gestión es el porcentaje anual que cobra la gestora de un fondo por administrarlo, descontado del patrimonio día a día. Forma parte del TER, que añade otros costes recurrentes. Una comisión alta exige que la gestora aporte valor por encima del índice; a largo plazo, las diferencias de comisión pesan más que muchas decisiones puntuales.",
    "vencimiento": "El vencimiento de un bono es la fecha en la que el emisor debe devolver el nominal y, si aplica, el último cupón. A mayor plazo hasta el vencimiento, más expuesto está el precio a los tipos de interés. Vender antes del vencimiento se hace al precio de mercado del momento, que puede ser inferior al nominal.",
    "EV/EBITDA": "El EV/EBITDA relaciona el valor de empresa (capitalización más deuda neta) con el EBITDA. Permite comparar empresas con distinta estructura de deuda mejor que el PER. Sus trampas: el EBITDA no es caja, los ajustes varían entre empresas y el múltiplo no dice nada sobre las inversiones que el negocio necesita.",
    "P/FCF": "El P/FCF relaciona el precio (o la capitalización) con el flujo de caja libre. Acerca la valoración a la caja generada mejor que los múltiplos sobre beneficio contable, pero el FCF es volátil de un año a otro y depende del ciclo de inversiones. Con FCF negativo o muy puntual pierde utilidad.",
    "rentabilidad total": "La rentabilidad total de una inversión suma la variación del precio y las distribuciones recibidas (dividendos, cupones) en el periodo. Dos acciones con la misma subida de precio no rinden igual si una reparte dividendo. Comparar rentabilidades exige el mismo periodo, la misma moneda y el mismo tratamiento de los dividendos.",
    "coste medio": "El coste medio de una posición es el precio medio pagado por cada título, ponderando cada compra por su importe. Es la referencia para saber si la posición está en ganancia o en pérdida, pero no debe decidir por sí solo si mantener o vender: el mercado no conoce tu precio de compra.",
    "orden limitada": "Una orden limitada compra o vende solo al precio límite indicado o mejor. Controla el precio, pero no garantiza la ejecución: si el mercado no toca el límite, la orden queda sin ejecutar. Es la alternativa a la orden de mercado, que sí ejecuta pero al precio disponible.",
    "orden de mercado": "Una orden de mercado compra o vende inmediatamente al mejor precio disponible. Garantiza la ejecución, no el precio: en valores poco líquidos o con horquillas anchas el precio real puede alejarse del último visto. Conviene mirar la horquilla y el volumen antes de lanzarla.",
    "dividendo extraordinario": "Un dividendo extraordinario es un reparto puntual fuera del dividendo ordinario, normalmente tras una venta de activos o un excedente de caja. No implica que vaya a repetirse: extrapolarlo infla la rentabilidad por dividendo esperada. El precio de la acción descuenta el importe en la fecha ex-dividendo igual que con el ordinario.",
    "ampliación de capital": "Una ampliación de capital es la emisión de acciones nuevas para captar dinero. Los accionistas actuales suelen tener derecho de suscripción preferente para no diluirse; si no acuden, su porcentaje baja. No es mala por sí misma: depende del precio de emisión y de lo que la empresa haga con los fondos.",
    "split": "Un split (desdoblaje) divide cada acción en varias, multiplicando el número de títulos y dividiendo el precio en la misma proporción. El valor de la empresa y la participación de cada accionista no cambian: es un cambio de denominación, no de valor. Puede mejorar la accesibilidad del precio por acción o la liquidez aparente.",
    "OPA": "Una OPA (oferta pública de adquisición) es una oferta a los accionistas de una empresa para comprarles sus acciones a un precio anunciado, normalmente buscando el control. Puede ser amistosa u hostil y, en muchos mercados, es obligatoria al superar ciertos umbrales de participación. Que la oferta parezca generosa no obliga a aceptarla.",
    "PER adelantado": "El PER adelantado (forward PER) usa el beneficio por acción esperado para el próximo ejercicio en lugar del ya obtenido. Refleja expectativas, no hechos: si las estimaciones se revisan a la baja, el múltiplo encarece solo. Conviene compararlo con el PER histórico y revisar quién hace la estimación.",
    "blue chip": "Una blue chip es una empresa grande, consolidada y con historial de beneficios estables, normalmente líder de su sector. El término no tiene una definición oficial ni garantiza nada: también las blue chips caen y pueden deteriorarse. Se asocia a menor volatilidad relativa, no a ausencia de riesgo.",
    "small cap": "Una small cap es una empresa de capitalización bursátil pequeña; el umbral exacto varía con el mercado y el índice. Suelen ofrecer más potencial de crecimiento y más riesgo: menor liquidez, mayor volatilidad y menos cobertura informativa. El tamaño es una clasificación, no una valoración de calidad.",
    "large cap": "Una large cap es una empresa de capitalización bursátil grande; el umbral depende del mercado y del índice. Suelen ser más líquidas, más cubiertas por analistas y algo menos volátiles que las pequeñas. El tamaño no protege de caídas ni implica que la empresa sea buena inversión a cualquier precio.",
    "ex-dividendo": "La fecha ex-dividendo es el día a partir del cual quien compra la acción ya no recibe el dividendo anunciado. Ese día el precio suele abrir descontando aproximadamente el importe del dividendo: no es una caída real de valor. Para cobrarlo hay que ser accionista antes de esa fecha.",
    "índice de referencia": "Un índice de referencia (benchmark) es el índice contra el que se mide la rentabilidad de una cartera o un fondo. Solo es útil si comparte la exposición de lo medido: comparar una cartera de acciones europeas con el S&P 500 distorsiona la lectura. Batir al índice una vez no demuestra habilidad persistente.",
    "gestora": "La gestora de un fondo es la sociedad que decide en qué se invierte el patrimonio del fondo, siguiendo su folleto y la regulación. Cobra la comisión de gestión. Es distinta del depositario, que custodia los activos y la vigila. El historial y los costes de la gestora importan más que su marca.",
    "depositario": "El depositario de un fondo es la entidad que custodia sus activos y vigila que la gestora cumpla la normativa y el folleto. Separa la propiedad de los activos de la empresa que los gestiona: si la gestora quiebra, el patrimonio del fondo no es suyo. Esta separación es la protección básica del partícipe.",
    "traspaso de fondos": "Un traspaso de fondos es mover el dinero de un fondo a otro sin reembolsar a la cuenta corriente. En España, entre fondos registrados, no tributa en el momento del traspaso: la fiscalidad se difiere a la venta final. No todos los productos encajan en esta vía y los plazos de aplicación varían entre comercializadoras.",
    "ISIN": "El ISIN es el código internacional de doce caracteres que identifica de forma única un valor: acción, bono, fondo o ETF. A diferencia del ticker, que depende del mercado, el ISIN es el mismo en todo el mundo. Es el identificador fiable para no confundir dos valores con nombres parecidos.",
    "ticker": "Un ticker es el código corto con el que cotiza un valor en un mercado concreto, como AAPL para Apple en el Nasdaq. El mismo valor puede tener tickers distintos en mercados distintos, y los tickers se reutilizan con el tiempo. Para identificar un valor sin ambigüedad se usa el ISIN.",
    "spread": "El spread u horquilla es la diferencia entre el mejor precio de compra y el mejor de venta de un activo en un momento. Es un coste implícito de operar: compras al precio vendedor y vendes al comprador. En valores poco líquidos la horquilla puede pesar más que las comisiones explícitas.",
    "volumen de negociación": "El volumen de negociación es el número de títulos (o el importe) intercambiado en un periodo. Un volumen alto facilita entrar y salir sin mover el precio; uno bajo implica horquillas anchas e impacto en el precio. El volumen de un día aislado no describe la liquidez normal de un valor.",
    "opción call": "Una opción call da a su comprador el derecho, no la obligación, de comprar un activo a un precio fijado (strike) antes de una fecha. La prima pagada es la pérdida máxima del comprador; el vendedor asume la obligación. Son instrumentos con apalancamiento: no conviene operarlas sin entender su valor temporal y su vencimiento.",
    "opción put": "Una opción put da a su comprador el derecho, no la obligación, de vender un activo a un precio fijado (strike) antes de una fecha. Se usa para proteger carteras o para posicionarse a la baja. La prima pagada es la pérdida máxima del comprador; el vendedor asume la obligación de comprar.",
    "futuro financiero": "Un futuro es un contrato que obliga a comprar o vender un activo a un precio pactado en una fecha futura. A diferencia de la opción, no es un derecho sino una obligación para ambas partes, con garantías diarias. Su apalancamiento hace que las pérdidas puedan superar lo depositado.",
    "stop loss": "Un stop loss es una orden que vende automáticamente si el precio cae hasta el nivel fijado, limitando la pérdida. En huecos de mercado el precio de ejecución puede ser peor que el nivel: el stop no garantiza el precio, solo dispara la orden. Colocarlo demasiado cerca expulsa posiciones por ruido normal.",
    "take profit": "Un take profit es una orden que vende automáticamente cuando el precio llega al objetivo fijado, asegurando la ganancia. Como toda orden automática, ejecuta sin reevaluar el contexto: puede sacarte de una tendencia que sigue. Es una herramienta de disciplina, no una maximización del resultado.",
    "llamada de margen": "Una llamada de margen (margin call) es el requerimiento del bróker de depositar más garantías cuando las pérdidas de una posición apalancada reducen el margen disponible. Si no se aporta, el bróker puede cerrar la posición en el peor momento. Es la consecuencia práctica de operar con apalancamiento: las pérdidas pueden superar lo previsto.",
}


def _normalize(text: str) -> str:
    value = "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", value).strip()


_ALIASES = {_normalize(k): k for k in DEFINITIONS}
_ALIASES.update({
    "dca": "DCA", "dca de gerarai": "DCA", "dollar cost averaging": "DCA", "dollar-cost averaging": "DCA",
    "dividendos": "dividendo", "revenue": "ingresos", "beneficios": "beneficio",
    "margenes": "margen", "eps": "BPA", "beneficio por accion": "BPA",
    "fcf": "flujo de caja libre", "cash flow": "flujo de caja", "cash flow libre": "flujo de caja libre",
    "enterprise value": "valor de empresa", "equity": "patrimonio neto", "acciones": "acción",
    "bonos": "bono", "etfs": "ETF", "depreciacion": "amortización",
    # Tanda 2026-10-20
    "moat": "foso competitivo", "moats": "foso competitivo", "fosos": "foso competitivo",
    "owner earnings": "beneficio del propietario",
    "capex": "capex de mantenimiento y de crecimiento",
    "capex de mantenimiento": "capex de mantenimiento y de crecimiento",
    "capex de crecimiento": "capex de mantenimiento y de crecimiento",
    "value trap": "trampa de valor", "trampas de valor": "trampa de valor",
    "ciclos economicos": "ciclo económico",
    "curva de rendimientos": "curva de tipos", "yield curve": "curva de tipos",
    "curva invertida": "curva de tipos",
    "bancos centrales": "banco central", "componedor": "compounder",
    "spin off": "spin-off", "spin offs": "spin-off", "spinoffs": "spin-off",
    "capital allocation": "asignación de capital", "pricing power": "poder de precios",
    "efectos de segundo orden": "segundas derivadas",
    "second order thinking": "segundas derivadas",
    "interes compuesto vs simple": "interés simple",
    "tasa interna de retorno": "TIR", "tasa interna de rentabilidad": "TIR", "irr": "TIR",
    "risk premium": "prima de riesgo", "prima de riesgo pais": "prima de riesgo",
    "buyback": "recompra de acciones", "buybacks": "recompra de acciones",
    "recompras de acciones": "recompra de acciones", "autocartera": "recompra de acciones",
    "opportunity cost": "coste de oportunidad",
    # Tanda 2026-12-10 (sonda de cobertura del glosario)
    "free cash flow": "flujo de caja libre", "working capital": "capital circulante",
    "dividend yield": "rentabilidad por dividendo", "rentabilidad del dividendo": "rentabilidad por dividendo",
    "fondo de comercio": "goodwill", "beta de una accion": "beta",
    "short": "venta en corto", "shortear": "venta en corto", "venta corta": "venta en corto",
    "corto": "venta en corto", "cortos": "venta en corto",
    "fondo": "fondo de inversión", "fondos": "fondo de inversión",
    "margen neto": "margen", "margen bruto": "margen", "margen operativo": "margen",
    "market cap": "capitalización bursátil", "capitalizacion": "capitalización bursátil",
    "cotizacion": "precio de mercado", "precio de cotizacion": "precio de mercado",
    "deuda bruta": "deuda", "apalancamiento financiero": "apalancamiento",
    # Tanda 2026-12-10 (segunda sonda)
    "nav": "valor liquidativo", "ipo": "OPV", "acciones preferentes": "acción preferente",
    "plusvalias": "plusvalía", "minusvalias": "minusvalía",
    "replica completa": "réplica física", "etf sinteticos": "ETF sintético",
    "total expense ratio": "TER", "comision total": "TER", "ter de un fondo": "TER",
    "gestion pasiva": "fondo indexado", "indexado": "fondo indexado",
    "indexados": "fondo indexado", "fondos indexados": "fondo indexado",
    "puntos basicos": "punto básico", "pb": "punto básico",
    "duration de un bono": "duration", "cupon de un bono": "cupón",
    "cupones": "cupón", "tir de un bono": "TIR",
    "high yield": "bono basura", "bonos basura": "bono basura",
    "rating": "rating crediticio", "rating de credito": "rating crediticio",
    "impago": "default", "suspension de pagos": "quiebra", "bancarrota": "quiebra",
    "interes nominal": "tipo de interés", "tipo real": "tipo de interés",
    "tipo de interes real": "tipo de interés",
    # Tanda 2026-12-10 (tercera sonda)
    "forward per": "PER adelantado", "per forward": "PER adelantado",
    "valor en libros": "valor contable", "horquilla": "spread", "horquillas": "spread",
    "margin call": "llamada de margen", "fecha ex-dividendo": "ex-dividendo",
    "exdividendo": "ex-dividendo", "benchmark": "índice de referencia",
    "indice benchmark": "índice de referencia", "gestora de fondos": "gestora",
    "depositario de fondos": "depositario", "traspaso": "traspaso de fondos",
    "traspasos": "traspaso de fondos", "traspasar un fondo": "traspaso de fondos",
    "vencimiento de un bono": "vencimiento", "vencimientos": "vencimiento",
    "orden limite": "orden limitada", "orden a mercado": "orden de mercado",
    "call": "opción call", "calls": "opción call", "put": "opción put",
    "puts": "opción put", "opcion": "opción call", "futuro": "futuro financiero",
    "futuros": "futuro financiero", "desdoblaje": "split",
    "desdoblaje de acciones": "split", "dividendo especial": "dividendo extraordinario",
    "ampliacion": "ampliación de capital", "blue chips": "blue chip",
    "small caps": "small cap", "large caps": "large cap",
})
_PREFIX = r"(?:que es|que son|que significa|como funciona|como se calcula|explicame que es|explicame que son|explica|explicame|define|what is|how does) "


def canonical_concept(question: str) -> str | None:
    # Only exact public-concept questions. Extra text stays on the original route.
    value = re.sub(r"^[¿¡\s]+|[?!.\s]+$", "", _normalize(question))
    match = re.fullmatch(_PREFIX + r"(?:(?:el|la|los|las|un|una|the|an|a) )?(.+?)(?: work)?", value)
    return _ALIASES.get(match.group(1)) if match else None


def local_definition(question: str) -> str | None:
    concept = canonical_concept(question)
    return DEFINITIONS.get(concept) if concept else None


# «diferencia entre acción y bono»: dos definiciones revisadas, sin LLM y sin
# comparación inventada — el texto se limita a las entradas del glosario.
_DIFFERENCE_RE = re.compile(
    r"(?:diferencia|diferencias|comparaci[oó]n) entre (?:el |la |los |las |un |una )?(.+?) (?:e|y) (?:el |la |los |las |un |una )?(.+?)"
)


def compound_definition(question: str) -> str | None:
    """Pregunta compuesta «diferencia entre X e Y»: ambas entradas del glosario.

    Solo si las DOS partes son conceptos revisados; si una falta, la pregunta
    sigue su ruta original (modelo general), que puede explicar la relación.
    """
    value = re.sub(r"^[¿¡\s]+|[?!.\s]+$", "", _normalize(question))
    match = re.fullmatch(_DIFFERENCE_RE, value)
    if not match:
        return None
    first = DEFINITIONS.get(_ALIASES.get(match.group(1)) or "")
    second = DEFINITIONS.get(_ALIASES.get(match.group(2)) or "")
    if first is None or second is None:
        return None
    return f"{first}\n\n{second}"


_FOLLOWUP_RE = re.compile(r"(?:y|entonces) (?:(?:el|la|los|las|un|una|the) )?(.+?)")


def followup_definition(question: str, last_user_question: str | None) -> str | None:
    """«¿qué es el PER?» → «¿y el FCF?»: la forma abreviada solo vale si el
    turno anterior del usuario ya era una pregunta de concepto. Sin ese ancla,
    «¿y el efectivo?» en otro contexto no es una consulta de glosario.
    """
    if canonical_concept(last_user_question or "") is None:
        return None
    value = re.sub(r"^[¿¡\s]+|[?!.\s]+$", "", _normalize(question))
    match = re.fullmatch(_FOLLOWUP_RE, value)
    if not match:
        return None
    return DEFINITIONS.get(_ALIASES.get(match.group(1)) or "")
