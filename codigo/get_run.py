"""
===============================================================================
CMF Scraper — Extracción de RUN de Fondos (FFMM, FIR, FINR)
===============================================================================

🧩 Propósito:
Obtiene automáticamente los RUN (identificadores únicos) de fondos
desde las tablas del portal de la CMF. Requiere Selenium porque
las tablas se cargan dinámicamente con JavaScript.

📦 Dependencias:
    pip install selenium beautifulsoup4 pandas lxml

💾 Resultado:
Guarda tres archivos CSV en ./data/runs/ :
    - runs_ffmm.csv
    - runs_fir.csv
    - runs_finr.csv
===============================================================================
"""

# ==========================================================
# 📚 LIBRERÍAS
# ==========================================================
import os
import time
import pandas as pd
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from bs4 import BeautifulSoup

# ==========================================================
# ⚙️ CONFIGURACIÓN
# ==========================================================
BASE_URL = "https://www.cmfchile.cl/portal/principal/613/w3-propertyvalue-{}.html"

# Carpeta base donde se guardarán los CSV
OUT_ROOT = os.path.abspath("./data/runs")
os.makedirs(OUT_ROOT, exist_ok=True)

# Número de páginas y nombres de dataset
DATASETS = {
    "FFMM": {"numero_pagina": "18585"},
    "FIR": {"numero_pagina": "23492"},
    "FINR": {"numero_pagina": "18584"},
}

# ==========================================================
# 🧠 CONFIGURA NAVEGADOR (HEADLESS)
# ==========================================================
def configura_navegador():
    """Configura Chrome en modo headless y retorna el driver."""
    options = Options()
    options.add_argument("--headless")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    driver = webdriver.Chrome(options=options)
    return driver

# ==========================================================
# 🔍 OBTIENE RUN DESDE UNA PÁGINA CMF
# ==========================================================
def obtiene_rut_como_run(numero_pagina: str):
    """
    Extrae los valores RUT de la tabla CMF, los transforma a RUN (sin dígito verificador)
    y retorna una lista limpia.
    """
    url = BASE_URL.format(numero_pagina)
    xpath = '//*[@id="listado_fiscalizados"]'

    driver = configura_navegador()
    print(f"🌐 Cargando página: {url}")
    driver.get(url)

    # Esperar a que cargue la tabla
    time.sleep(3)

    try:
        table_element = driver.find_element(By.XPATH, xpath)
    except Exception:
        driver.quit()
        raise ValueError(f"❌ No se encontró la tabla en la página {url}")

    # Parseo HTML con BeautifulSoup
    soup = BeautifulSoup(table_element.get_attribute("innerHTML"), "lxml")

    # Extraer los RUT y limpiar el dígito verificador
    valores_rut = [
        celda.text.strip()
        for fila in soup.find_all("tr")
        for celda in fila.find_all("td")[:1]
    ]
    runs = [rut.split("-")[0] for rut in valores_rut if "-" in rut]

    driver.quit()
    return runs

# ==========================================================
# 💾 GUARDA CSV
# ==========================================================
def guarda_csv(nombre: str, runs: list):
    """Guarda la lista de RUNs en ./data/runs/<nombre>.csv"""
    out_file = os.path.join(OUT_ROOT, f"runs_{nombre.lower()}.csv")
    pd.DataFrame({"run": runs}).to_csv(out_file, index=False, encoding="utf-8")
    print(f"✅ {len(runs)} RUNs guardados en {out_file}")

# ==========================================================
# 🚀 FUNCIÓN PRINCIPAL
# ==========================================================
def obtener_todos_los_runs():
    """Itera sobre FFMM, FIR y FINR, obtiene los RUN y los guarda."""
    todos = {}
    for nombre, info in DATASETS.items():
        print(f"\n🔍 Extrayendo RUNs para {nombre} ...")
        runs = obtiene_rut_como_run(info["numero_pagina"])
        guarda_csv(nombre, runs)
        todos[nombre] = runs
    print("\n🏁 Proceso completado con éxito.")
    return todos

# ==========================================================
# ▶️ EJECUCIÓN DIRECTA
# ==========================================================
if __name__ == "__main__":
    try:
        obtener_todos_los_runs()
    except Exception as e:
        print(f"❌ Error general: {e}")