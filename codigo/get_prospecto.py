"""
===============================================================================
CMF Downloader — Extracción y descarga de Folletos por Serie (versión completa)
===============================================================================

🧩 Propósito:
Automatiza la descarga de los folletos informativos PDF publicados por la CMF 
para cada fondo (identificado por su RUN) y sus respectivas series.

💡 Enfoque híbrido:
1️⃣ Usa Selenium una sola vez para obtener la lista de RUN de Fondos Mutuos (FFMM).
2️⃣ Usa requests + BeautifulSoup para descargar todos los folletos PDF sin navegador.

📦 Dependencias:
    pip install selenium requests beautifulsoup4 tqdm lxml pandas

📂 Estructura generada:
    data/
    ├── runs_ffmm.csv
    └── folletos/
        ├── 8638/
        │   ├── ALTOP.pdf
        │   ├── APV.pdf
        │   └── ...
        ├── 8700/
        └── ...
===============================================================================
"""

# ==========================================================
# 📚 LIBRERÍAS
# ==========================================================
import os
import re
import time
import pandas as pd
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup
from tqdm import tqdm
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By

# ==========================================================
# ⚙️ CONFIGURACIÓN GLOBAL
# ==========================================================
BASE_URL = "https://www.cmfchile.cl"
ENTITY_URL = f"{BASE_URL}/institucional/mercados/entidad.php"
POST_URL = f"{BASE_URL}/institucional/inc/ver_folleto_fm.php"
LISTADO_URL = f"{BASE_URL}/portal/principal/613/w3-propertyvalue-{{}}.html"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)",
    "Referer": ENTITY_URL
}

DATA_DIR = os.path.abspath("./data")
OUT_ROOT = os.path.join(DATA_DIR, "folletos")
os.makedirs(OUT_ROOT, exist_ok=True)
PAUSE_S = 0.2  # pausa entre descargas

# ==========================================================
# 🧩 FUNCIÓN 1: Obtener lista de RUN con Selenium
# ==========================================================
def obtiene_run_con_selenium(numero_pagina="18585", salida_csv="runs_ffmm.csv"):
    """
    Usa Selenium para acceder al listado de Fondos Mutuos en la CMF y extrae los RUN.
    Guarda los resultados en un CSV.
    """
    url = LISTADO_URL.format(numero_pagina)
    print(f"🔍 Accediendo al listado de Fondos Mutuos en: {url}")

    options = Options()
    options.add_argument('--headless')
    options.add_argument('--no-sandbox')
    options.add_argument('--disable-dev-shm-usage')

    driver = webdriver.Chrome(options=options)
    driver.get(url)
    time.sleep(2)

    runs = []
    try:
        table = driver.find_element(By.XPATH, '//*[@id="listado_fiscalizados"]')
        soup = BeautifulSoup(table.get_attribute('innerHTML'), 'html.parser')
        for fila in soup.find_all('tr'):
            celdas = fila.find_all('td')
            if celdas:
                rut = celdas[0].get_text(strip=True)
                if "-" in rut:
                    runs.append(rut.split("-")[0])
    finally:
        driver.quit()

    salida = os.path.join(DATA_DIR, salida_csv)
    pd.DataFrame({"run": runs}).to_csv(salida, index=False, encoding="utf-8")
    print(f"✅ {len(runs)} RUN guardados en {salida}")
    return runs

# ==========================================================
# 🔍 FUNCIÓN 2: Obtener la tabla HTML de un fondo
# ==========================================================
def get_table_for_run(session, run: int):
    """Descarga la pestaña 68 del fondo (folletos) y devuelve la tabla HTML."""
    params = {
        "mercado": "V",
        "rut": str(run),
        "grupo": "",
        "tipoentidad": "RGFMU",
        "vig": "VI",
        "control": "svs",
        "pestania": "68"
    }
    r = session.get(ENTITY_URL, params=params, headers=HEADERS, timeout=40)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "lxml")
    tabla = soup.find("table", id="tabla_resultado")
    if not tabla:
        raise RuntimeError(f"⚠️ No se encontró la tabla #tabla_resultado para RUN {run}")
    return tabla

# ==========================================================
# 🧠 FUNCIÓN 3: Extraer parámetros de verFolleto()
# ==========================================================
def extract_verFolleto_calls(tabla_html):
    """Busca las llamadas onclick="verFolleto('RUN','SERIE','RUTADMIN')"."""
    html = str(tabla_html)
    pattern = r"verFolleto\('(\d+)','([^']+)','(\d+)'\)"
    return re.findall(pattern, html)

# ==========================================================
# 💾 FUNCIÓN 4: Descargar un folleto PDF
# ==========================================================
def download_folleto(session, run, serie, rut_admin, dest_dir):
    """
    Simula la función JS verFolleto() del portal CMF:
    POST -> inc/ver_folleto_fm.php -> obtiene enlace temporal firmado.
    GET -> descarga el PDF y lo guarda.
    """
    payload = {"runFondo": run, "serie": serie, "rutAdmin": rut_admin}
    r = session.post(POST_URL, data=payload, headers=HEADERS, timeout=30)
    r.raise_for_status()

    link = r.text.strip()
    if not link or "ERROR" in link:
        tqdm.write(f"⚠️ No disponible: RUN={run}, SERIE={serie}")
        return False

    pdf_url = urljoin(BASE_URL, link)
    pdf = session.get(pdf_url, headers=HEADERS, timeout=60)
    if pdf.status_code != 200 or not pdf.content.startswith(b"%PDF"):
        tqdm.write(f"⚠️ Error al descargar {pdf_url}")
        return False

    os.makedirs(dest_dir, exist_ok=True)
    dest_file = os.path.join(dest_dir, f"{serie}.pdf")
    with open(dest_file, "wb") as f:
        f.write(pdf.content)
    return True

# ==========================================================
# 🚀 FUNCIÓN 5: Descargar folletos por RUN
# ==========================================================
def descargar_folletos_por_run(run: int):
    """
    Controla todo el flujo para un RUN:
      - Descarga HTML
      - Extrae series
      - Descarga PDFs
    """
    session = requests.Session()
    session.headers.update(HEADERS)
    print(f"\n📄 Procesando RUN {run} ...")

    try:
        tabla = get_table_for_run(session, run)
    except Exception as e:
        print(f"❌ Error al obtener tabla para RUN {run}: {e}")
        return

    triples = extract_verFolleto_calls(tabla)
    if not triples:
        print(f"⚠️ No se encontraron series para RUN {run}")
        return

    dest_dir = os.path.join(OUT_ROOT, str(run))
    os.makedirs(dest_dir, exist_ok=True)

    for (run_fondo, serie, rut_admin) in tqdm(triples, desc=f"RUN {run}", ncols=90):
        ok = download_folleto(session, run_fondo, serie, rut_admin, dest_dir)
        if ok:
            tqdm.write(f"✅ {serie}.pdf descargado")
        time.sleep(PAUSE_S)

    print(f"🏁 RUN {run} completado → {dest_dir}")

# ==========================================================
# ▶️ BLOQUE PRINCIPAL
# ==========================================================
if __name__ == "__main__":
    """
    Flujo completo:
    1️⃣ Obtiene lista de RUN (solo una vez, si no existe CSV)
    2️⃣ Descarga todos los folletos por serie
    """
    csv_path = os.path.join(DATA_DIR, "runs_ffmm.csv")

    if not os.path.exists(csv_path):
        print("📋 No se encontró runs_ffmm.csv — generando lista de RUNs...")
        runs = obtiene_run_con_selenium()
    else:
        print("📋 Leyendo RUNs desde CSV existente...")
        runs = pd.read_csv(csv_path)["run"].astype(str).tolist()
        print(f"✅ {len(runs)} RUN cargados desde runs_ffmm.csv")

    print(f"\n🚀 Iniciando descargas para {len(runs)} fondos...")

    for run in runs:
        try:
            descargar_folletos_por_run(run)
        except Exception as e:
            print(f"❌ Error en RUN {run}: {e}")
            continue

    print("\n🎯 Proceso finalizado. Archivos guardados en ./data/folletos/")