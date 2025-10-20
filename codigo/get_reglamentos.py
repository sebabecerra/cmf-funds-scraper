# ==========================================================
# CMF scraper — RIV por administradora
# Estructura de guardado:
#   ./rfm_pdfs/<NOMBRE_ADMIN_NORMALIZADO>/<RUN>_<NombreFondo>.pdf
# Además: genera administradoras_unicas.txt (set de administradoras)
# ==========================================================
# pip install requests beautifulsoup4 lxml

import os, re, time, unicodedata, string
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

URL = "https://www.cmfchile.cl/institucional/inc/deposito_fondos_mutuos.php"
#OUT_ROOT = os.path.abspath("/content/drive/MyDrive/Reglamentos_CMF/rfm_pdfs")
OUT_ROOT = os.path.abspath("./rfm_pdfs")
HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": URL}

TARGET_HEADER = "Reglamento Interno Vigente"
RUN_HEADER    = "RUN del Fondo"
ADMIN_HEADER  = "Nombre Administradora"
FONDO_HEADER  = "Nombre del Fondo"   # <- nuevo: para el nombre del archivo

# ----------------------- utilidades -----------------------

def normalize_label(s: str) -> str:
    if s is None: return ""
    s = str(s).replace("\u00A0"," ").replace("\u2007"," ").replace("\u202F"," ")
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = s.lower()
    keep = string.ascii_lowercase + string.digits + " "
    s = "".join(ch if ch in keep else " " for ch in s)
    s = re.sub(r"\s+", " ", s).strip()
    return s

def sanitize_for_filename(s: str, maxlen: int = 120) -> str:
    s = unicodedata.normalize("NFKD", str(s))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"[\\/:*?\"<>|\r\n\t]+", "_", s)
    s = re.sub(r"\s+", " ", s).strip()
    return (s or "archivo")[:maxlen]

def sanitize_dirname(s: str, maxlen: int = 120) -> str:
    s = unicodedata.normalize("NFKD", str(s))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    keep = string.ascii_letters + string.digits + " "
    s = "".join(ch if ch in keep else " " for ch in s)
    s = re.sub(r"\s+", " ", s).strip()
    s = s.upper()
    return (s or "_SIN_ADMIN")[:maxlen]

def _abs_url(u: str) -> str:
    if not u: return u
    if u.startswith("//"): return "https:" + u
    if u.startswith("/"):  return urljoin(URL, u)
    return u

def _unique_path(path: str) -> str:
    base, ext = os.path.splitext(path)
    i, out = 1, path
    while os.path.exists(out):
        out = f"{base}_{i}{ext}"; i += 1
    return out

# ----------------------- carga contenedor -----------------------

def fetch_html():
    r = requests.get(URL, headers=HEADERS, timeout=60)
    r.raise_for_status()
    return r.text

def load_container_html(html=None):
    if html is None:
        html = fetch_html()
    soup = BeautifulSoup(html, "lxml")
    cont = soup.find(id="tabla_resultado") or soup

    if os.path.exists("tabla.html"):
        with open("tabla.html","r",encoding="utf-8") as f:
            local = f.read()
        frag = BeautifulSoup(local, "lxml")
        cont_from_file = frag.find(id="tabla_resultado")
        cont = cont_from_file or frag

    with open("cont_dump.html","w",encoding="utf-8") as f:
        f.write(str(cont))
    return soup, cont, html

# ----------------------- localizar tabla y columnas -----------------------

def find_table_with_header(root: BeautifulSoup, header_contains: str):
    goal = normalize_label(header_contains)
    candidates = root.find_all("table")
    if root.name == "table":
        candidates = [root] + candidates
    for tbl in candidates:
        ths = []
        thead = tbl.find("thead")
        if thead and thead.find_all("th"):
            ths = thead.find_all("th")
        else:
            first_tr = tbl.find("tr")
            if first_tr:
                ths = first_tr.find_all("th")
        if not ths: continue
        labels_norm = [normalize_label(th.get_text(separator=" ", strip=True)) for th in ths]
        if any(goal in h or h == goal for h in labels_norm):
            return tbl, labels_norm
    return None, []

def get_col_index(labels_norm, target_text):
    tgt = normalize_label(target_text)
    for i, h in enumerate(labels_norm):
        if h == tgt: return i
    tset = set(tgt.split())
    best_i, best_score = None, 0
    for i, h in enumerate(labels_norm):
        hset = set(h.split())
        if tset.issubset(hset):
            sc = len(tset)/max(1,len(hset))
            if sc > best_score:
                best_i, best_score = i, sc
    if best_i is not None: return best_i
    for i, h in enumerate(labels_norm):
        if tgt in h: return i
    return None

def iter_body_rows(table: BeautifulSoup):
    tbody = table.find("tbody")
    if tbody:
        for tr in tbody.find_all("tr"):
            yield tr
    else:
        trs = table.find_all("tr")
        for tr in trs[1:]:
            yield tr

# ----------------------- extracción SOLO RIV + RUN + ADMIN + FONDO -----------------------

def extract_riv_items(table: BeautifulSoup, col_riv_idx: int, col_run_idx: int, col_admin_idx: int, col_fondo_idx: int):
    """
    Devuelve lista de items:
      [{"url": "...pdf", "run": "<RUN>", "admin": "<Nombre Admin>", "fondo": "<Nombre del Fondo>"}]
    """
    items, seen = [], set()
    for tr in iter_body_rows(table):
        cells = tr.find_all(["td","th"])
        if col_riv_idx is None or col_riv_idx >= len(cells): continue
        td_riv = cells[col_riv_idx]

        run_val   = cells[col_run_idx].get_text(separator=" ", strip=True)   if (col_run_idx   is not None and col_run_idx   < len(cells)) else ""
        admin_val = cells[col_admin_idx].get_text(separator=" ", strip=True) if (col_admin_idx is not None and col_admin_idx < len(cells)) else ""
        fondo_val = cells[col_fondo_idx].get_text(separator=" ", strip=True) if (col_fondo_idx is not None and col_fondo_idx < len(cells)) else ""

        # onclick '...pdf'
        for el in td_riv.select("[onclick]"):
            oc = el.get("onclick","")
            for m in re.finditer(r"verArchivo\(\s*['\"]([^'\"]+?\.pdf)['\"]\s*\)", oc, re.I):
                u = _abs_url(m.group(1))
                if u not in seen:
                    items.append({"url": u, "run": run_val, "admin": admin_val, "fondo": fondo_val}); seen.add(u)
            for m in re.finditer(r"""['"]([^'"]+?\.pdf)['"]""", oc, re.I):
                u = _abs_url(m.group(1))
                if u not in seen:
                    items.append({"url": u, "run": run_val, "admin": admin_val, "fondo": fondo_val}); seen.add(u)

        # href directos a .pdf (por si acaso)
        for a in td_riv.select("a[href]"):
            href = a.get("href","")
            if ".pdf" in href.lower():
                u = _abs_url(href)
                if u not in seen:
                    items.append({"url": u, "run": run_val, "admin": admin_val, "fondo": fondo_val}); seen.add(u)
    return items

# ----------------------- descarga en carpetas por ADMIN -----------------------

def download_items_by_admin(items, max_files=None, pause_s=0.35):
    """
    Guarda en:
       ./rfm_pdfs/<ADMIN_NORMALIZADA>/<RUN>_<NombreFondo>.pdf
    """
    os.makedirs(OUT_ROOT, exist_ok=True)

    admins_set = set()
    count = 0

    for it in items:
        u        = it.get("url","")
        run_raw  = it.get("run","").strip()
        admin_raw= it.get("admin","").strip()
        fondo_raw= it.get("fondo","").strip()

        admin_dir_name = sanitize_dirname(admin_raw) if admin_raw else "_SIN_ADMIN"
        admins_set.add(admin_dir_name)
        admin_dir = os.path.join(OUT_ROOT, admin_dir_name)
        os.makedirs(admin_dir, exist_ok=True)

        # nombre archivo: <RUN>_<NombreFondo>.pdf (sanitizado)
        run_part   = sanitize_for_filename(run_raw)   if run_raw   else ""
        fondo_part = sanitize_for_filename(fondo_raw) if fondo_raw else ""
        if run_part and fondo_part:
            fname = f"{run_part}_{fondo_part}.pdf"
        elif run_part:
            fname = f"{run_part}.pdf"
        elif fondo_part:
            fname = f"{fondo_part}.pdf"
        else:
            base = os.path.basename(urlparse(u).path) or "archivo.pdf"
            if not base.lower().endswith(".pdf"):
                base += ".pdf"
            fname = sanitize_for_filename(base)

        path = _unique_path(os.path.join(admin_dir, fname))

        print(f"⬇︎ {admin_dir_name}/{fname}")
        try:
            r = requests.get(u, headers=HEADERS, stream=True, timeout=60, allow_redirects=True)
        except Exception as e:
            print(f"   [ERROR] conexión: {type(e).__name__}: {e}")
            time.sleep(pause_s); count += 1
            if max_files and count >= max_files: break
            continue

        print(f"   HTTP {r.status_code}")
        if r.status_code != 200:
            r.close(); time.sleep(pause_s); count += 1
            if max_files and count >= max_files: break
            continue

        it_stream = r.iter_content(chunk_size=8192)
        first = next(it_stream, b"")
        ctype = (r.headers.get("Content-Type") or "").lower()
        if not first or (("pdf" not in ctype) and (not first.startswith(b"%PDF-"))):
            print("   [WARN] No parece PDF (Content-Type/firma). Saltando.")
            r.close(); time.sleep(pause_s); count += 1
            if max_files and count >= max_files: break
            continue

        with open(path, "wb") as f:
            f.write(first)
            for chunk in it_stream:
                if chunk: f.write(chunk)
        r.close()
        print(f"   ✓ Guardado")

        time.sleep(pause_s); count += 1
        if max_files and count >= max_files: break

    # set de administradoras detectadas (ordenado)
    admins_list = sorted(admins_set)
    with open("administradoras_unicas.txt","w",encoding="utf-8") as f:
        for a in admins_list:
            f.write(a + "\n")
    print(f"[INFO] administradoras_unicas.txt generado ({len(admins_list)} administradoras).")

# ----------------------- main -----------------------

if __name__ == "__main__":
    soup, cont, full = load_container_html()
    if cont is None:
        raise RuntimeError("No se encontró #tabla_resultado")

    table, labels_norm = find_table_with_header(cont, TARGET_HEADER)
    if table is None:
        print("[ERROR] No se encontró una <table> con el encabezado objetivo.")
        raise SystemExit(1)

    col_riv   = get_col_index(labels_norm, TARGET_HEADER)
    col_run   = get_col_index(labels_norm, RUN_HEADER)
    col_admin = get_col_index(labels_norm, ADMIN_HEADER)
    col_fondo = get_col_index(labels_norm, FONDO_HEADER)

    print("[INFO] Índices -> RIV:", col_riv, "| RUN:", col_run, "| ADMIN:", col_admin, "| FONDO:", col_fondo)
    if col_riv is None:
        print("[ERROR] No se pudo resolver la columna de RIV.")
        raise SystemExit(1)

    items = extract_riv_items(table, col_riv, col_run, col_admin, col_fondo)
    print(f"[INFO] PDFs detectados en '{TARGET_HEADER}': {len(items)}")
    for it in items[:10]:
        print(f"   • {it['url']}  (RUN={it.get('run','')}, ADMIN={sanitize_dirname(it.get('admin',''))}, FONDO={it.get('fondo','')})")

    if items:
        download_items_by_admin(items, max_files=None)  # None => todos
    else:
        print("[WARN] No se detectaron PDFs en la columna objetivo.")
