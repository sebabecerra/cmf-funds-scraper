"""
===============================================================================
CMF Downloader — Descarga de Folletos por Serie (recibe lista de RUN)
===============================================================================

🧩 Propósito
Descargar los folletos informativos PDF de la CMF para **una lista de RUN** ya
obtenida previamente (por ejemplo, desde un CSV generado con Selenium en otro script).

🧠 ¿Qué hace exactamente (sin Selenium)?
1) Para cada RUN:
   - Consulta la ficha del fondo (pestaña 68) vía HTTP.
   - Extrae las llamadas `onclick="verFolleto('RUN','SERIE','RUTADMIN')"` de la tabla.
   - Llama al endpoint `ver_folleto_fm.php` con esos 3 parámetros.
   - Ese endpoint devuelve una URL temporal firmada (`ver_sgd.php?...`).
   - Descarga el PDF y lo guarda en: `./data/folletos/<RUN>/<SERIE>.pdf`.

📦 Dependencias:
    pip install requests beautifulsoup4 tqdm lxml

📂 Salida:
    data/
    └── folletos/
        ├── 8638/
        │   ├── ALTOP.pdf
        │   ├── APV.pdf
        │   └── ...
        └── <RUN>/
            └── <SERIE>.pdf

💡 Uso programático:
    from descarga_folletos_por_runs import descargar_folletos_desde_runs
    runs = ["8638", "8700", ...]
    descargar_folletos_desde_runs(runs)

⚠️ Importante:
- Este script **no obtiene RUN**. Solo descarga folletos **a partir** de una lista dada.
- Si necesitas generar los RUN, usa tu script de Selenium y luego pásalos aquí.
===============================================================================
"""

# ===============================
# 📚 Imports
# ===============================
import os
import re
import time
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from tqdm import tqdm

# ===============================
# ⚙️ Configuración global
# ===============================

BASE_URL   = "https://www.cmfchile.cl"
ENTITY_URL = f"{BASE_URL}/institucional/mercados/entidad.php"      # ficha del fondo (pestaña 68)
POST_URL   = f"{BASE_URL}/institucional/inc/ver_folleto_fm.php"    # endpoint que replica verFolleto()

HEADERS = {
    # User-Agent "realista" para evitar bloqueos por agentes vacíos o sospechosos
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)",
    "Referer": ENTITY_URL,  # algunos backends validan el referer
}

DATA_DIR = os.path.abspath("./data")              # raíz de datos
OUT_ROOT = os.path.join(DATA_DIR, "folletos")     # destino de PDFs
os.makedirs(OUT_ROOT, exist_ok=True)              # crea si no existe

PAUSE_S = 0.15  # pequeña pausa entre descargas (buena práctica vs. rate limit)

# ===============================
# 🔍 1) Obtener la tabla de series (pestaña 68)
# ===============================

def get_table_for_run(session: requests.Session, run: int):
    """
    Descarga la página de la CMF para un RUN específico (pestaña 68) y
    devuelve el objeto <table id="tabla_resultado"> ya parseado.

    Por qué funciona:
    - La pestaña 68 es donde la CMF lista las series y el botón de “Ver Folleto”.
    - Esta pestaña SÍ se puede obtener con requests (no requiere JS para renderizar).

    Lanza:
        RuntimeError si no encuentra la tabla (RUN sin series o cambio HTML).
    """
    params = {
        "mercado": "V",
        "rut": str(run),
        "grupo": "",
        "tipoentidad": "RGFMU",
        "vig": "VI",
        "control": "svs",
        "pestania": "68",  # pestaña de “Folletos” en la ficha del fondo
    }
    r = session.get(ENTITY_URL, params=params, headers=HEADERS, timeout=40)
    r.raise_for_status()

    soup = BeautifulSoup(r.text, "lxml")
    tabla = soup.find("table", id="tabla_resultado")
    if not tabla:
        raise RuntimeError(f"No se encontró la tabla #tabla_resultado para RUN {run}")
    return tabla

# ===============================
# 🧠 2) Extraer parámetros de verFolleto()
# ===============================

def extract_verFolleto_calls(tabla_html) -> list[tuple[str, str, str]]:
    """
    Busca en el HTML las llamadas JS:
        onclick="verFolleto('RUN','SERIE','RUTADMIN')"
    y devuelve una lista de tuplas: (runFondo, serie, rutAdmin).

    Nota:
    - No navegamos ni “hacemos click”: leemos lo que el HTML ya trae.
    - Luego replicamos ese llamado a través del backend oficial.
    """
    html = str(tabla_html)
    pattern = r"verFolleto\('(\d+)','([^']+)','(\d+)'\)"
    return re.findall(pattern, html)

# ===============================
# 💾 3) Descargar un folleto (PDF) usando el backend oficial
# ===============================

def download_folleto(session: requests.Session, run: str, serie: str, rut_admin: str, dest_dir: str) -> bool:
    """
    Reproduce la función `verFolleto()` del portal:
      1) POST → /institucional/inc/ver_folleto_fm.php con {runFondo, serie, rutAdmin}
      2) Respuesta: URL firmada hacia /sitio/aplic/serdoc/ver_sgd.php?... (temporal)
      3) GET → descarga del PDF
      4) Guardado: <dest_dir>/<SERIE>.pdf

    Retorna:
        True si se descarga correctamente, False en caso contrario.
    """
    payload = {"runFondo": run, "serie": serie, "rutAdmin": rut_admin}

    # 1) Solicita el enlace temporal firmado
    r = session.post(POST_URL, data=payload, headers=HEADERS, timeout=30)
    r.raise_for_status()
    link = r.text.strip()

    # El backend devuelve 'ERROR' si no hay folleto para esa serie
    if not link or "ERROR" in link:
        tqdm.write(f"⚠️ No disponible: RUN={run}, SERIE={serie}")
        return False

    # 2) Normaliza URL y descarga el PDF
    pdf_url = urljoin(BASE_URL, link)
    pdf = session.get(pdf_url, headers=HEADERS, timeout=60)

    # 3) Validación mínima: código 200 y firma de PDF "%PDF"
    if pdf.status_code != 200 or not pdf.content.startswith(b"%PDF"):
        tqdm.write(f"⚠️ Error al descargar {pdf_url}")
        return False

    # 4) Persistencia en disco
    os.makedirs(dest_dir, exist_ok=True)
    dest_file = os.path.join(dest_dir, f"{serie}.pdf")
    with open(dest_file, "wb") as f:
        f.write(pdf.content)
    return True

# ===============================
# 🚀 4) Descargar folletos para un RUN
# ===============================

def descargar_folletos_por_run(run: int | str):
    """
    Orquesta el flujo completo de descarga para un RUN:
      a) Obtiene tabla de series.
      b) Extrae parámetros verFolleto().
      c) Descarga cada PDF y lo guarda en ./data/folletos/<RUN>/.

    Diseño:
    - Usa una requests.Session() por RUN (mantiene cookies/keep-alive).
    - Imprime progreso con tqdm sin ensuciar demasiada salida.
    """
    run_str = str(run)
    session = requests.Session()
    session.headers.update(HEADERS)

    print(f"\n📄 Procesando RUN {run_str} ...")
    try:
        tabla = get_table_for_run(session, run_str)
    except Exception as e:
        print(f"❌ Error al obtener tabla para RUN {run_str}: {e}")
        return

    triples = extract_verFolleto_calls(tabla)
    if not triples:
        print(f"⚠️ No se encontraron series para RUN {run_str}")
        return

    dest_dir = os.path.join(OUT_ROOT, run_str)
    os.makedirs(dest_dir, exist_ok=True)

    # Descarga secuencial: clara, estable y suficiente para la CMF
    for (run_fondo, serie, rut_admin) in tqdm(triples, desc=f"RUN {run_str}", ncols=90):
        ok = download_folleto(session, run_fondo, serie, rut_admin, dest_dir)
        if ok:
            tqdm.write(f"✅ {serie}.pdf descargado")
        time.sleep(PAUSE_S)

    print(f"🏁 RUN {run_str} completado → {dest_dir}")

# ===============================
# 🧩 5) API de alto nivel: recibe la lista de RUN y procesa todo
# ===============================

def descargar_folletos_desde_runs(runs: list[int | str]):
    """
    Punto de entrada recomendado cuando YA tienes la lista de RUN.
    Recorre la lista y llama a `descargar_folletos_por_run` por cada RUN.
    """
    if not runs:
        print("⚠️ Lista de RUN vacía. Nada que hacer.")
        return
    print(f"\n🚀 Iniciando descargas para {len(runs)} fondos...")
    for run in runs:
        try:
            descargar_folletos_por_run(run)
        except Exception as e:
            print(f"❌ Error en RUN {run}: {e}")
            continue
    print("\n🎯 Proceso finalizado. Archivos en ./data/folletos/")

# ===============================
# ▶️ Ejecución directa (demo)
# ===============================
if __name__ == "__main__":
    # 👇 Ejemplo mínimo: reemplaza por tu lista real de RUN (strings o ints).
    # Lo normal es leerlos de ./data/runs/runs_ffmm.csv generado por tu otro script.
    ejemplo_runs = ["8638"]  # <-- reemplaza/expande con tus RUN reales

    # Si prefieres leer desde CSV, descomenta:
    # import pandas as pd
    # import os
    # csv_path = os.path.join("./data", "runs_ffmm.csv")
    # ejemplo_runs = pd.read_csv(csv_path)["run"].astype(str).tolist()

    descargar_folletos_desde_runs(ejemplo_runs)