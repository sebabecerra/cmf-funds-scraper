"""
CMF Scraper — Descarga de Reglamentos Internos Vigentes (RIV) agrupados por Administradora (AGF)
===============================================================================================

🧩 Propósito:
Descargar automáticamente los archivos PDF de “Reglamento Interno Vigente” (RIV) desde la CMF,
clasificándolos en carpetas por Administradora General de Fondos (AGF).

🎯 Objetivos:
- Mostrar una sola barra de progreso viva (no múltiples líneas)
- Imprimir solo un mensaje ✅ por cada AGF completada
- Mantener un rendimiento alto y código totalmente comentado

📦 Dependencias:
    pip install requests beautifulsoup4 lxml tqdm
"""

# ==========================================================
# 📚 IMPORTS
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
from tqdm import tqdm

# ==========================================================
# ⚙️ CONFIGURACIÓN GLOBAL
# ==========================================================

URL = "https://www.cmfchile.cl/institucional/inc/deposito_fondos_mutuos.php"
HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": URL}
OUT_ROOT = os.path.abspath("./rfm_pdfs")

TARGET_HEADER = "Reglamento Interno Vigente"
RUN_HEADER, ADMIN_HEADER, FONDO_HEADER = "RUN del Fondo", "Nombre Administradora", "Nombre del Fondo"

MAX_WORKERS = 10        # Hilos paralelos
REQUEST_PAUSE_S = 0.1   # Pausa entre descargas

# ==========================================================
# 🌐 SESIÓN HTTP PERSISTENTE
# ==========================================================

def build_session() -> requests.Session:
    """
    Crea una sesión HTTP compartida con:
    - Reintentos automáticos ante errores temporales
    - Reutilización de conexiones (Keep-Alive)
    - Pool de conexiones concurrentes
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

# ==========================================================
# 🧹 FUNCIONES AUXILIARES DE TEXTO
# ==========================================================

def normalize(s: str) -> str:
    """Convierte texto a MAYÚSCULAS, elimina tildes y símbolos (para nombres de carpetas)."""
    if not s:
        return "_SIN_NOMBRE"
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"[^A-Za-z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip().upper()

def sanitize_filename(s: str) -> str:
    """Elimina caracteres ilegales en nombres de archivo y acorta longitud."""
    s = unicodedata.normalize("NFKD", str(s))
    s = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", s)
    s = re.sub(r"\s+", " ", s).strip()
    return (s or "archivo")[:100]

def abs_url(u: str) -> str:
    """Convierte URL relativa o parcial en absoluta."""
    if u.startswith("//"): return "https:" + u
    if u.startswith("/"):  return urljoin(URL, u)
    return u

# ==========================================================
# 🔍 SCRAPER HTML
# ==========================================================

def fetch_html() -> BeautifulSoup:
    """Descarga y parsea el HTML principal desde la CMF."""
    r = SESSION.get(URL, timeout=60)
    r.raise_for_status()
    return BeautifulSoup(r.text, "lxml")

def find_table(soup: BeautifulSoup):
    """Busca la tabla que contiene el encabezado de 'Reglamento Interno Vigente'."""
    for tbl in soup.find_all("table"):
        ths = [th.get_text(strip=True).lower() for th in tbl.find_all("th")]
        if any(TARGET_HEADER.lower() in h for h in ths):
            return tbl, ths
    return None, []

def get_col_idx(labels, text):
    """Devuelve el índice de una columna según su encabezado."""
    for i, h in enumerate(labels):
        if text.lower() in h:
            return i
    return None

# ==========================================================
# 📋 EXTRACCIÓN DE ÍTEMS (URLs, RUN, ADMIN, FONDO)
# ==========================================================

def extract_items(tbl, cols):
    """Extrae de la tabla todas las URLs a PDF junto con metadatos asociados."""
    items, seen = [], set()
    for tr in tbl.find_all("tr")[1:]:
        tds = tr.find_all("td")
        if len(tds) < 3:
            continue
        riv = tds[cols["riv"]]
        run = tds[cols["run"]].get_text(strip=True) if cols["run"] else ""
        admin = tds[cols["admin"]].get_text(strip=True) if cols["admin"] else ""
        fondo = tds[cols["fondo"]].get_text(strip=True) if cols["fondo"] else ""

        # Encuentra todos los enlaces .pdf dentro del HTML
        hrefs = re.findall(r"['\"]([^'\"]+\.pdf)['\"]", riv.decode_contents())
        for h in hrefs:
            u = abs_url(h)
            if u not in seen:
                items.append({"url": u, "run": run, "admin": admin, "fondo": fondo})
                seen.add(u)
    return items

# ==========================================================
# 💾 DESCARGA DE PDFs (EN PARALELO)
# ==========================================================

def download_pdf(item):
    """
    Descarga un PDF individual.
    Retorna (nombre_admin, True/False) según éxito.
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

# ==========================================================
# 🧠 FUNCIÓN PRINCIPAL
# ==========================================================

def main():
    """Orquesta el scraping, parsing y descarga concurrente con barra única."""
    print("🔍 Cargando tabla CMF...")
    soup = fetch_html()

    # Localiza la tabla principal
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

    # ----------------------------------------------------------
    # ✅ Barra única controlada manualmente (sin líneas repetidas)
    # ----------------------------------------------------------
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        futures = [ex.submit(download_pdf, it) for it in items]

        # Creamos la barra de progreso vacía
        with tqdm(total=len(futures), ncols=90,
                  bar_format="⏳ Descargando PDFs: {percentage:3.0f}%|{bar}| {n_fmt}/{total_fmt}") as pbar:
            for f in as_completed(futures):
                admin, ok = f.result()
                # Actualiza la barra sin crear líneas nuevas
                pbar.update(1)
                # Imprime abajo solo cuando se termina una AGF completa
                if ok and admin not in finished_admins:
                    tqdm.write(f"✅ {normalize(admin)} completado")
                    finished_admins.add(admin)

    print("\n🎯 Descarga completada con éxito.")

# ==========================================================
# ▶️ EJECUCIÓN
# ==========================================================
if __name__ == "__main__":
    main()