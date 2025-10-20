# 🧾 CMF Scraper — Reglamentos Internos Vigentes (RIV)

Automatiza la descarga de los **Reglamentos Internos Vigentes (RIV)** publicados por la [Comisión para el Mercado Financiero (CMF Chile)](https://www.cmfchile.cl/), organizando los archivos PDF por **Administradora General de Fondos (AGF)**.

---

## 🎯 Propósito

Este proyecto permite:
- Extraer automáticamente todos los reglamentos internos disponibles en la CMF.
- Clasificarlos en carpetas según la administradora (`/data/rfm_pdfs/<AGF>/`).
- Controlar el proceso con **una sola barra de progreso limpia y continua**.
- Evitar duplicados, reconectar ante errores y registrar los resultados.

Ideal para analistas de fondos, investigadores o equipos que requieren un repositorio actualizado de reglamentos en formato estructurado.

---

## ⚙️ Instalación y entorno virtual

1. **Clona el repositorio**

   ```bash
   git clone https://github.com/sebabecerra/reglamentos_cmf.git
   cd reglamentos_cmf