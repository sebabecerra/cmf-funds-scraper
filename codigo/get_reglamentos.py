# ==========================================================
# CMF scraper — RIV por Administradora (versión rápida y silenciosa)
# ==========================================================
# - Descarga concurrente (ThreadPoolExecutor)
# - Conexiones persistentes (requests.Session)
# - Reintentos automáticos
# - Solo imprime cuando una AGF completa sus descargas
# - No muestra barra ni contador de tqdm
# ==========================================================

import os
import re
import time
import unicodedata
from urllib.parse import urljoin
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from bs4 import BeautifulSoup

# ----------------------- CONFIGURACIÓN GLOBAL -----------------------

URL = "https://www.cmfchile.cl/institucional/inc/deposito_fondos_mutuos.php"
HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": URL}
OUT_ROOT = os.path.abspath("./rfm_pdfs")

TARGET_HEADER = "Reglamento Interno Vigente"
RUN_HEADER, ADMIN_HEADER, FONDO_HEADER = "RUN del Fondo", "Nombre Administradora", "Nombre del Fondo"

MAX_WORKERS = 10        # Número de hilos paralelos
REQUEST_PAUSE_S = 0.15  # Pausa mínima entre descargas (para no saturar servidor)

# ----------------------- SESIÓN HTTP OPTIMIZADA -----------------------

def build_session() -> requests.Session:
    """
    Crea una sesión HTTP persistente con:
    - Pool de conexiones (mantiene hasta MAX_WORKERS activas)
    - Reintentos automáticos ante errores comunes (429, 5xx)
    - Reutilización de TCP (reduce tiempos de handshake)
    """
    session = requests.Session()
    retry = Retry(
        total=3, backoff_factor=0.5,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"]
    )
    adapter = HTTPAdapter(max_retries=retry, pool_connections=MAX_WORKERS, pool_maxsize=MAX_WORKERS)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update(HEADERS)
    return session

SESSION = build_session()

# ----------------------- FUNCIONES AUXILIARES -----------------------

def normalize(s: str) -> str:
    """Convierte texto a MAYÚSCULAS sin tildes ni símbolos (para carpetas)."""
    if not s:
        return "_SIN_NOMBRE"
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"[^A-Za-z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip().upper()

def sanitize_filename(s: str) -> str:
    """Limpia caracteres ilegales en nombres de archivo."""
    s = unicodedata.normalize("NFKD", str(s))
    s = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", s)
    s = re.sub(r"\s+", " ", s).strip()
    return (s or "archivo")[:100]

def abs_url(u: str) -> str:
    """Convierte URLs relativas o con esquema faltante en absolutas."""
    if u.startswith("//"): return "https:" + u
    if u.startswith("/"):  return urljoin(URL, u)
    return u

# ----------------------- SCRAPER HTML -----------------------

def fetch_html() -> BeautifulSoup:
    """Descarga y parsea el HTML de la CMF."""
    r = SESSION.get(URL, timeout=60)
    r.raise_for_status()
    return BeautifulSoup(r.text, "lxml")

def find_table(soup: BeautifulSoup):
    """Ubica la tabla que contiene la columna 'Reglamento Interno Vigente'."""
    for tbl in soup.find_all("table"):
        ths = [th.get_text(strip=True).lower() for th in tbl.find_all("th")]
        if any(TARGET_HEADER.lower() in h for h in ths):
            return tbl, ths
    return None, []

def get_col_idx(labels, text):
    """Devuelve el índice de columna que contiene cierto texto."""
    for i, h in enumerate(labels):
        if text.lower() in h:
            return i
    return None

# ----------------------- EXTRACCIÓN DE ÍTEMS -----------------------

def extract_items(tbl, cols):
    """
    Extrae todos los enlaces PDF junto con RUN, ADMIN y FONDO.
    Devuelve una lista de diccionarios con esta información.
    """
    items, seen = [], set()
    for tr in tbl.find_all("tr")[1:]:
        tds = tr.find_all("td")
        if len(tds) < 3:
            continue

        riv = tds[cols["riv"]]
        run = tds[cols["run"]].get_text(strip=True) if cols["run"] else ""
        admin = tds[cols["admin"]].get_text(strip=True) if cols["admin"] else ""
        fondo = tds[cols["fondo"]].get_text(strip=True) if cols["fondo"] else ""

        # Buscar cualquier enlace .pdf
        hrefs = re.findall(r"['\"]([^'\"]+\.pdf)['\"]", riv.decode_contents())
        for h in hrefs:
            u = abs_url(h)
            if u not in seen:
                items.append({"url": u, "run": run, "admin": admin, "fondo": fondo})
                seen.add(u)
    return items

# ----------------------- DESCARGA DE PDFs -----------------------

def download_pdf(item):
    """
    Descarga un PDF individual.
    Se ejecuta en paralelo desde un ThreadPoolExecutor.
    """
    u = item["url"]
    run, admin, fondo = item["run"], item["admin"], item["fondo"]

    admin_dir = os.path.join(OUT_ROOT, normalize(admin))
    os.makedirs(admin_dir, exist_ok=True)

    run_part = sanitize_filename(run)
    fondo_part = sanitize_filename(fondo)
    name = f"{run_part}_{fondo_part}.pdf" if run_part and fondo_part else f"{fondo_part or run_part}.pdf"
    path = os.path.join(admin_dir, name)

    try:
        r = SESSION.get(u, stream=True, timeout=40)
        if r.status_code != 200:
            return admin, False
        with open(path, "wb") as f:
            for chunk in r.iter_content(8192):
                if chunk:
                    f.write(chunk)
        r.close()
        time.sleep(REQUEST_PAUSE_S)
        return admin, True
    except Exception:
        return admin, False

# ----------------------- FUNCIÓN PRINCIPAL -----------------------

def main():
    print("🔍 Cargando tabla CMF...")
    soup = fetch_html()

    tbl, headers = find_table(soup)
    if tbl is None:
        print("❌ No se encontró la tabla de reglamentos.")
        return

    cols = {
        "riv": get_col_idx(headers, TARGET_HEADER),
        "run": get_col_idx(headers, RUN_HEADER),
        "admin": get_col_idx(headers, ADMIN_HEADER),
        "fondo": get_col_idx(headers, FONDO_HEADER),
    }

    items = extract_items(tbl, cols)
    print(f"📄 PDFs detectados: {len(items)}")

    if not items:
        return

    os.makedirs(OUT_ROOT, exist_ok=True)
    finished_admins = set()

    # Descarga concurrente sin barra tqdm visible
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        futures = [ex.submit(download_pdf, it) for it in items]
        for f in as_completed(futures):
            admin, ok = f.result()
            if ok and admin not in finished_admins:
                print(f"✅ {normalize(admin)} completado")
                finished_admins.add(admin)

    print("🎯 Descarga completada.")

# ----------------------- EJECUCIÓN -----------------------

if __name__ == "__main__":
    main()