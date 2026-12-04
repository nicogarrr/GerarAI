"""Turnos de hablante de una transcripcion oficial de earnings.

Las transcripciones oficiales (web IR de la compania, exhibits de la SEC)
marcan cada turno con una cabecera corta: "Operator", "Name Surname, Title"
o "Name Surname - Title". El parser es conservador: una linea solo es
cabecera si encaja en esos patrones; el resto se pliega al turno en curso
para no soltar nunca prosa. Si no hay cabeceras reconocibles, devuelve un
unico turno sin hablante y el render cae a texto corrido.
"""

import re

# "Operator" / "Moderator" a secas (con dos puntos opcionales).
_OPERATOR = re.compile(r"^(operator|moderator|coordinator)\s*:?$", re.IGNORECASE)

# "Name Surname, Role" / "Name Surname - Role" / "Name Surname -- Role".
# El nombre son 1-5 palabras con mayuscula inicial; el rol va tras un
# separador explicito. Sin separador no hay cabecera: una frase normal
# ("Revenue grew 12%, driven by...") nunca se confunde con un turno.
_NAME = r"[A-ZÁÉÍÓÚÑÜ][\wÁÉÍÓÚÜÑáéíóúüñ.'’()-]*"
_HEADER = re.compile(
    rf"^(?P<speaker>{_NAME}(?:\s+{_NAME}){{0,4}})"
    rf"\s*(?:,|--|[-–—])\s*(?P<role>[^:]{{2,120}}?)\s*:?$"
)

# Una cabecera nunca es un parrafo largo; por encima de esto se trata como texto.
_MAX_HEADER_CHARS = 140


def parse_speaker_turns(text: str) -> list[dict]:
    """Divide la transcripcion en turnos {speaker, role, text}.

    `speaker` y `role` van limpios; `text` conserva los parrafos del turno.
    La prosa previa a la primera cabecera (portada, avisos) queda como un
    turno sin hablante al principio.
    """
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
                match = _HEADER.match(line)
                if match:
                    header = {
                        "speaker": match.group("speaker"),
                        "role": match.group("role").rstrip(":"),
                    }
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
