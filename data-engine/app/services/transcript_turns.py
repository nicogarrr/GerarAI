"""Turnos de hablante de una transcripcion oficial de earnings.

Las transcripciones oficiales (web IR de la compania, exhibits de la SEC)
marcan cada turno con una cabecera corta: "Operator", "Name Surname, Title"
o "Name Surname - Title". El parser es conservador: una linea solo es
cabecera si encaja en esos patrones Y supera las puertas de evidencia de
abajo; el resto se pliega al turno en curso para no soltar nunca prosa. Si
no hay cabeceras reconocibles, devuelve un unico turno sin hablante y el
render cae a texto corrido.

Regla de oro (auditoria 4-dic-2026): ante la duda, prosa. Nunca un hablante
inventado como "Revenue" (de "Revenue, which grew 12% year over year"),
"Thanks" (de "Thanks, John"), "Q3 Results" (de "Q3 Results - Revenue grew")
o "Net Income" (de "Net Income - GAAP").
"""

import re
from collections import Counter

# "Operator" / "Moderator" a secas (con dos puntos opcionales).
_OPERATOR = re.compile(r"^(operator|moderator|coordinator)\s*:?$", re.IGNORECASE)

# "Name Surname, Role" / "Name Surname - Role" / "Name Surname -- Role".
_NAME = r"[A-ZÁÉÍÓÚÑÜ][\wÁÉÍÓÚÜÑáéíóúüñ.'()-]*"
_HEADER = re.compile(
    rf"^(?P<speaker>{_NAME}(?:\s+{_NAME}){{0,4}})"
    rf"\s*(?:,|--|[-–—])\s*(?P<role>[^:]{{2,120}}?)\s*:?$"
)

# Una cabecera nunca es un parrafo largo; por encima de esto se trata como texto.
_MAX_HEADER_CHARS = 140

# Vocabulario de cargo: un rol real nombra un puesto. Sin una de estas
# palabras, "Net Income - GAAP" o "Thanks, John" colarian como "Nombre, Rol"
# y la transcripcion mostraria hablantes inventados.
_CARGO = re.compile(
    r"\b(ceo|cfo|coo|cto|cio|cmo|chief|president|vice\s+president|vp|svp|evp|"
    r"officer|director|managing\s+director|analyst|investor\s+relations|"
    r"treasurer|controller|founder|co-founder|chairman|chairwoman|chair|"
    r"executive|head|manager|partner|secretary|general\s+counsel|"
    r"consejero|directiva?|portavoz)\b",
    re.IGNORECASE,
)

# El nombre de una persona nunca lleva digitos: "Q3 Results" no es un hablante.
_DIGIT = re.compile(r"\d")


def _header_candidate(line: str, counts: Counter) -> dict | None:
    """Cabecera "Nombre, Rol" solo con evidencia de que marca un hablante real.

    Puertas (todas obligatorias salvo la ultima, que admite dos vias):

    - el nombre no lleva digitos (una persona no se llama "Q3 Results");
    - el rol empieza en mayuscula (un cargo es un nombre propio de puesto;
      "which grew..." es prosa);
    - y ademas el rol nombra un cargo conocido (_CARGO) o la misma linea se
      repite en el documento: una cabecera de hablante vuelve en cada turno,
      un titulo de seccion ("Net Income - GAAP") aparece una sola vez.
    """
    match = _HEADER.match(line)
    if not match:
        return None
    speaker = match.group("speaker")
    role = match.group("role").rstrip(":").strip()
    if not role or _DIGIT.search(speaker):
        return None
    if not role[0].isupper():
        return None
    if not _CARGO.search(role) and counts[line] < 2:
        return None
    return {"speaker": speaker, "role": role}


def parse_speaker_turns(text: str) -> list[dict]:
    """Divide la transcripcion en turnos {speaker, role, text}.

    `speaker` y `role` van limpios; `text` conserva los parrafos del turno.
    La prosa previa a la primera cabecera (portada, avisos) queda como un
    turno sin hablante al principio.
    """
    counts = Counter(line.strip() for line in text.splitlines())
    turns: list[dict] = []
    current: dict | None = None
    body: list[str] = []

    def flush() -> None:
        nonlocal current, body
        if current is None:
            return
        turns.append({**current, "text": "\n".join(body).strip()})
        current = None
        body = []

    for raw_line in text.splitlines():
        line = raw_line.strip()
        header = None
        if line and len(line) <= _MAX_HEADER_CHARS:
            if _OPERATOR.match(line):
                header = {"speaker": "Operator", "role": "Operator"}
            elif not line.endswith("."):
                # Una cabecera nunca termina en punto: "Thanks, operator."
                # o "Revenue grew 12%, driven by..." son prosa, no turno.
                header = _header_candidate(line, counts)
        if header is not None:
            flush()
            current = header
            body = []
        else:
            if current is None:
                current = {"speaker": None, "role": None}
            body.append(raw_line.rstrip())
    flush()
    if not turns:
        return [{"speaker": None, "role": None, "text": text.strip()}]
    return turns
