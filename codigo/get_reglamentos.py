# ==========================================================
# CMF scraper — RIV por administradora (robusto y documentado)
#
# Descarga PDFs de "Reglamento Interno Vigente" desde la tabla
# pública de CMF, agrupando por Administradora:
#
#   ./rfm_pdfs/<ADMIN_NORMALIZADA>/<RUN>_<NombreFondo>.pdf
#
# Además, genera:
#   - administradoras_unicas.txt  (set ordenado de administradoras detectadas)
#
# Diseño:
#  - Resiliencia de red: Session + Retry (HTTPAdapter) con backoff exponencial.
#  - Validación de contenido: Content-Type y firma %PDF- al inicio del stream.
#  - Nombres de archivo/dir sanitizados (compatibles multiplataforma).
#  - Logging con niveles (INFO/WARN/ERROR) y mensajes claros.
#  - Parámetros en constantes y detección automática de OUT_ROOT (local/Colab).
#  - Código autoexplicativo con docstrings y comentarios en cada etapa.
#
# Requisitos:
#   pip install requests beautifulsoup4 lxml
#
# ==========================================================

from __future__ import annotations

import os
import re
import time
import unicodedata
import string
import logging
from typing import Iterable, List, Optional, Tuple, Dict
from urllib.parse import urljoin, urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from bs4 import BeautifulSoup


# ----------------------- Configuración General -----------------------

# URL de la página que contiene la tabla con la columna "Reglamento Interno Vigente"
URL = "https://www.cmfchile.cl/institucional/inc/deposito_fondos_mutuos.php"

# Encabezados esperados en la tabla (se buscan de forma flexible, no estricta).
TARGET_HEADER = "Reglamento Interno Vigente"   # Columna que contiene el PDF
RUN_HEADER    = "RUN del Fondo"                # RUN asociado al fondo
ADMIN_HEADER  = "Nombre Administradora"        # Administradora
FONDO_HEADER  = "Nombre del Fondo"             # Para nombre de archivo

# Identificador del contenedor de tabla en el HTML (fallback: buscará por <table>).
TABLE_CONTAINER_ID = "tabla_resultado"

# User-Agent respetuoso para evitar bloqueos por anti-bots básicos
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; CMF-RIV-Scraper/1.0; +https://github.com/sebabecerra)",
    "Referer": URL,
}

# Control de rate-limit prudente para no sobrecargar el sitio
REQUEST_PAUSE_S = 0.35  # segundos entre descargas de PDFs


def _detect_out_root() -> str:
    """
    Determina de forma segura la carpeta de salida:
    1) Si existe un DRIVE de Colab, úsalo (caso notebooks Google Colab).
    2) Si no, usa una carpeta local ./rfm_pdfs junto al script.
    3) Permite override con variable de entorno OUT_ROOT si se define.

    Esto evita rutas de solo lectura (p.ej., /content en local).
    """
    # Opción 0: variable de entorno (permite parametrizar desde CI/CLI)
    out_env = os.getenv("OUT_ROOT")
    if out_env:
        return os.path.abspath(out_env)

    # Opción 1: entorno Colab con Drive montado
    colab_drive = "/content/drive/MyDrive/Reglamentos_CMF/rfm_pdfs"
    if os.path.isdir("/content") and os.path.isdir("/content/drive"):
        # Si existe Colab + Drive, guardamos ahí.
        return os.path.abspath(colab_drive)

    # Opción 2: local, junto al script (por defecto)
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "rfm_pdfs"))


# Carpeta de salida final (auto-detectada, pero overridable por OUT_ROOT)
OUT_ROOT = _detect_out_root()


# ----------------------- Logging -----------------------

def _setup_logging() -> None:
    """
    Configura logging consistente y legible:
    - Nivel INFO por defecto (muestra progreso sin ruido excesivo).
    - Formato con hora, nivel y mensaje.
    """
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
        datefmt="%H:%M:%S",
    )

_setup_logging()
logger = logging.getLogger(__name__)


# ----------------------- Sesión HTTP con Reintentos -----------------------

def _build_session() -> requests.Session:
    """
    Construye una sesión de requests con:
      - Pooling de conexiones.
      - Reintentos con backoff para errores transitorios (5xx, 429, timeouts).
    """
    session = requests.Session()
    retry = Retry(
        total=5,                # máx. 5 reintentos
        backoff_factor=0.8,     # backoff exponencial (0.8, 1.6, 3.2, …)
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET", "HEAD"),
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry, pool_connections=10, pool_maxsize=10)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    session.headers.update(HEADERS)
    return session


SESSION = _build_session()


# ----------------------- Utilidades de Texto / Paths -----------------------

def normalize_label(s: Optional[str]) -> str:
    """
    Normaliza etiquetas de encabezados para comparaciones robustas:
    - Quita non-breaking spaces / espacios raros.
    - Normaliza tildes (NFKD) y elimina marcas diacríticas.
    - Minúsculas, sólo [a-z0-9 ] y colapsa espacios.
    """
    if s is None:
        return ""
    s = str(s).replace("\u00A0", " ").replace("\u2007", " ").replace("\u202F", " ")
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = s.lower()
    keep = string.ascii_lowercase + string.digits + " "
    s = "".join(ch if ch in keep else " " for ch in s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def sanitize_for_filename(s: str, maxlen: int = 120) -> str:
    """
    Sanitiza nombres de archivo:
    - Quita caracteres inválidos en Windows/*nix.
    - Limita longitud (p. ej., para evitar límites en algunos FS).
    - Mantiene espacios simples.
    """
    s = unicodedata.normalize("NFKD", str(s))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", s)
    s = re.sub(r"\s+", " ", s).strip()
    return (s or "archivo")[:maxlen]


def sanitize_dirname(s: str, maxlen: int = 120) -> str:
    """
    Sanitiza nombres de carpetas (más restrictivo que archivo):
    - Permite letras/números/espacio.
    - Pasa a MAYÚSCULAS para uniformidad (útil para deduplicación).
    """
    s = unicodedata.normalize("NFKD", str(s))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    keep = string.ascii_letters + string.digits + " "
    s = "".join(ch if ch in keep else " " for ch in s)
    s = re.sub(r"\s+", " ", s).strip()
    s = s.upper()
    return (s or "_SIN_ADMIN")[:maxlen]


def _abs_url(u: str) -> str:
    """
    Convierte URLs relativas u 'protocol-relative' a absolutas respecto de URL.
    """
    if not u:
        return u
    if u.startswith("//"):
        return "https:" + u
    if u.startswith("/"):
        return urljoin(URL, u)
    return u


def _unique_path(path: str) -> str:
    """
    Evita colisiones de nombre: si 'foo.pdf' existe, guarda 'foo_1.pdf', 'foo_2.pdf', ...
    """
    base, ext = os.path.splitext(path)
    i, out = 1, path
    while os.path.exists(out):
        out = f"{base}_{i}{ext}"
        i += 1
    return out


# ----------------------- Descarga / HTML -----------------------

def fetch_html() -> str:
    """
    Descarga el HTML de la página objetivo con reintentos.
    Lanza HTTPError si respuesta no es 2xx.
    """
    r = SESSION.get(URL, timeout=60)
    r.raise_for_status()
    return r.text


def load_container_html(html: Optional[str] = None) -> Tuple[BeautifulSoup, BeautifulSoup, str]:
    """
    Obtiene el BeautifulSoup del documento completo y del contenedor de tabla.
    Permite 'inyectar' un HTML alternativo (p.ej., fixture local) para debug.
    Además, si existe un archivo 'tabla.html' local, lo prioriza para desarrollo
    (útil cuando el sitio cambia temporalmente o para test offline).
    """
    if html is None:
        html = fetch_html()

    soup = BeautifulSoup(html, "lxml")
    cont = soup.find(id=TABLE_CONTAINER_ID) or soup

    # Modo desarrollo: si hay un 'tabla.html' local, úsalo como override.
    if os.path.exists("tabla.html"):
        with open("tabla.html", "r", encoding="utf-8") as f:
            local = f.read()
        frag = BeautifulSoup(local, "lxml")
        cont_from_file = frag.find(id=TABLE_CONTAINER_ID)
        cont = cont_from_file or frag

    # Volcado de depuración para inspección manual si algo falla
    with open("cont_dump.html", "w", encoding="utf-8") as f:
        f.write(str(cont))

    return soup, cont, html


# ----------------------- Ubicar Tabla / Columnas -----------------------

def find_table_with_header(root: BeautifulSoup, header_contains: str) -> Tuple[Optional[BeautifulSoup], List[str]]:
    """
    Busca la <table> que contenga un <th> cuyo texto normalizado incluya
    'header_contains'. Devuelve la tabla y la lista de encabezados normalizados.
    """
    goal = normalize_label(header_contains)
    candidates = root.find_all("table")
    if root.name == "table":
        candidates = [root] + candidates

    for tbl in candidates:
        # Tomar encabezados desde <thead><th> o, fallback, desde la primera fila <tr><th>
        ths = []
        thead = tbl.find("thead")
        if thead and thead.find_all("th"):
            ths = thead.find_all("th")
        else:
            first_tr = tbl.find("tr")
            if first_tr:
                ths = first_tr.find_all("th")
        if not ths:
            continue

        labels_norm = [normalize_label(th.get_text(separator=" ", strip=True)) for th in ths]
        # Match flexible: exacto o "contiene"
        if any(goal in h or h == goal for h in labels_norm):
            return tbl, labels_norm

    return None, []


def get_col_index(labels_norm: List[str], target_text: str) -> Optional[int]:
    """
    Resuelve el índice de columna por:
      1) Igualdad exacta del label normalizado.
      2) Inclusión de tokens (subset).
      3) 'target' como substring.
    Si no encuentra, retorna None.
    """
    tgt = normalize_label(target_text)

    # 1) Igualdad exacta
    for i, h in enumerate(labels_norm):
        if h == tgt:
            return i

    # 2) Subconjunto de tokens (más robusto a variaciones menores)
    tset = set(tgt.split())
    best_i, best_score = None, 0.0
    for i, h in enumerate(labels_norm):
        hset = set(h.split())
        if tset.issubset(hset):
            sc = len(tset) / max(1, len(hset))
            if sc > best_score:
                best_i, best_score = i, sc
    if best_i is not None:
        return best_i

    # 3) Substring directo
    for i, h in enumerate(labels_norm):
        if tgt in h:
            return i

    return None


def iter_body_rows(table: BeautifulSoup) -> Iterable[BeautifulSoup]:
    """
    Itera las filas "de datos" de la tabla:
      - Prefiere <tbody>.
      - Si no hay <tbody>, salta la primera fila (encabezados).
    """
    tbody = table.find("tbody")
    if tbody:
        for tr in tbody.find_all("tr"):
            yield tr
    else:
        trs = table.find_all("tr")
        for tr in trs[1:]:
            yield tr


# ----------------------- Extracción de Ítems RIV -----------------------

def extract_riv_items(
    table: BeautifulSoup,
    col_riv_idx: int,
    col_run_idx: Optional[int],
    col_admin_idx: Optional[int],
    col_fondo_idx: Optional[int],
) -> List[Dict[str, str]]:
    """
    Extrae una lista de dicts con:
      {"url": "...pdf", "run": "<RUN>", "admin": "<Admin>", "fondo": "<Nombre Fondo>"}

    Estrategia:
      - Busca enlaces a PDF tanto en atributos 'onclick' (verArchivo('...pdf')) como en 'href'.
      - Captura valores en las otras columnas (RUN, ADMIN, FONDO) si existen.

    Defensivo:
      - Si faltan columnas, usa "".
      - Evita duplicados por URL (set 'seen').
    """
    items, seen = [], set()

    for tr in iter_body_rows(table):
        cells = tr.find_all(["td", "th"])
        if col_riv_idx is None or col_riv_idx >= len(cells):
            continue

        td_riv = cells[col_riv_idx]
        run_val   = cells[col_run_idx].get_text(separator=" ", strip=True)   if (col_run_idx   is not None and col_run_idx   < len(cells)) else ""
        admin_val = cells[col_admin_idx].get_text(separator=" ", strip=True) if (col_admin_idx is not None and col_admin_idx < len(cells)) else ""
        fondo_val = cells[col_fondo_idx].get_text(separator=" ", strip=True) if (col_fondo_idx is not None and col_fondo_idx < len(cells)) else ""

        # 1) PDFs embebidos en 'onclick' (p.ej., verArchivo('...pdf'))
        for el in td_riv.select("[onclick]"):
            oc = el.get("onclick", "")

            # Caso verArchivo('...pdf')
            for m in re.finditer(r"verArchivo\(\s*['\"]([^'\"]+?\.pdf)['\"]\s*\)", oc, re.I):
                u = _abs_url(m.group(1))
                if u not in seen:
                    items.append({"url": u, "run": run_val, "admin": admin_val, "fondo": fondo_val})
                    seen.add(u)

            # Cualquier '...pdf' entre comillas en el onclick
            for m in re.finditer(r"""['"]([^'"]+?\.pdf)['"]""", oc, re.I):
                u = _abs_url(m.group(1))
                if u not in seen:
                    items.append({"url": u, "run": run_val, "admin": admin_val, "fondo": fondo_val})
                    seen.add(u)

        # 2) Enlaces directos <a href="...pdf">
        for a in td_riv.select("a[href]"):
            href = a.get("href", "")
            if ".pdf" in href.lower():
                u = _abs_url(href)
                if u not in seen:
                    items.append({"url": u, "run": run_val, "admin": admin_val, "fondo": fondo_val})
                    seen.add(u)

    return items


# ----------------------- Descarga por Administradora -----------------------

def download_items_by_admin(items: List[Dict[str, str]], max_files: Optional[int] = None, pause_s: float = REQUEST_PAUSE_S) -> None:
    """
    Descarga cada PDF agrupando por carpeta de Administradora:
      ./rfm_pdfs/<ADMIN_NORMALIZADA>/<RUN>_<NombreFondo>.pdf

    Reglas de nombrado:
      - Si hay RUN y FONDO: "<RUN>_<FONDO>.pdf"
      - Si solo RUN:         "<RUN>.pdf"
      - Si solo FONDO:       "<FONDO>.pdf"
      - Si nada:             usa el nombre del path original, sanitizado
      - Evita colisiones agregando sufijos _1, _2... si el archivo ya existe.

    Validación:
      - Exige HTTP 200.
      - Verifica Content-Type o firma "%PDF-" en los primeros bytes del stream.

    Robustez:
      - Baja con stream y chunking (memoria controlada).
      - Control de ritmo (pause_s).
      - Genera administradoras_unicas.txt al finalizar (set ordenado).
    """
    os.makedirs(OUT_ROOT, exist_ok=True)

    admins_set = set()
    count = 0

    for it in items:
        u         = it.get("url", "")
        run_raw   = (it.get("run", "") or "").strip()
        admin_raw = (it.get("admin", "") or "").strip()
        fondo_raw = (it.get("fondo", "") or "").strip()

        # Normaliza el nombre de la carpeta de administradora
        admin_dir_name = sanitize_dirname(admin_raw) if admin_raw else "_SIN_ADMIN"
        admins_set.add(admin_dir_name)
        admin_dir = os.path.join(OUT_ROOT, admin_dir_name)
        os.makedirs(admin_dir, exist_ok=True)

        # Regla de nombre del archivo
        run_part   = sanitize_for_filename(run_raw)   if run_raw   else ""
        fondo_part = sanitize_for_filename(fondo_raw) if fondo_raw else ""
        if run_part and fondo_part:
            fname = f"{run_part}_{fondo_part}.pdf"
        elif run_part:
            fname = f"{run_part}.pdf"
        elif fondo_part:
            fname = f"{fondo_part}.pdf"
        else:
            # Si no hay metadatos, usa el basename de la URL (sanitizado)
            base = os.path.basename(urlparse(u).path) or "archivo.pdf"
            if not base.lower().endswith(".pdf"):
                base += ".pdf"
            fname = sanitize_for_filename(base)

        path = _unique_path(os.path.join(admin_dir, fname))

        logger.info("Descargando: %s/%s", admin_dir_name, fname)

        try:
            r = SESSION.get(u, stream=True, timeout=60, allow_redirects=True)
        except Exception as e:
            logger.error("Conexión fallida (%s): %s", type(e).__name__, e)
            time.sleep(pause_s)
            count += 1
            if max_files and count >= max_files:
                break
            continue

        logger.info("HTTP %s", r.status_code)
        if r.status_code != 200:
            r.close()
            time.sleep(pause_s)
            count += 1
            if max_files and count >= max_files:
                break
            continue

        # Leemos el primer chunk para validar "PDF"
        it_stream = r.iter_content(chunk_size=8192)
        first = next(it_stream, b"")
        ctype = (r.headers.get("Content-Type") or "").lower()

        if not first or (("pdf" not in ctype) and (not first.startswith(b"%PDF-"))):
            logger.warning("No parece PDF (Content-Type=%s / firma inválida). Saltando.", ctype or "N/A")
            r.close()
            time.sleep(pause_s)
            count += 1
            if max_files and count >= max_files:
                break
            continue

        try:
            with open(path, "wb") as f:
                f.write(first)
                for chunk in it_stream:
                    if chunk:
                        f.write(chunk)
            logger.info("✓ Guardado: %s", path)
        except OSError as e:
            # Errores típicos: permisos, ruta inválida, FS sólo lectura
            logger.error("No se pudo escribir %s (%s): %s", path, type(e).__name__, e)
        finally:
            r.close()

        time.sleep(pause_s)
        count += 1
        if max_files and count >= max_files:
            break

    # Generar listado de administradoras detectadas (útil para posteriores filtros)
    admins_list = sorted(admins_set)
    try:
        with open(os.path.join(OUT_ROOT, "administradoras_unicas.txt"), "w", encoding="utf-8") as f:
            for a in admins_list:
                f.write(a + "\n")
        logger.info("administradoras_unicas.txt generado (%d administradoras).", len(admins_list))
    except OSError as e:
        logger.error("No se pudo escribir administradoras_unicas.txt (%s): %s", type(e).__name__, e)


# ----------------------- Main -----------------------

def main(max_files: Optional[int] = None) -> None:
    """
    Workflow completo:
      1) Carga HTML (con fallback a 'tabla.html' si existe).
      2) Ubica tabla que contiene 'Reglamento Interno Vigente'.
      3) Resuelve índices de columnas: RIV, RUN, ADMIN, FONDO.
      4) Extrae ítems (URL PDF + metadatos).
      5) Descarga PDFs en estructura de carpetas por Administradora.

    Args:
      max_files: si se define (int), limita el número de descargas (útil para pruebas).
    """
    logger.info("OUT_ROOT: %s", OUT_ROOT)
    os.makedirs(OUT_ROOT, exist_ok=True)

    soup, cont, _ = load_container_html()
    if cont is None:
        raise RuntimeError(f"No se encontró contenedor #{TABLE_CONTAINER_ID}")

    table, labels_norm = find_table_with_header(cont, TARGET_HEADER)
    if table is None:
        logger.error("No se encontró una <table> con el encabezado '%s'.", TARGET_HEADER)
        raise SystemExit(1)

    col_riv   = get_col_index(labels_norm, TARGET_HEADER)
    col_run   = get_col_index(labels_norm, RUN_HEADER)
    col_admin = get_col_index(labels_norm, ADMIN_HEADER)
    col_fondo = get_col_index(labels_norm, FONDO_HEADER)

    logger.info("Índices columnas -> RIV: %s | RUN: %s | ADMIN: %s | FONDO: %s",
                col_riv, col_run, col_admin, col_fondo)

    if col_riv is None:
        logger.error("No se pudo resolver la columna de '%s'.", TARGET_HEADER)
        raise SystemExit(1)

    items = extract_riv_items(table, col_riv, col_run, col_admin, col_fondo)
    logger.info("PDFs detectados en '%s': %d", TARGET_HEADER, len(items))

    # Muestra de 10 para inspección / logging (evita saturar la terminal)
    for it in items[:10]:
        logger.info(" • %s  (RUN=%s, ADMIN=%s, FONDO=%s)",
                    it["url"],
                    it.get("run", ""),
                    sanitize_dirname(it.get("admin", "")),
                    it.get("fondo", ""))

    if items:
        download_items_by_admin(items, max_files=max_files, pause_s=REQUEST_PAUSE_S)
    else:
        logger.warning("No se detectaron PDFs en la columna objetivo.")


if __name__ == "__main__":
    # Puedes limitar descargas para pruebas rápidas con:
    #   main(max_files=20)
    # En producción, sin límite:
    main(max_files=None)