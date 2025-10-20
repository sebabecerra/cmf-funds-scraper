# 🧾 CMF Scraper — Reglamentos Internos Vigentes (RIV)

<p align="left">
  <img src="https://img.shields.io/badge/Python-3.11-blue">
  <img src="https://img.shields.io/badge/License-MIT-green">
  <img src="https://img.shields.io/badge/Status-Active-success">
  <img src="https://img.shields.io/badge/Dependencies-up%20to%20date-brightgreen">
</p>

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
   ```

2. **Crea y activa el entorno virtual**

   ```bash
   python -m venv .venv
   source .venv/bin/activate      # En macOS / Linux
   # .venv\Scripts\activate     # En Windows
   ```

3. **Instala las dependencias**

   ```bash
   pip install -r requirements.txt
   ```

---

## 🚀 Uso básico

Ejecuta el script principal:

```bash
python codigo/get_reglamentos.py
```

Durante la ejecución verás una **barra de progreso única** y mensajes solo al completar una AGF:

```
⏳ Descargando PDFs:  45%|███████████████▍                   | 1123/2524
✅ BANCHILE ADMINISTRADORA GENERAL DE FONDOS S A completado
✅ FALCOM ADMINISTRADORA GENERAL DE FONDOS S A completado
```

Los archivos PDF se guardarán en:

```
data/rfm_pdfs/<NOMBRE_AGF>/
```

Y se generará también:

```
administradoras_unicas.txt
```

---

## ⚙️ Configuración avanzada

Puedes ajustar el rendimiento editando las variables al inicio del script:

```python
MAX_WORKERS = 10        # Número de descargas simultáneas
REQUEST_PAUSE_S = 0.1   # Pausa entre solicitudes (segundos)
OUT_ROOT = "./data/rfm_pdfs"  # Carpeta de salida
```

💡 *Sugerencias:*
- Aumenta `MAX_WORKERS` si tienes buena conexión.
- Reduce `REQUEST_PAUSE_S` si quieres más velocidad.
- Cambia `OUT_ROOT` para guardar en otro directorio.

---

## 📂 Estructura del proyecto

```bash
reglamentos_cmf/
├── codigo/
│   ├── get_reglamentos.py     # Script principal
│   └── utils/                 # Funciones auxiliares (opcional)
├── data/
│   └── rfm_pdfs/              # PDFs descargados (auto-generado)
├── .gitignore
├── README.md
└── requirements.txt
```

---

## 🧩 Dependencias principales

| Paquete | Uso principal |
|----------|----------------|
| `requests` | Descarga HTTP robusta |
| `beautifulsoup4` | Parsing de HTML |
| `lxml` | Parser XML/HTML rápido |
| `tqdm` | Barra de progreso |
| `urllib3` | Reintentos automáticos |
| `typing_extensions` | Compatibilidad de tipos |

---

## 🧱 Ejemplo de resultado

Estructura final generada automáticamente:

```
data/rfm_pdfs/
├── BANCHILE ADMINISTRADORA GENERAL DE FONDOS S A/
│   ├── 10802_FONDO MUTUO BANCHILE AHORRO NOMINAL.pdf
│   └── 10781_FONDO BANCHILE DEUDA CORTO PLAZO.pdf
├── MONEDA S A ADMINISTRADORA GENERAL DE FONDOS/
│   └── 10796_MONEDA PATRIA CLO DEBT FONDO DE INVERSIÓN.pdf
└── administradoras_unicas.txt
```

---

## 🧠 Buenas prácticas

- No subas los PDFs al repositorio (están excluidos en `.gitignore`).
- Ejecuta el scraper en intervalos regulares para mantener la base actualizada.
- Si cambias la estructura de columnas en la CMF, ajusta los encabezados en el script:
  ```python
  TARGET_HEADER = "Reglamento Interno Vigente"
  RUN_HEADER = "RUN del Fondo"
  ADMIN_HEADER = "Nombre Administradora"
  FONDO_HEADER = "Nombre del Fondo"
  ```

---

## 🤝 Contribuciones

Pull requests y mejoras son bienvenidas.  
Si detectas errores o quieres aportar una mejora, crea un *issue* o envía un PR.

---

## 🧾 Licencia

Distribuido bajo licencia **MIT**.  
Consulta el archivo [LICENSE](LICENSE) para más detalles.

---

## ✨ Autor

**J. Sebastián Becerra Cartes**    
📍 Santiago, Chile  
💻 [github.com/sebabecerra](https://github.com/sebabecerra)  
🔗 [linkedin.com/in/sebabecerra](https://linkedin.com/in/sebabecerra)
