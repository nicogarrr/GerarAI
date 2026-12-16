# Finanzas personales en local

El panel muestra ingresos, gastos y aportaciones en euros, con totales, barras por mes y una tabla. Es independiente de **Cartera** y **Plan**: no importa operaciones ni cambia aportaciones de inversión. No usa cuenta, base de datos, proveedor de IA ni conexión a Internet.

1. Crea una carpeta privada **fuera del repositorio**, por ejemplo `finanzas-gerarai` en tu carpeta personal. No la subas a Git ni la uses desde un ordenador compartido: el panel no tiene login.
2. Guarda en ella `ingresos.csv`, `gastos.csv` y `aportaciones.csv`. En cada fichero, usa UTF-8 y las columnas `fecha` e `importe` (las demás se ignoran). Este es un ejemplo ficticio de `gastos.csv`:

   ```csv
   fecha;importe
   2026-09-04;56,70
   2026-10-02;71,30
   ```

   Usa fechas `AAAA-MM-DD` e importes en euros sin signo, separador de miles ni símbolo de moneda. Se acepta `;` o `,` como separador de columnas, y `,` o `.` para los céntimos. Si usas `,` para las dos cosas, pon el importe entre comillas (`2026-09-04,"56,70"`). Si un fichero todavía no tiene movimientos, déjalo solo con el encabezado. Si falta un fichero o hay una fila incorrecta, el panel avisa y no muestra totales parciales. Límite: 2 MB por CSV.
3. Abre una terminal en la raíz del repositorio y ejecuta, con Python 3.10 o posterior:

   ```bash
   python3 scripts/finanzas_local.py --datos "$HOME/finanzas-gerarai"
   ```

   En Windows PowerShell: `py -3 scripts/finanzas_local.py --datos "$HOME\finanzas-gerarai"`.
4. Abre <http://127.0.0.1:8765>. Las barras muestran hasta los últimos 12 meses con registros; la tabla y los totales incluyen todos los CSV. Una aportación se muestra por separado: si es dinero que has movido a tu cartera, no la incluyas también en gastos. El panel suma las filas tal cual, sin detectar duplicados ni convertir monedas.

Recarga después de actualizar los CSV. Pulsa `Ctrl+C` en la terminal para apagar el panel. Si el puerto está ocupado, añade `--puerto 8766` y abre el enlace que imprime el comando. Está diseñado para el mismo ordenador, no para publicar, exponer con un túnel ni compartir en red.
