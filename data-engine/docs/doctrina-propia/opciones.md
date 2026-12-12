# Opciones: qué son y cómo se pierde dinero con ellas

Doctrina propia de GerarAI, redactada en el repo el 2026-12-12. Material
educativo general: no es asesoramiento ni recomendación de ninguna
operación concreta. Sin cotizaciones: los ejemplos son aritmética, no datos
de mercado.

## El contrato

Una opción es un contrato que da a su comprador el derecho, no la
obligación, de comprar (call) o vender (put) un activo a un precio pactado
(strike) hasta una fecha (vencimiento). El vendedor cobra una prima y asume
la obligación si el comprador ejerce. En acciones, un contrato suele
representar 100 títulos, así que una prima de 2 € por título son 200 € por
contrato: olvidar el multiplicador es el primer error de tamaño.

## Qué mueve la prima

- **Precio del subyacente frente al strike**: una call muy por encima del
  strike tiene valor intrínseco; lejos, todo su precio es esperanza.
- **Tiempo**: el valor temporal se evapora al acercarse el vencimiento, y
  cada vez más rápido (theta). Comprar opciones es pagar alquiler por día.
- **Volatilidad implícita**: si el mercado espera grandes movimientos, la
  prima sube. Comprar justo antes de resultados suele pagar la volatilidad
  más cara del año; tras el anuncio, la prima puede caer aunque el precio
  se mueva a tu favor (volatility crush).
- **Tipos y dividendos**: efectos menores en plazos cortos, reales en
  plazos largos.

Las griegas resumen esas sensibilidades: delta (precio), theta (tiempo),
vega (volatilidad) y gamma (cuánto cambia delta). No predicen nada: miden
la exposición que ya tienes.

## Formas típicas de perder

1. **Dirección correcta, plazo incorrecto**: la tesis acierta un mes
   después del vencimiento. La opción vale cero aunque tuvieras razón.
2. **Pagar demasiada volatilidad**: el movimiento llega pero es menor que
   el que la prima ya descontaba.
3. **Tamaño**: la pérdida máxima del comprador es la prima, pero si la
   prima es el 20 % de la cartera, «pérdida limitada» no consuela.
4. **Vender sin cobertura**: vender calls sin tener las acciones o puts sin
   efectivo para comprar convierte una prima pequeña en una pérdida
   potencialmente mucho mayor. La asignación (que te ejerzan) no es un
   fallo del sistema: es el contrato funcionando.
5. **Liquidez**: horquillas anchas y strikes sin volumen hacen que entrar
   sea fácil y salir caro. El precio de pantalla no siempre es ejecutable.

## Preguntas antes de cualquier operación

- ¿Cuál es mi pérdida máxima en euros, con multiplicador incluido?
- ¿Qué movimiento necesita el subyacente, y antes de qué fecha, solo para
  empatar (strike ± prima)?
- ¿Qué pasa si no ocurre nada? (Normalmente: pierdes la prima entera.)
- ¿Estoy pagando volatilidad de evento sin darme cuenta?
- Si me asignan, ¿quiero de verdad esas acciones a ese precio?

Si alguna respuesta es «no lo sé», la operación no está entendida todavía.
Eso no es un juicio moral: es aritmética pendiente.
