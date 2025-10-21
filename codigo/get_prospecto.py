# -*- coding: utf-8 -*-
"""
===============================================================================
get_prospecto.py — Extracción completa CMF: RUNs (Selenium) + Folletos (requests)
===============================================================================

🧩 Propósito
- Paso A: Obtener listas de RUN (identificadores de fondos) desde el portal CMF,
          que renderiza sus tablas con JavaScript (por eso usamos Selenium).
- Paso B: Con esas listas, descargar TODOS los folletos PDF por serie de cada RUN
          sin usar navegador, replicando el backend de la función JS `verFolleto()`.

📦 Dependencias (instalar en tu venv)
    pip install selenium requests beautifulsoup4 tqdm lxml pandas

🗂 Estructura de salida
    data/
    ├── runs/
    │   ├── runs_ffmm.csv     ← RUNs de Fondos Mutuos (FM)
    │   ├── runs_fir.csv      ← RUNs de Fondos de Inversión Públicos (FI)
    │   └── runs_finr.csv     ← RUNs de Fondos de Inversión No Rescatables (FINR)
    └── folletos/
        ├── FM/
        │   ├── <RUN>/
        │   │   ├── <SERIE>.pdf
        │   │   └── ...
        ├── FI/
        │   └── <RUN>/...
        └── FINR/
            └── <RUN>/...

🧠 Decisiones de diseño (resumen)
- Para RUN: Selenium + time.sleep(3) (idéntico a tu versión que funciona), y luego BeautifulSoup para parsear.
- Para Folletos: requests + BeautifulSoup + regex → POST a `ver_folleto_fm.php` (backend oficial), GET de PDF.
- Orquestación: si ya existen CSV en `data/runs/`, se reutilizan (no se fuerza Selenium) a menos que `FORCE_REFRESH_RUNS = True`.

⚠️ Avisos
- El portal puede cambiar IDs internos (w3-propertyvalue-XXXXX). Ajusta `DATASETS` si CMF cambia esos números.
- Este script está pensado para ejecutarse desde la raíz del repo (donde está `data/` y `codigo/`).
===============================================================================
"""

# ============================================================================
# 📚 IMPORTS
# ============================================================================
import os
import re
import time
import pandas as pd
from urllib.parse import urljoin

# Scraping sin navegador
import requests
from bs4 import BeautifulSoup
from tqdm import tqdm

# Selenium para tablas dinámicas (RUNs)
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By


# ============================================================================
# ⚙️ CONFIGURACIÓN GLOBAL
# ============================================================================
# ---- Endpoints CMF para folletos (paso B, sin Selenium)
BASE_URL   = "https://www.cmfchile.cl"
ENTITY_URL = f"{BASE_URL}/institucional/mercados/entidad.php"      # Ficha del fondo (pestaña 68)
POST_URL   = f"{BASE_URL}/institucional/inc/ver_folleto_fm.php"    # Backend que devuelve URL firmada del PDF

HEADERS = {
    # User-Agent realista; algunos firewalls bloquean agentes vacíos o "sospechosos"
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)",
    "Referer": ENTITY_URL,  # muchos servidores validan este campo
}

# ---- Directorios de trabajo
DATA_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "../data"))
RUNS_DIR = os.path.join(DATA_DIR, "runs")
OUT_ROOT = os.path.join(DATA_DIR, "folletos")
os.makedirs(RUNS_DIR, exist_ok=True)
os.makedirs(OUT_ROOT, exist_ok=True)

# ---- Control de ritmo (descargas PDF)
PAUSE_S = 0.20  # Pequeña pausa entre PDFs para evitar rate limiting de CMF

# ---- Control de extracción de RUNs
FORCE_REFRESH_RUNS = False  # Pon en True si quieres regenerar CSVs de RUN aunque existan

# ---- Mapeo tipos de fondo ↔ código CMF (para folletos)
TIPO_MAP = {
    "fm":   "RGFMU",  # Fondos Mutuos
    "fi":   "RFI",    # Fondos de Inversión (públicos)
    "finr": "RFNR",   # Fondos de Inversión No Rescatables (no públicos)
}

# ---- Mapeo tipos de fondo ↔ archivo CSV de RUN esperado
TIPO_CSV = {
    "fm":   "runs_ffmm.csv",
    "fi":   "runs_fir.csv",
    "finr": "runs_finr.csv",
}

# ---- Páginas CMF (IDs del CMS) para extraer RUN con Selenium (paso A)
#      Estos IDs son los que funcionan hoy; si CMF cambia, actualízalos.
BASE_RUN_LIST_URL = "https://www.cmfchile.cl/portal/principal/613/w3-propertyvalue-{}.html"
DATASETS = {
    "fm":   {"numero_pagina": "18585"},  # Fondos Mutuos
    "fi":   {"numero_pagina": "23492"},  # Fondos de Inversión Públicos
    "finr": {"numero_pagina": "18584"},  # Fondos de Inversión No Rescatables
}


# ============================================================================
# 🧠 PASO A — OBTENER RUNS CON SELENIUM (solo si hace falta)
# ============================================================================
def configura_navegador() -> webdriver.Chrome:
    """
    Construye un Chrome headless "seguro" para correr en CI/servidores.

    - --headless:     no abre ventana (más rápido y estable)
    - --no-sandbox / --disable-dev-shm-usage: flags útiles en contenedores Linux
    """
    options = Options()
    options.add_argument("--headless=new")           # modo headless moderno
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    # Si tu entorno requiere un binario específico de Chrome/Chromium,
    # define: options.binary_location = "/ruta/a/chrome"
    driver = webdriver.Chrome(options=options)
    return driver


def obtiene_rut_como_run(numero_pagina: str) -> list[str]:
    """
    Extrae los RUT desde la tabla dinámica del portal CMF y los transforma a RUN.

    Flujo (idéntico a tu versión que funciona):
      1) Selenium abre la URL del dataset (ej. FFMM) → el JS rellena la tabla.
      2) Espera fija de 3s (conexión realista; evita depender del DOM ready).
      3) Busca la tabla por XPATH id='listado_fiscalizados'.
      4) BeautifulSoup parsea las filas y extrae la 1ª columna (RUT).
      5) RUN = parte antes del guión del RUT (ej. '8638-3' → '8638').

    Devuelve:
      Lista de strings con RUN (solo dígitos). Ej.: ["8638", "8700", ...]
    """
    url = BASE_RUN_LIST_URL.format(numero_pagina)
    xpath = '//*[@id="listado_fiscalizados"]'

    driver = configura_navegador()
    print(f"🌐 Cargando listado: {url}")
    driver.get(url)

    # Mantengo tu sleep explícito (3s) porque dijiste que así "funciona".
    # Si tu red es lenta, súbelo a 4-5s.
    time.sleep(3)

    try:
        table_element = driver.find_element(By.XPATH, xpath)
    except Exception:
        driver.quit()
        raise ValueError(f"❌ No se encontró la tabla en la página {url}")

    soup = BeautifulSoup(table_element.get_attribute("innerHTML"), "lxml")

    # Tomamos solo la 1ª celda (columna RUT) de cada fila
    valores_rut = [
        celda.text.strip()
        for fila in soup.find_all("tr")
        for celda in fila.find_all("td")[:1]
    ]
    # Convertimos "NNNN-DV" → "NNNN" y filtramos casos raros sin guión
    runs = [rut.split("-")[0] for rut in valores_rut if "-" in rut]

    driver.quit()
    return runs


def guarda_csv_runs(nombre_tipo: str, runs: list[str]) -> str:
    """
    Persiste la lista de RUN en ./data/runs/<archivo_tipo>.csv

    - nombre_tipo: 'fm' | 'fi' | 'finr'
    - Devuelve la ruta absoluta del CSV creado.
    """
    filename = TIPO_CSV[nombre_tipo]
    out_path = os.path.join(RUNS_DIR, filename)
    pd.DataFrame({"run": runs}).to_csv(out_path, index=False, encoding="utf-8")
    print(f"✅ {len(runs)} RUNs guardados en {out_path}")
    return out_path


def obtener_runs_para_tipo(nombre_tipo: str) -> list[str]:
    """
    Orquestra la obtención de RUN para un tipo de fondo:
    - Si existe el CSV y no se fuerza refresco → se reutiliza.
    - Si no existe (o se fuerza) → se extrae con Selenium y se guarda.

    Devuelve:
      Lista de RUN (strings).
    """
    csv_path = os.path.join(RUNS_DIR, TIPO_CSV[nombre_tipo])

    if os.path.exists(csv_path) and not FORCE_REFRESH_RUNS:
        print(f"📄 Reutilizando CSV existente: {csv_path}")
        return pd.read_csv(csv_path)["run"].astype(str).tolist()

    # No existe o pedimos refrescar → Selenium
    print(f"🔍 Extrayendo RUNs con Selenium para tipo {nombre_tipo.upper()} ...")
    num = DATASETS[nombre_tipo]["numero_pagina"]
    runs = obtiene_rut_como_run(num)
    guarda_csv_runs(nombre_tipo, runs)
    return runs


# ============================================================================
# 🧩 PASO B — DESCARGA DE FOLLETOS SIN SELENIUM (replica verFolleto)
# ============================================================================
def get_table_for_run(session: requests.Session, run: str, tipo: str):
    """
    Descarga el HTML de la pestaña 68 (folletos) para un RUN y devuelve la tabla <table id="tabla_resultado">.

    - tipo: 'fm' | 'fi' | 'finr' → se mapea a 'RGFMU' | 'RFI' | 'RFNR'
    - La pestaña 68 es la vista "Folletos" dentro de la ficha del fondo.
    """
    tipoentidad = TIPO_MAP.get(tipo.lower())
    if not tipoentidad:
        raise ValueError("Tipo inválido. Usa 'fm', 'fi' o 'finr'.")

    params = {
        "mercado": "V",
        "rut": str(run),
        "grupo": "",
        "tipoentidad": tipoentidad,
        "vig": "VI",
        "control": "svs",
        "pestania": "68",  # Pestaña “Folletos”
    }

    r = session.get(ENTITY_URL, params=params, headers=HEADERS, timeout=40)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "lxml")

    tabla = soup.find("table", id="tabla_resultado")
    if not tabla:
        raise RuntimeError(f"⚠️ No se encontró #tabla_resultado para RUN {run} ({tipoentidad})")
    return tabla


def extract_verFolleto_calls(tabla_html) -> list[tuple[str, str, str]]:
    """
    Extrae todas las llamadas JS de la forma:
        onclick="verFolleto('RUN','SERIE','RUTADMIN')"
    Devuelve una lista de tuplas: (runFondo, serie, rutAdmin)
    """
    html = str(tabla_html)
    pattern = r"verFolleto\('(\d+)','([^']+)','(\d+)'\)"
    return re.findall(pattern, html)


def download_folleto(session: requests.Session, run: str, serie: str, rut_admin: str, dest_dir: str) -> bool:
    """
    Reproduce el flujo de `verFolleto()`:
      1) POST a /institucional/inc/ver_folleto_fm.php con {runFondo, serie, rutAdmin}
      2) La respuesta es una URL firmada hacia /sitio/aplic/serdoc/ver_sgd.php?s567=...
      3) GET a esa URL → contenido PDF
      4) Guardado en disco: <dest_dir>/<SERIE>.pdf
    """
    payload = {"runFondo": run, "serie": serie, "rutAdmin": rut_admin}

    # Solicita el enlace temporal al backend oficial
    r = session.post(POST_URL, data=payload, headers=HEADERS, timeout=30)
    r.raise_for_status()
    link = r.text.strip()

    if not link or "ERROR" in link:
        tqdm.write(f"⚠️ Folleto no disponible: RUN={run}, SERIE={serie}")
        return False

    pdf_url = urljoin(BASE_URL, link)
    pdf = session.get(pdf_url, headers=HEADERS, timeout=60)

    # Validación mínima: 200 OK y firma %PDF
    if pdf.status_code != 200 or not pdf.content.startswith(b"%PDF"):
        tqdm.write(f"⚠️ Error al descargar {pdf_url}")
        return False

    os.makedirs(dest_dir, exist_ok=True)
    dest_file = os.path.join(dest_dir, f"{serie}.pdf")
    with open(dest_file, "wb") as f:
        f.write(pdf.content)
    return True


def descargar_folletos_por_run(run: str, tipo: str):
    """
    Descarga todos los folletos por serie para un RUN concreto y un tipo de fondo.

    - Crea una sesión requests persistente (cookies/keep-alive).
    - Obtiene la tabla de folletos (pestaña 68).
    - Extrae verFolleto() y descarga cada PDF.
    - Organiza en: data/folletos/<TIPO>/<RUN>/<SERIE>.pdf
    """
    session = requests.Session()
    session.headers.update(HEADERS)

    print(f"\n📄 Procesando RUN {run} ({tipo.upper()}) ...")
    try:
        tabla = get_table_for_run(session, run, tipo)
    except Exception as e:
        print(f"❌ Error al obtener tabla para RUN {run}: {e}")
        return

    triples = extract_verFolleto_calls(tabla)
    if not triples:
        print(f"⚠️ No se encontraron series para RUN {run}")
        return

    dest_dir = os.path.join(OUT_ROOT, tipo.upper(), str(run))
    os.makedirs(dest_dir, exist_ok=True)

    # Barra de progreso por RUN (una sola línea viva); mensajes de archivo con tqdm.write
    for (run_fondo, serie, rut_admin) in triples:
        ok = download_folleto(session, run_fondo, serie, rut_admin, dest_dir)
        if ok:
            print(f"  • {serie}.pdf descargado correctamente")
        time.sleep(PAUSE_S)

    print(f"✅ RUN {run} ({tipo.upper()}) completado con éxito.")


# ==========================================================
# ⚡ OPTIMIZACIÓN: DESCARGA PARALELA DE RUNS (ThreadPoolExecutor)
# ==========================================================
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

def descargar_folletos_desde_runs(runs: list[str], tipo: str = "FM", max_workers: int = 4):
    """
    Punto de entrada optimizado y detallado:
      - Descarga folletos en paralelo por RUN (multi-thread seguro).
      - Muestra progreso en consola con métricas, tiempos y totales.
      - Evita repetir descargas ya existentes.

    Args:
        runs (list[str]): Lista de RUNs (strings o ints).
        tipo (str): Tipo de fondo ('FM', 'FI', 'FINR') — usado para carpetas y API CMF.
        max_workers (int): Número de hilos concurrentes (4 recomendado).
    """
    if not runs:
        print(f"⚠️ Lista de RUN vacía para tipo {tipo.upper()}. Nada que hacer.")
        return

    tipo_uc = tipo.upper().strip()
    print(f"\n🚀 Iniciando descargas paralelas para {len(runs)} fondos tipo {tipo_uc}")
    print(f"🧵 Máximo de hilos concurrentes: {max_workers}")
    print(f"📅 Inicio: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("──────────────────────────────────────────────────────────────")

    # --- Filtrado de RUNs ya descargados ---
    pendientes = []
    omitidos = 0
    for run in runs:
        dest_dir = os.path.join(OUT_ROOT, tipo_uc, str(run))
        if os.path.exists(dest_dir) and any(f.endswith(".pdf") for f in os.listdir(dest_dir)):
            tqdm.write(f"⏩ RUN {run} ya descargado previamente (omitido).")
            omitidos += 1
        else:
            pendientes.append(run)

    print(f"📊 {len(pendientes)} RUN pendientes / {omitidos} omitidos por existir.")
    if not pendientes:
        print(f"✅ Todos los RUNs de tipo {tipo_uc} ya estaban descargados.")
        return

    # --- Ejecución en paralelo ---
    inicio_global = time.time()
    completados, errores = 0, 0

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(descargar_folletos_por_run, run, tipo): run for run in pendientes}

        for future in as_completed(futures):
            run = futures[future]
            inicio_run = time.time()
            try:
                future.result()
                duracion = time.time() - inicio_run
                tqdm.write(f"✅ RUN {run} completado en {duracion:.1f}s")
                completados += 1
            except Exception as e:
                tqdm.write(f"❌ Error en RUN {run}: {e}")
                errores += 1

    # --- Resumen final ---
    dur_total = time.time() - inicio_global
    print("\n──────────────────────────────────────────────────────────────")
    print(f"🏁 Descargas finalizadas para tipo {tipo_uc}")
    print(f"📦 RUNs procesados correctamente: {completados}")
    print(f"⚠️ RUNs con error: {errores}")
    print(f"⏩ RUNs omitidos (ya descargados): {omitidos}")
    print(f"⏱️ Tiempo total de ejecución: {dur_total/60:.2f} min")
    print("📅 Fin:", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    print("──────────────────────────────────────────────────────────────\n")

# ============================================================================
# ▶️ BLOQUE PRINCIPAL — ORQUESTACIÓN END-TO-END
# ============================================================================
if __name__ == "__main__":
    """
    Orden de ejecución:
      1) Para cada tipo (FM, FI, FINR):
           - Si NO hay CSV de RUNs o FORCE_REFRESH_RUNS=True → usar Selenium para generarlo.
           - Si YA existe → reutilizarlo (sin tocar Selenium).
      2) Con las tres listas (o las que existan), descargar todos los folletos.
    """
    print("\n🔧 Parámetros:")
    print(f"   DATA_DIR            = {DATA_DIR}")
    print(f"   RUNS_DIR            = {RUNS_DIR}")
    print(f"   OUT_ROOT (folletos) = {OUT_ROOT}")
    print(f"   FORCE_REFRESH_RUNS  = {FORCE_REFRESH_RUNS}")

    # 1) Obtener RUNs por tipo (reutiliza CSV si existen y no forzamos refresco)
    runs_por_tipo: dict[str, list[str]] = {}
    for tipo in ("fm", "fi", "finr"):
        try:
            runs = obtener_runs_para_tipo(tipo)
            runs_por_tipo[tipo] = runs
        except Exception as e:
            print(f"❌ Error obteniendo RUNs para {tipo.upper()}: {e}")
            runs_por_tipo[tipo] = []

    # 2) Descargar folletos para cada tipo con su lista de RUNs
    for tipo, runs in runs_por_tipo.items():
        try:
            descargar_folletos_desde_runs(runs, tipo)
        except Exception as e:
            print(f"❌ Error descargando folletos para {tipo.upper()}: {e}")

    print("\n✅ Proceso global finalizado. Revisa ./data/folletos/")