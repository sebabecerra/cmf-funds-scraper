"""
===============================================================================
CMF Scraper — Extracción de RUN de Fondos (FFMM, FIR, FINR)
===============================================================================

🧩 Propósito:
Obtiene automáticamente los RUN (identificadores únicos) de fondos
desde las tablas del portal de la CMF. Requiere Selenium porque
las tablas se cargan dinámicamente con JavaScript.

📦 Dependencias (instalar en tu venv):
    pip install selenium beautifulsoup4 pandas lxml

💾 Resultado:
Guarda tres archivos CSV en ./data/runs/ :
    - runs_ffmm.csv
    - runs_fir.csv
    - runs_finr.csv

🧠 Decisiones de diseño (resumen):
- Usamos Selenium (navegador real) porque la tabla no viene en el HTML inicial,
  sino que se inyecta luego por JavaScript; requests/BS4 solos no alcanzan.
- Mantenemos una espera simple (time.sleep(3)) como en tu versión original
  para no alterar el comportamiento que ya te funciona.
- El parseo del HTML se hace con BeautifulSoup porque es más cómodo y rápido
  para recorrer filas/celdas que hacerlo vía Selenium puro.
===============================================================================
"""

# ==========================================================
# 📚 LIBRERÍAS
# ==========================================================
import os            # Manejo de rutas y creación de carpetas
import time          # Pequeña espera para dar tiempo a que el JS cargue la tabla
import pandas as pd  # Para construir y guardar los CSV de salida

# Selenium: abre el navegador en modo headless, localiza elementos, etc.
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By

# BeautifulSoup: parser HTML para recorrer la tabla renderizada
from bs4 import BeautifulSoup

# ==========================================================
# ⚙️ CONFIGURACIÓN
# ==========================================================
# BASE_URL es el patrón de las páginas CMF que listan entidades.
# Cada tipo de fondo tiene su "numero_pagina" (ID interno del CMS de CMF).
BASE_URL = "https://www.cmfchile.cl/portal/principal/613/w3-propertyvalue-{}.html"

# OUT_ROOT define dónde se guardarán los CSV resultantes.
# Usamos una carpeta relativa al repo/proyecto: ./data/runs
OUT_ROOT = os.path.abspath("./data/runs")
os.makedirs(OUT_ROOT, exist_ok=True)  # Crea la carpeta si no existe (idempotente)

# DATASETS mapea nombre lógico → número de página CMF.
# Estos IDs los determina la CMF; no los calculamos, solo los usamos.
DATASETS = {
    "FFMM": {"numero_pagina": "18585"},  # Fondos Mutuos
    "FIR":  {"numero_pagina": "23492"},  # Fondos de Inversión Públicos
    "FINR": {"numero_pagina": "18584"},  # Fondos de Inversión No Públicos
}

# ==========================================================
# 🧠 CONFIGURA NAVEGADOR (HEADLESS)
# ==========================================================
def configura_navegador():
    """
    Configura Chrome en modo headless y retorna el WebDriver listo para usar.

    Por qué headless:
      - Evita abrir una ventana gráfica (útil en servidores/CI).
      - Mantiene el comportamiento del navegador real (necesario para ejecutar JS).

    Notas:
      - No tocamos flags adicionales (no-sandbox/dev-shm) para no alterar tu entorno.
      - Si corres en contenedores muy restringidos, podrías necesitar esos flags.
    """
    options = Options()
    options.add_argument("--headless")              # No abre la ventana del navegador
    options.add_argument("--no-sandbox")            # (útil en algunos Linux/CI)
    options.add_argument("--disable-dev-shm-usage") # (útil en contenedores con /dev/shm limitado)

    # Crea la instancia de Chrome con las opciones anteriores.
    driver = webdriver.Chrome(options=options)
    return driver

# ==========================================================
# 🔍 OBTIENE RUN DESDE UNA PÁGINA CMF
# ==========================================================
def obtiene_rut_como_run(numero_pagina: str):
    """
    Extrae los valores RUT de la tabla CMF, los transforma a RUN (sin dígito verificador)
    y retorna una lista limpia.

    Flujo:
      1) Construye la URL específica para el dataset (por ejemplo, FFMM).
      2) Abre la página con Selenium.
      3) Espera 3 segundos para que el JS inyecte la tabla en el DOM.
      4) Busca la tabla por XPATH (id='listado_fiscalizados').
      5) Convierte el HTML de esa tabla a BeautifulSoup y recorre filas/celdas.
      6) De cada RUT (ej. "8638-3"), obtiene solo la parte numérica antes del guión ("8638").
      7) Devuelve la lista de RUN como strings.

    Importante:
      - Mantenemos time.sleep(3) tal como tu versión original (no usamos WebDriverWait)
        para NO cambiar el timing que ya te funciona en tu entorno.
    """
    # Construimos la URL a partir del número de página comunicado por la CMF
    url = BASE_URL.format(numero_pagina)
    # XPATH que apunta a la tabla renderizada por JavaScript (tiene id="listado_fiscalizados")
    xpath = '//*[@id="listado_fiscalizados"]'

    # Inicia el navegador headless
    driver = configura_navegador()
    print(f"🌐 Cargando página: {url}")
    driver.get(url)

    # *Espera fija* (tu implementación original) para que el JS alcance a crear la tabla en el DOM.
    # Si en tu red la CMF a veces demora más, sube a 4 o 5 segundos.
    time.sleep(3)

    try:
        # Localiza el elemento <table id="listado_fiscalizados"> por XPATH
        table_element = driver.find_element(By.XPATH, xpath)
    except Exception:
        # Si no se encuentra, cerramos el driver y comunicamos el problema.
        driver.quit()
        raise ValueError(f"❌ No se encontró la tabla en la página {url}")

    # Obtenemos el HTML interno de la tabla (ya renderizada) y se lo pasamos a BeautifulSoup
    soup = BeautifulSoup(table_element.get_attribute("innerHTML"), "lxml")

    # Extraemos los RUT desde la primera celda (td[0]) de cada fila <tr>.
    # Luego, para cada RUT con formato "NNNN-DV", nos quedamos con "NNNN".
    valores_rut = [
        celda.text.strip()
        for fila in soup.find_all("tr")       # Recorre todas las filas de la tabla
        for celda in fila.find_all("td")[:1]  # Solo la primera celda de cada fila (columna RUT)
    ]
    # Limpieza: de "8638-3" deja "8638"; filtra celdas que no traen guión por seguridad
    runs = [rut.split("-")[0] for rut in valores_rut if "-" in rut]

    # Siempre cerrar el navegador para liberar recursos
    driver.quit()
    return runs

# ==========================================================
# 💾 GUARDA CSV
# ==========================================================
def guarda_csv(nombre: str, runs: list):
    """
    Guarda la lista de RUNs en ./data/runs/<nombre>.csv

    - 'nombre' se usa para armar el nombre del archivo: runs_ffmm.csv, etc.
    - El CSV tiene una sola columna 'run' (valores como "8638", "8700", ...).
    """
    out_file = os.path.join(OUT_ROOT, f"runs_{nombre.lower()}.csv")
    pd.DataFrame({"run": runs}).to_csv(out_file, index=False, encoding="utf-8")
    print(f"✅ {len(runs)} RUNs guardados en {out_file}")

# ==========================================================
# 🚀 FUNCIÓN PRINCIPAL
# ==========================================================
def obtener_todos_los_runs():
    """
    Itera sobre FFMM, FIR y FINR:
      - Obtiene la lista de RUN para cada dataset usando la función anterior.
      - Guarda un CSV por dataset en ./data/runs.
      - Devuelve un diccionario con todas las listas (útil si quieres encadenar procesos).
    """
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
        # Cualquier excepción no manejada cae aquí para mostrar un mensaje claro.
        print(f"❌ Error general: {e}")