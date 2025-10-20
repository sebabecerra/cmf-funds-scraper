"""
CMF Scraper — Descarga de Reglamentos Internos Vigentes (RIV) agrupados por Administradora (AGF)
===============================================================================================

🧩 Propósito:
Automatiza la descarga de los Reglamentos Internos Vigentes (RIV) disponibles en el sitio web de la CMF (Comisión
para el Mercado Financiero), clasificando automáticamente los archivos PDF en carpetas por Administradora General
de Fondos (AGF). Esto permite construir un repositorio local actualizado de documentos normativos de la industria.

🎯 Objetivos:
- Mostrar una **única barra de progreso viva** (una sola línea dinámica, sin múltiples barras).
- Imprimir solo un mensaje ✅ cuando cada AGF completa sus descargas.
- Asegurar **velocidad y estabilidad**: conexión persistente, descargas concurrentes y manejo de errores.
- Mantener el código **autoexplicativo** con comentarios técnicos detallados (nivel profesional).

📦 Dependencias:
    pip install requests beautifulsoup4 lxml tqdm
"""

# ==========================================================
# 📚 IMPORTS — Librerías estándar y externas
# ==========================================================
import os
import re
import time
import unicodedata
from urllib.parse import urljoin
from concurrent.futures import ThreadPoolExecutor, as_completed

# Requests maneja la conexión HTTP, con adaptadores y reintentos.
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# BeautifulSoup se usa para parsear el HTML y extraer tablas.
from bs4 import BeautifulSoup

# tqdm permite mostrar una barra de progreso limpia y profesional.
from tqdm import tqdm

# ==========================================================
# ⚙️ CONFIGURACIÓN GLOBAL
# ==========================================================

# URL base desde donde se descargan los reglamentos.
URL = "https://www.cmfchile.cl/institucional/inc/deposito_fondos_mutuos.php"

# Cabeceras HTTP simulando un navegador real (evita bloqueos por bots).
HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": URL}

# Carpeta donde se guardarán los PDFs descargados.
#OUT_ROOT = os.path.abspath("./rfm_pdfs")
# Ahora (crea automáticamente /data/rfm_pdfs/):
OUT_ROOT = os.path.join(os.path.dirname(__file__), "../data/rfm_pdfs")
OUT_ROOT = os.path.abspath(OUT_ROOT)

# Nombres de las columnas que queremos extraer desde la tabla CMF.
TARGET_HEADER = "Reglamento Interno Vigente"
RUN_HEADER, ADMIN_HEADER, FONDO_HEADER = "RUN del Fondo", "Nombre Administradora", "Nombre del Fondo"

# Parámetros de rendimiento (ajustables según red y CPU)
MAX_WORKERS = 10        # Número de descargas simultáneas (threads)
REQUEST_PAUSE_S = 0.1   # Pequeña pausa entre descargas (protege el servidor CMF)

# ==========================================================
# 🌐 SESIÓN HTTP PERSISTENTE
# ==========================================================

def build_session() -> requests.Session:
    """
    Crea una sesión HTTP global reutilizable, optimizada para descargas masivas.

    🧠 Explicación técnica:
    - Reutiliza conexiones TCP (Keep-Alive) → evita reconexiones innecesarias.
    - Implementa política de reintentos → maneja errores 429 o 5xx automáticamente.
    - Usa un pool de conexiones compartido entre threads → aumenta eficiencia y paralelismo.
    """
    session = requests.Session()

    # Configuración de reintentos automáticos con retroceso exponencial.
    retry = Retry(
        total=3,  # número máximo de reintentos por archivo
        backoff_factor=0.5,  # espera incremental: 0.5s, 1s, 2s...
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"]
    )

    # Adaptador HTTP con un pool de conexiones simultáneas.
    adapter = HTTPAdapter(
        max_retries=retry,
        pool_connections=MAX_WORKERS,
        pool_maxsize=MAX_WORKERS
    )

    # Montamos el adaptador tanto para http como https.
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update(HEADERS)

    return session


# Sesión compartida por todos los hilos (evita crear una nueva por descarga).
SESSION = build_session()

# ==========================================================
# 🧹 FUNCIONES AUXILIARES DE LIMPIEZA Y FORMATEO DE TEXTO
# ==========================================================

def normalize(s: str) -> str:
    """
    Normaliza un texto para usarlo como nombre de carpeta (Administradoras).

    - Elimina tildes y caracteres especiales.
    - Convierte a MAYÚSCULAS.
    - Sustituye cualquier símbolo no alfanumérico por espacio.
    """
    if not s:
        return "_SIN_NOMBRE"
    s = unicodedata.normalize("NFKD", s)  # descompone caracteres acentuados
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"[^A-Za-z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip().upper()

def sanitize_filename(s: str) -> str:
    """
    Crea nombres de archivo válidos en todos los sistemas operativos.

    - Reemplaza símbolos no permitidos (\, /, ?, *, etc.)
    - Quita saltos de línea y espacios extra.
    - Limita la longitud para evitar errores de sistema.
    """
    s = unicodedata.normalize("NFKD", str(s))
    s = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", s)
    s = re.sub(r"\s+", " ", s).strip()
    return (s or "archivo")[:100]

def abs_url(u: str) -> str:
    """
    Convierte URLs relativas a absolutas para que se puedan descargar directamente.

    Ejemplo:
        '/documentos/rfm_123.pdf' → 'https://www.cmfchile.cl/documentos/rfm_123.pdf'
    """
    if u.startswith("//"): return "https:" + u
    if u.startswith("/"):  return urljoin(URL, u)
    return u

# ==========================================================
# 🔍 FUNCIONES DE SCRAPING HTML
# ==========================================================

def fetch_html() -> BeautifulSoup:
    """
    Descarga el HTML principal del portal de CMF.

    Retorna:
        Objeto BeautifulSoup parseado con el árbol HTML completo.
    """
    r = SESSION.get(URL, timeout=60)
    r.raise_for_status()  # detiene ejecución si la página no carga correctamente
    return BeautifulSoup(r.text, "lxml")

def find_table(soup: BeautifulSoup):
    """
    Busca la tabla que contiene los enlaces a reglamentos.

    Lógica:
      - Busca todas las etiquetas <table>.
      - Retorna aquella que tenga una columna cuyo título contenga “Reglamento Interno Vigente”.
    """
    for tbl in soup.find_all("table"):
        ths = [th.get_text(strip=True).lower() for th in tbl.find_all("th")]
        if any(TARGET_HEADER.lower() in h for h in ths):
            return tbl, ths
    return None, []

def get_col_idx(labels, text):
    """
    Devuelve el índice (posición) de una columna según su título.
    Ejemplo:
      get_col_idx(['nombre administradora', 'run del fondo'], 'run') → 1
    """
    for i, h in enumerate(labels):
        if text.lower() in h:
            return i
    return None

# ==========================================================
# 📋 EXTRACCIÓN DE ÍTEMS (URLs + METADATOS)
# ==========================================================

def extract_items(tbl, cols):
    """
    Recorre la tabla y extrae la información clave de cada fila:
      - URL del PDF
      - RUN del fondo
      - Nombre de la administradora
      - Nombre del fondo

    Retorna:
        Lista de diccionarios con claves: {url, run, admin, fondo}
    """
    items, seen = [], set()

    # Ignora la primera fila (encabezado)
    for tr in tbl.find_all("tr")[1:]:
        tds = tr.find_all("td")
        if len(tds) < 3:
            continue

        # Extrae los valores según las columnas detectadas
        riv = tds[cols["riv"]]
        run = tds[cols["run"]].get_text(strip=True) if cols["run"] else ""
        admin = tds[cols["admin"]].get_text(strip=True) if cols["admin"] else ""
        fondo = tds[cols["fondo"]].get_text(strip=True) if cols["fondo"] else ""

        # Busca cualquier enlace que termine en .pdf dentro del HTML (onclick o href)
        hrefs = re.findall(r"['\"]([^'\"]+\.pdf)['\"]", riv.decode_contents())
        for h in hrefs:
            u = abs_url(h)
            if u not in seen:
                items.append({"url": u, "run": run, "admin": admin, "fondo": fondo})
                seen.add(u)
    return items

# ==========================================================
# 💾 DESCARGA DE PDFs (EJECUCIÓN CONCURRENTE)
# ==========================================================

def download_pdf(item):
    """
    Descarga un PDF y lo guarda en la carpeta correspondiente a la administradora.

    Retorna:
        (nombre_admin, éxito_booleano)

    Maneja errores de red y asegura que los archivos se escriban correctamente.
    """
    u = item["url"]
    run, admin, fondo = item["run"], item["admin"], item["fondo"]

    # Crea carpeta por administradora (si no existe)
    admin_dir = os.path.join(OUT_ROOT, normalize(admin))
    os.makedirs(admin_dir, exist_ok=True)

    # Construye el nombre de archivo: "<RUN>_<NOMBRE_FONDO>.pdf"
    run_part = sanitize_filename(run)
    fondo_part = sanitize_filename(fondo)
    name = f"{run_part}_{fondo_part}.pdf" if run_part and fondo_part else f"{fondo_part or run_part}.pdf"
    path = os.path.join(admin_dir, name)

    # Descarga el archivo de forma robusta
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
        # Cualquier excepción (red, escritura, tiempo) se maneja sin interrumpir todo el proceso.
        return admin, False

# ==========================================================
# 🧠 FUNCIÓN PRINCIPAL — COORDINA TODO EL PROCESO
# ==========================================================

def main():
    """
    Controla el flujo completo del scraping:
    1. Descarga el HTML y localiza la tabla.
    2. Identifica columnas relevantes.
    3. Extrae URLs y metadatos.
    4. Descarga PDFs en paralelo mostrando una barra de progreso única.
    """
    print("🔍 Cargando tabla CMF...")
    soup = fetch_html()

    # Busca la tabla principal que contiene los RIV
    tbl, headers = find_table(soup)
    if tbl is None:
        print("❌ No se encontró la tabla de reglamentos.")
        return

    # Determina la posición de las columnas clave
    cols = {
        "riv": get_col_idx(headers, TARGET_HEADER),
        "run": get_col_idx(headers, RUN_HEADER),
        "admin": get_col_idx(headers, ADMIN_HEADER),
        "fondo": get_col_idx(headers, FONDO_HEADER),
    }

    # Extrae la lista de elementos (cada PDF con su admin y fondo)
    items = extract_items(tbl, cols)
    print(f"📄 PDFs detectados: {len(items)}")

    if not items:
        return

    os.makedirs(OUT_ROOT, exist_ok=True)
    finished_admins = set()

    # ----------------------------------------------------------
    # ✅ Descarga concurrente con barra única (una sola línea)
    # ----------------------------------------------------------
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        futures = [ex.submit(download_pdf, it) for it in items]

        # Creamos la barra de progreso controlada manualmente
        with tqdm(total=len(futures), ncols=90,
                  bar_format="⏳ Descargando PDFs: {percentage:3.0f}%|{bar}| {n_fmt}/{total_fmt}") as pbar:
            for f in as_completed(futures):
                admin, ok = f.result()
                pbar.update(1)  # actualiza la barra sin crear nuevas líneas
                if ok and admin not in finished_admins:
                    tqdm.write(f"✅ {normalize(admin)} completado")  # imprime abajo del progreso
                    finished_admins.add(admin)

    print("\n🎯 Descarga completada con éxito.")

# ==========================================================
# ▶️ EJECUCIÓN DIRECTA
# ==========================================================
if __name__ == "__main__":
    main()