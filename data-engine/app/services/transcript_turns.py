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
"Thanks" (de "Thanks, John" o de "Thanks, Chairman"), "Q3 Results" (de
"Q3 Results - Revenue grew") o "Net Income" (de "Net Income - GAAP", aunque
la linea se repita: la repeticion sola NO basta, el nombre tambien tiene que
tener forma de persona).
"""

import re
from collections import Counter

# "Operator" / "Moderator" a secas (con dos puntos opcionales).
_OPERATOR = re.compile(r"^(operator|moderator|coordinator)\s*:?$", re.IGNORECASE)

# "Name Surname, Role" / "Name Surname - Role" / "Name Surname -- Role".
_NAME = r"[A-ZÁÉÍÓÚÑÜ][\wÁÉÍÓÚÜÑáéíóúüñ.'’()-]*"
_PARTICLE_RE = r"(?:de|del|la|las|los|van|von|der|den|di|da|dos|das|do|du|y|e|ten|ter|zu)"
_HEADER = re.compile(
    rf"^(?P<speaker>{_NAME}(?:\s+(?:{_NAME}|{_PARTICLE_RE}\b)){{0,6}})"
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
    r"analista|presidente|presidenta|gerente|fundador|fundadora|consejero|"
    r"consejera|directivo|directiva|portavoz|tesorero|tesorera)\b",
    re.IGNORECASE,
)

# El nombre de una persona nunca lleva digitos: "Q3 Results" no es un hablante.
_DIGIT = re.compile(r"\d")

# Vocabulario de finanzas/conversacion que puede encajar en la forma
# "Nombre, Rol" o "Nombre - Rol" sin ser una persona ("Net Income - GAAP",
# "Thanks, Chairman", "Revenue, which..."). En el NOMBRE es descarte directo.
_STOPWORDS = re.compile(
    r"\b(thanks|thank|revenue|income|sales|earnings|results|profit|loss|"
    r"cash|margin|gaap|ebitda|guidance|question|answer|total|gross|net|"
    r"operating|adjusted|diluted|segment|quarter|fiscal|growth|"
    r"good|morning|afternoon|evening|hello|hi|hey|everyone|everybody|"
    r"ladies|gentlemen|welcome|greetings|bonjour|buenos|buenas|hola)\b",
    re.IGNORECASE,
)

# Particulas nobiliarias/conectores admitidas en minuscula dentro del nombre:
# "Carlos de la Cruz", "Ludwig van Beethoven", "Wernher von Braun".
_PARTICLES = frozenset(
    {"de", "del", "la", "las", "los", "van", "von", "der", "den", "di",
     "da", "dos", "das", "do", "du", "y", "e", "ten", "ter", "zu"}
)


def _person_shaped(name: str) -> bool:
    """Nombre con forma de persona: 2+ palabras, inicial mayuscula en cada
    palabra significativa (admite apostrofos: "O'Brien" y particulas en
    minuscula como "de", "van" o "von" entre ellas: "Carlos de la Cruz"),
    sin digitos ni vocabulario de finanzas, conversacion o saludos ("Good
    Afternoon"). Sin esta forma no hay hablante aunque el rol nombre un
    cargo o la linea se repita en el documento."""
    words = name.split()
    if len(words) < 2 or _DIGIT.search(name) or _STOPWORDS.search(name):
        return False
    capitals = 0
    for word in words:
        if word[0].isupper():
            capitals += 1
        elif word.lower() not in _PARTICLES:
            return False
    return capitals >= 2 and words[0][0].isupper()


def _header_candidate(line: str, counts: Counter) -> dict | None:
    """Cabecera "Nombre, Rol" solo con evidencia de que marca un hablante real.

    Puertas (todas obligatorias salvo la ultima, que admite dos vias):

    - el nombre tiene forma de persona (_person_shaped): 2+ palabras con
      inicial mayuscula, sin digitos ni stopwords ("Q3 Results", "Net
      Income" y "Thanks" quedan fuera, tambien si la linea se repite);
    - el rol empieza en mayuscula (un cargo es un nombre propio de puesto;
      "which grew..." es prosa);
    - y ademas el rol nombra un cargo conocido (_CARGO) o la misma linea se
      repite en el documento: una cabecera de hablante vuelve en cada turno,
      un titulo de seccion aparece una sola vez.
    """
    match = _HEADER.match(line)
    if not match:
        return None
    speaker = match.group("speaker")
    role = match.group("role").rstrip(":").strip()
    if not role or not _person_shaped(speaker):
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
