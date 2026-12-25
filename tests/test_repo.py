"""Lo que nunca debe terminar en el repositorio."""

import re
from pathlib import Path

RAIZ = Path(__file__).parent.parent
IGNORAR = {".git", ".venv", "venv", "__pycache__", ".pytest_cache"}
ARCHIVOS = [
    p for p in RAIZ.rglob("*")
    if p.suffix in {".py", ".json", ".md", ".html", ".txt", ".yml", ".example"}
    and not IGNORAR & set(p.relative_to(RAIZ).parts)
]


def test_ninguna_clave_escrita():
    clave = re.compile(r"sk-[A-Za-z0-9_-]{16,}|gsk_\w{16,}|AIza[\w-]{20,}|AQ\.[\w-]{20,}|EAA[A-Za-z0-9]{20,}|BEGIN (RSA )?PRIVATE KEY")
    # Este archivo contiene los patrones mismos.
    assert [p.name for p in ARCHIVOS if p != Path(__file__) and clave.search(p.read_text(encoding="utf-8"))] == []


def test_el_env_de_ejemplo_no_trae_valores():
    for linea in (RAIZ / ".env.example").read_text(encoding="utf-8").splitlines():
        nombre, _, valor = linea.partition("=")
        if re.search(r"(KEY|TOKEN|SECRET|PHONE_NUMBER_ID|ACCOUNT_JSON)$", nombre):
            assert valor == "", nombre


def test_solo_telefonos_inventados():
    """En todo el proyecto los celulares son 51 900 000 xxx."""
    for p in ARCHIVOS:
        for tel in re.findall(r"(?<!\d)519\d{8}(?!\d)", p.read_text(encoding="utf-8")):
            assert tel.startswith("51900000"), f"{p.name}: {tel}"


def test_solo_api_oficial_de_whatsapp():
    codigo = " ".join(p.read_text(encoding="utf-8").lower() for p in (RAIZ / "agente").rglob("*.py"))
    assert "graph.facebook.com" in codigo
    assert not [x for x in ("baileys", "evolution api", "whatsapp-web.js", "waha") if x in codigo]
