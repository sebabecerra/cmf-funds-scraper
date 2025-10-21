import sys, os
sys.path.append(os.path.dirname(__file__))

from get_prospecto import descargar_folletos_desde_runs
import pandas as pd

# Ruta al CSV con los RUN obtenidos previamente (por tu script Selenium)
csv_path = os.path.join("./data/runs", "runs_ffmm.csv")

# 1️⃣ Carga los RUN desde el CSV
runs = pd.read_csv(csv_path)["run"].astype(str).tolist()
print(f"✅ {len(runs)} RUN cargados desde {csv_path}")

# 2️⃣ Llama a la función principal de descarga
descargar_folletos_desde_runs(runs)