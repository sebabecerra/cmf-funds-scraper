"""
===============================================================================
Descarga de Folletos por Serie desde la CMF (sin Selenium)
===============================================================================

🧩 Propósito:
Automatiza la descarga de los folletos informativos PDF de cada serie de un
Fondo Mutuo (identificado por su RUN) directamente desde la CMF.

Este script **no usa Selenium** (no abre navegador). En cambio, reproduce
exactamente la función JavaScript `verFolleto()` del sitio web de la CMF.

📄 Flujo general:
1️⃣ Descarga el HTML de la pestaña 68 del fondo (donde está la tabla de series).
2️⃣ Extrae todas las llamadas `onclick="verFolleto('RUN','SERIE','RUTADMIN')"`
3️⃣ Realiza una solicitud POST a:
       https://www.cmfchile.cl/institucional/inc/ver_folleto_fm.php
   con esos tres parámetros.
4️⃣ Este endpoint responde con una URL temporal firmada del tipo:
       /sitio/aplic/serdoc/ver_sgd.php?s567=TOKEN&t=TIMESTAMP
5️⃣ Descarga ese PDF y lo guarda como:
       ./data/folletos/<RUN>/<SERIE>.pdf

📦 Dependencias:
    pip install requests beautifulsoup4 tqdm lxml
===============================================================================
"""

# ==========================================================
# 📚 LIBRERÍAS NECESARIAS
# ==========================================================
import os
import re
import time
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup
from tqdm import tqdm

# ==========================================================
# ⚙️ CONFIGURACIÓN GLOBAL
# ==========================================================

# URLs base y endpoints de la CMF
BASE_URL = "https://www.cmfchile.cl"
ENTITY_URL = f"{BASE_URL}/institucional/mercados/entidad.php"  # ficha del fondo
POST_URL = f"{BASE_URL}/institucional/inc/ver_folleto_fm.php"  # endpoint JS

# Cabeceras HTTP: simulan un navegador real para evitar bloqueos
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)",
    "Referer": ENTITY_URL  # importante: muchos servidores validan el referer
}

# Carpeta de salida donde se guardarán los PDFs
OUT_ROOT = os.path.abspath("./data/folletos")
os.makedirs(OUT_ROOT, exist_ok=True)

# Pequeña pausa entre descargas (buena práctica para evitar rate limit)
PAUSE_S = 0.15

# ==========================================================
# 🔍 FUNCIÓN 1: Obtener la tabla HTML del fondo
# ==========================================================
def get_table_for_run(session, run: int):
    """
    Carga la página de detalle del fondo (pestaña 68) y devuelve
    el objeto BeautifulSoup correspondiente a la tabla <table id="tabla_resultado">.

    Parámetros:
        session (requests.Session): Sesión HTTP persistente.
        run (int): RUN del fondo (ejemplo: 8638).

    Retorna:
        bs4.element.Tag (tabla HTML)

    Lanza:
        RuntimeError si la tabla no existe (página sin folletos o estructura cambiada).
    """
    # Estos parámetros replican la URL real que usa la CMF al abrir la pestaña 68
    params = {
        "mercado": "V",
        "rut": str(run),
        "grupo": "",
        "tipoentidad": "RGFMU",
        "vig": "VI",
        "control": "svs",
        "pestania": "68"  # pestaña de "Folletos" en la ficha del fondo
    }

    # GET → descarga el HTML de la ficha del fondo
    r = session.get(ENTITY_URL, params=params, headers=HEADERS, timeout=40)
    r.raise_for_status()  # lanza excepción si hay error HTTP

    # Parseo del HTML con BeautifulSoup
    soup = BeautifulSoup(r.text, "lxml")

    # Busca la tabla con id="tabla_resultado" (donde están las series)
    tabla = soup.find("table", id="tabla_resultado")
    if not tabla:
        raise RuntimeError(f"⚠️ No se encontró la tabla #tabla_resultado para RUN {run}")

    return tabla

# ==========================================================
# 🧠 FUNCIÓN 2: Extraer parámetros de verFolleto()
# ==========================================================
def extract_verFolleto_calls(tabla_html):
    """
    Busca dentro del HTML las llamadas JavaScript del tipo:
        onclick="verFolleto('8638','ALTOP','96530900')"
    y extrae los tres parámetros que necesitamos.

    Parámetros:
        tabla_html: objeto BeautifulSoup o string con el HTML de la tabla.

    Retorna:
        Lista de tuplas (runFondo, serie, rutAdmin)
    """
    # Convertimos a string para buscar fácilmente con expresiones regulares
    html = str(tabla_html)

    # Captura las tres variables entre comillas
    pattern = r"verFolleto\('(\d+)','([^']+)','(\d+)'\)"
    matches = re.findall(pattern, html)

    return matches

# ==========================================================
# 💾 FUNCIÓN 3: Descargar un folleto (PDF)
# ==========================================================
def download_folleto(session, run, serie, rut_admin, dest_dir):
    """
    Descarga un folleto específico (serie) de un fondo, reproduciendo
    la función JS original verFolleto() del sitio CMF.

    Paso a paso:
    1️⃣ Realiza un POST a inc/ver_folleto_fm.php con los parámetros:
          {runFondo, serie, rutAdmin}
    2️⃣ El servidor devuelve una URL temporal (firmada) al archivo PDF.
    3️⃣ Realiza un GET a esa URL → obtiene el PDF.
    4️⃣ Guarda el PDF en la carpeta ./data/folletos/<RUN>/<SERIE>.pdf

    Retorna:
        True si se descarga correctamente, False en caso contrario.
    """
    # Datos que espera el backend (idénticos a los del JavaScript original)
    payload = {
        "runFondo": run,
        "serie": serie,
        "rutAdmin": rut_admin
    }

    # 1️⃣ POST → solicita al backend la URL temporal firmada del PDF
    r = session.post(POST_URL, data=payload, headers=HEADERS, timeout=30)
    r.raise_for_status()

    # La respuesta suele ser un string: "/sitio/aplic/serdoc/ver_sgd.php?s567=TOKEN..."
    link = r.text.strip()

    # Si no hay enlace o el backend devuelve "ERROR", lo reportamos
    if not link or "ERROR" in link:
        tqdm.write(f"⚠️ No disponible: RUN={run}, SERIE={serie}")
        return False

    # 2️⃣ Convierte a URL absoluta para poder descargar
    pdf_url = urljoin(BASE_URL, link)

    # 3️⃣ Descarga el PDF propiamente tal
    pdf = session.get(pdf_url, headers=HEADERS, timeout=60)

    # Validación: debe ser un PDF real
    if pdf.status_code != 200 or not pdf.content.startswith(b"%PDF"):
        tqdm.write(f"⚠️ Error al descargar {pdf_url}")
        return False

    # 4️⃣ Guarda el PDF en disco
    os.makedirs(dest_dir, exist_ok=True)
    dest_file = os.path.join(dest_dir, f"{serie}.pdf")
    with open(dest_file, "wb") as f:
        f.write(pdf.content)

    return True

# ==========================================================
# 🚀 FUNCIÓN 4: Descargar todos los folletos por RUN
# ==========================================================
def descargar_folletos_por_run(run: int):
    """
    Controla el flujo completo para un fondo específico:
      - Crea una sesión HTTP.
      - Obtiene la tabla de series.
      - Extrae los parámetros verFolleto().
      - Descarga cada folleto y muestra progreso.

    Parámetros:
        run (int): RUN del fondo (ejemplo: 8638)
    """
    # Crea una sesión persistente (mejor rendimiento y cookies compartidas)
    session = requests.Session()
    session.headers.update(HEADERS)

    print(f"\n📄 Procesando RUN {run} ...")

    # 1️⃣ Descarga el HTML y localiza la tabla de folletos
    tabla = get_table_for_run(session, run)

    # 2️⃣ Extrae los parámetros (RUN, SERIE, RUTADMIN)
    triples = extract_verFolleto_calls(tabla)

    if not triples:
        print(f"⚠️ No se encontraron series para RUN {run}")
        return

    # Crea carpeta destino: ./data/folletos/<RUN>/
    dest_dir = os.path.join(OUT_ROOT, str(run))
    os.makedirs(dest_dir, exist_ok=True)

    # 3️⃣ Descarga secuencial (con barra de progreso)
    for (run_fondo, serie, rut_admin) in tqdm(triples, desc=f"RUN {run}", ncols=90):
        ok = download_folleto(session, run_fondo, serie, rut_admin, dest_dir)
        if ok:
            tqdm.write(f"✅ {serie}.pdf descargado")
        time.sleep(PAUSE_S)

    print(f"🏁 RUN {run} completado. Archivos guardados en: {dest_dir}")

# ==========================================================
# ▶️ BLOQUE PRINCIPAL (punto de entrada)
# ==========================================================
if __name__ == "__main__":
    """
    Puedes modificar la lista `runs` con los RUN de los fondos
    que desees descargar. Cada RUN se procesará individualmente.
    """
    # Ejemplo: RUN del Fondo BCI Cartera Dinámica Conservadora
    runs = [8638]

    # Recorre y descarga los folletos de cada fondo
    for r in runs:
        try:
            descargar_folletos_por_run(r)
        except Exception as e:
            print(f"❌ Error en RUN {r}: {e}")