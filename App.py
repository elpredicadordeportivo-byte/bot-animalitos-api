"""
API + recolector automático ESTRICTO para Panel Animalitos (Venezuela).
Solo acepta sorteos emparejados dentro de la misma fila/tarjeta HTML
(sin ventanas de texto a ciegas) y bloquea horas futuras y títulos de lotería.

Uso en Render:
    gunicorn App:app --bind 0.0.0.0:$PORT --workers 1 --threads 4
"""

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone, timedelta
import json
import os
import re
import threading
import time
import unicodedata
from bs4 import BeautifulSoup
from flask import Flask, jsonify
from flask_cors import CORS
import requests

app = Flask(__name__)
CORS(app, resources={r"/api/*": {"origins": "*"}})

VE_TZ = timezone(timedelta(hours=-4))
CACHE_FILE = os.environ.get("CACHE_FILE", "sorteos_cache_v2_clean.json")
REFRESH_SECONDS = int(os.environ.get("REFRESH_SECONDS", "600"))
STUCK_REFRESH_SECONDS = 90

ANIMALES = {
    "0": "Delfín", "00": "Ballena", "01": "Carnero", "02": "Toro",
    "03": "Ciempiés", "04": "Alacrán", "05": "León", "06": "Rana",
    "07": "Perico", "08": "Ratón", "09": "Águila", "10": "Tigre",
    "11": "Gato", "12": "Caballo", "13": "Mono", "14": "Paloma",
    "15": "Zorro", "16": "Oso", "17": "Pavo", "18": "Burro",
    "19": "Chivo", "20": "Cochino", "21": "Gallo", "22": "Camello",
    "23": "Cebra", "24": "Iguana", "25": "Gallina", "26": "Vaca",
    "27": "Perro", "28": "Zamuro", "29": "Elefante", "30": "Caimán",
    "31": "Lapa", "32": "Ardilla", "33": "Pescado", "34": "Venado",
    "35": "Jirafa", "36": "Culebra", "37": "Tortuga", "38": "Búfalo",
    "39": "Lechuza", "40": "Avispa", "41": "Canguro", "42": "Tucán",
    "43": "Mariposa", "44": "Chigüire", "45": "Garza", "46": "Puma",
    "47": "Pavo Real", "48": "Puercoespín", "49": "Pereza", "50": "Canario",
    "51": "Pelícano", "52": "Pulpo", "53": "Caracol", "54": "Grillo",
    "55": "Hormiguero", "56": "Tiburón", "57": "Pato", "58": "Hormiga",
    "59": "Pantera", "60": "Camaleón", "61": "Panda", "62": "Cachicamo",
    "63": "Cangrejo", "64": "Gavilán", "65": "Araña", "66": "Lobo",
    "67": "Avestruz", "68": "Jaguar", "69": "Conejo", "70": "Bisonte",
    "71": "Guacamaya", "72": "Gorila", "73": "Hipopótamo", "74": "Turpial",
    "75": "Guácharo",
}

def _strip_accents(s: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", s.lower())
        if not unicodedata.combining(c)
    )

NAME_TO_NUM = {_strip_accents(name): num for num, name in ANIMALES.items()}
NAME_KEYS_SORTED = sorted(NAME_TO_NUM.keys(), key=len, reverse=True)

ANIMALS = {
    "0": "Delfín",
    "00": "Ballena",
    "01": "Carnero",
    "02": "Toro",
    "03": "Ciempiés",
    "04": "Alacrán",
    "05": "León",
    "06": "Rana",
    "07": "Perico",
    "08": "Ratón",
    "09": "Águila",
    "10": "Tigre",
    "11": "Gato",
    "12": "Caballo",
    "13": "Mono",
    "14": "Paloma",
    "15": "Zorro",
    "16": "Oso",
    "17": "Pavo",
    "18": "Burro",
    "19": "Chivo",
    "20": "Cochino",
    "21": "Gallo",
    "22": "Camello",
    "23": "Cebra",
    "24": "Iguana",
    "25": "Gallina",
    "26": "Vaca",
    "27": "Perro",
    "28": "Zamuro",
    "29": "Elefante",
    "30": "Caimán",
    "31": "Lapa",
    "32": "Ardilla",
    "33": "Pescado",
    "34": "Venado",
    "35": "Jirafa",
    "36": "Culebra",
    "37": "Tortuga",
    "38": "Búfalo",
    "39": "Lechuza",
    "40": "Avispa",
    "41": "Canguro",
    "42": "Tucán",
    "43": "Mariposa",
    "44": "Chigüire",
    "45": "Garza",
    "46": "Puma",
    "47": "Pavo Real",
    "48": "Puercoespín",
    "49": "Pereza",
    "50": "Canario",
    "51": "Pelícano",
    "52": "Pulpo",
    "53": "Caracol",
    "54": "Grillo",
    "55": "Hormiguero",
    "56": "Tiburón",
    "57": "Pato",
    "58": "Hormiga",
    "59": "Pantera",
    "60": "Camaleón",
    "61": "Panda",
    "62": "Cachicamo",
    "63": "Cangrejo",
    "64": "Gavilán",
    "65": "Araña",
    "66": "Lobo",
    "67": "Avestruz",
    "68": "Jaguar",
    "69": "Conejo",
    "70": "Bisonte",
    "71": "Guacamaya",
    "72": "Gorila",
    "73": "Hipopótamo",
    "74": "Turpial",
    "75": "Guácharo",
    "76": "Tuqueque",
    "77": "Hiena",
    "78": "Mapache",
    "79": "Gusano",
    "80": "Pingüino",
    "83": "Búho",
    "84": "Koala",
    "85": "Mosca",
    "86": "Piojo",
    "89": "Erizo de Mar",
    "90": "Calamar",
    "91": "Flamenco",
    "93": "Abeja",
    "94": "Pulga",
    "95": "Cardenal",
    "96": "Murciélago",
    "97": "Langosta",
    "98": "Rinoceronte",
    "99": "Guacharín"
}

MAX_NUM_BY_LOTTERY = {
    "Lotto Activo": 36,
    "La Granjita": 36,
    "Guácharo Activo": 75,
    "Lotto Chaima": 55,
    "Guacharito": 99,
    "Centena Animalitos": 36,
    "Centena Plus": 99,
    "Selva Plus": 99,
}

SOURCES = {
    "Lotto Activo": [
        "https://lotoven.com/animalitos/",
        "https://lotoven.com/animalito/lottoactivo/historial/{date_iso}/{date_iso}/",
    ],
    "La Granjita": [
        "https://lotoven.com/animalitos/",
        "https://lotoven.com/animalito/lagranjita/historial/{date_iso}/{date_iso}/",
    ],
    "Guácharo Activo": [
        "https://lotoven.com/animalitos/",
        "https://lotoven.com/animalito/guacharoactivo/historial/{date_iso}/{date_iso}/",
    ],
    "Lotto Chaima": [
        "https://lotoven.com/animalitos/",
        "https://lotoven.com/animalito/lotochaima/historial/{date_iso}/{date_iso}/",
    ],
    "Guacharito": [
        "https://lotoven.com/animalitos/",
        "https://lotoven.com/animalito/elguacharitomillonario/historial/{date_iso}/{date_iso}/",
    ],
    "Centena Animalitos": [
        "https://lotoven.com/animalitos/",
        "https://lotoven.com/animalito/centenaanimalitos/historial/{date_iso}/{date_iso}/",
    ],
    "Centena Plus": [
        "https://lotoven.com/animalitos/",
        "https://lotoven.com/animalito/centenaplus/historial/{date_iso}/{date_iso}/",
    ],
    "Selva Plus": [
        "https://lotoven.com/animalitos/",
        "https://lotoven.com/animalito/selvaplus/historial/{date_iso}/{date_iso}/",
    ],
}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "es-VE,es-419;q=0.9,es;q=0.8",
}

TIME_RE = re.compile(r"\b(\d{1,2}):(\d{2})\s*(AM|PM)\b", re.I)

_lock = threading.Lock()
_refreshing = False
_refresh_started_at = 0.0
_state = {
    "updated_at": None,
    "last_attempt_at": None,
    "draws": [],
    "last_error": None,
    "last_source": {},
}


def _log(msg: str):
    print(f"[BOT] {msg}", flush=True)


def _norm_num(raw: str) -> str:
    s = raw.strip()
    if s == "00":
        return "00"
    if s.isdigit():
        val = int(s)
        return "0" if val == 0 else f"{val:02d}"
    return s


def _valid_for_lottery(num: str, lottery_name: str) -> bool:
    if num not in ANIMALES:
        return False
    if num in ("0", "00"):
        return True
    return int(num) <= MAX_NUM_BY_LOTTERY.get(lottery_name, 75)


def _to_24h(text: str):
    m = TIME_RE.search(text)
    if not m:
        return None
    h = int(m.group(1))
    mins = m.group(2)
    ampm = m.group(3).upper()
    if ampm == "PM" and h != 12:
        h += 12
    if ampm == "AM" and h == 12:
        h = 0
    return f"{h:02d}:{mins}"


def _clean_lottery_titles(text: str) -> str:
    # Elimina los nombres de las loterías para no confundir "Guácharo Activo" con #75 Guácharo
    cleaned = re.sub(r"gu[aá]charo\s+activo", " ", text, flags=re.I)
    cleaned = re.sub(r"lotto\s+activo|la\s+granjita|lotto\s+chaima", " ", cleaned, flags=re.I)
    return cleaned


def _extract_exact_animal(block_text: str, lottery_name: str):
    """Solo acepta un bloque que tenga EXACTAMENTE un nombre de animal conocido."""
    norm = _strip_accents(_clean_lottery_titles(block_text))
    matched = []
    for key in NAME_KEYS_SORTED:
        if re.search(rf"\b{re.escape(key)}\b", norm):
            num = NAME_TO_NUM[key]
            if _valid_for_lottery(num, lottery_name):
                matched.append(num)
                # Evitar contar "pavo" si ya coincidió "pavo real"
                norm = re.sub(rf"\b{re.escape(key)}\b", " ", norm)
    # Si hay 0 o más de 1 animal distinto en el mismo recuadro, es ambiguo: se descarta
    if len(matched) == 1:
        return matched[0]
    return None


def _parse_strict_dom(html: str, lottery_name: str, date_iso: str, now_hhmm: str):
    """
    Parser flexible y estricto para lottoresultados.com:
      1) Intenta primero div.counter-wrapper (span.info + span.horario).
      2) Si la página sirve otra variante HTML sin counter-wrapper (has_cw=False),
         busca bloques pequeños (col-6, card, div, li, tr, a) que contengan
         EXACTAMENTE una hora AM/PM y un único animal válido.
    """
    soup = BeautifulSoup(html, "html.parser")
    results = []
    seen_times = set()

    def _try_add(info_txt: str, time_txt: str):
        m_time = _to_24h(time_txt)
        if not m_time or m_time in seen_times or m_time > now_hhmm:
            return False
        if lottery_name in ("Lotto Activo", "La Granjita", "Guácharo Activo") and not m_time.endswith(":00"):
            return False
        m_num = re.match(r"^(00|[0-9]{1,2})\b", info_txt.strip())
        num = None
        if m_num:
            cand = _norm_num(m_num.group(1))
            if _valid_for_lottery(cand, lottery_name):
                num = cand
        if not num:
            num = _extract_exact_animal(info_txt, lottery_name)
        if not num:
            return False
        seen_times.add(m_time)
        results.append({
            "lottery": lottery_name,
            "date": date_iso,
            "time": m_time,
            "animal": ANIMALS[num],
            "num": num,
        })
        return True

    # 1) Selector exacto counter-wrapper
    for card in soup.select("div.counter-wrapper"):
        info_el = card.select_one("span.info")
        time_el = card.select_one("span.horario") or card.select_one("span.info2")
        if info_el and time_el:
            _try_add(info_el.get_text(" ", strip=True), time_el.get_text(" ", strip=True))

    if results:
        results.sort(key=lambda r: r["time"])
        return results

    # 2) Fallback mejorado (compatible con lotoven.com historial y lottoresultados.com)
    time_re = re.compile(r"\b(0?[1-9]|1[0-2]):([0-5][0-9])\s*(AM|PM|a\.m\.|p\.m\.)\b", re.I)
    for el in soup.find_all(["div", "li", "tr", "td", "article", "section", "a"]):
        # Combinar texto visible + alt/title de imágenes internas (muy usado en lotoven.com)
        parts = [el.get_text(" ", strip=True)]
        for img in el.find_all("img"):
            if img.get("alt"):
                parts.append(img.get("alt").strip())
            if img.get("title"):
                parts.append(img.get("title").strip())
        txt = " ".join(x for x in parts if x)
        if not txt or len(txt) > 220:
            continue
        times = time_re.findall(txt)
        if len(times) != 1:
            continue
        raw_time = f"{times[0][0]}:{times[0][1]} {times[0][2]}"
        # Quitar la hora del texto antes de buscar el animal
        info_only = time_re.sub(" ", txt).strip()
        _try_add(info_only, raw_time)

    results.sort(key=lambda r: r["time"])
    return results


def _load_cache():
    try:
        if os.path.exists(CACHE_FILE):
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            with _lock:
                _state["updated_at"] = data.get("updated_at")
                draws = data.get("draws")
                if isinstance(draws, list):
                    _state["draws"] = draws
    except Exception as exc:
        _log(f"Error cargando cache: {exc}")


def _save_cache():
    try:
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(
                {"updated_at": _state["updated_at"], "draws": _state["draws"]},
                f,
                ensure_ascii=False,
            )
    except Exception as exc:
        _log(f"Error guardando cache: {exc}")


def _parse_lotoven_historial(html: str, lottery_name: str, date_iso: str, now_hhmm: str):
    """
    Parser exacto para las tablas de historial de lotoven.com:
      <tr>
        <td class="white">08:00 AM</td>
        <td><img src="/dist/animals_img/Bufalo_38.webp"><p>Bufalo</p></td>
        ...
      </tr>
    """
    soup = BeautifulSoup(html, "html.parser")
    results = []
    seen_times = set()
    for tr in soup.select("tbody tr"):
        tds = tr.find_all("td")
        if len(tds) < 2:
            continue
        time_txt = tds[0].get_text(" ", strip=True)
        m_time = _to_24h(time_txt)
        if not m_time or m_time in seen_times or m_time > now_hhmm:
            continue
        if lottery_name in ("Lotto Activo", "La Granjita", "Guácharo Activo") and not m_time.endswith(":00"):
            continue
        cell = tds[1]
        p_el = cell.find("p")
        animal_txt = p_el.get_text(" ", strip=True) if p_el else cell.get_text(" ", strip=True)
        low_txt = animal_txt.lower()
        if any(bad in low_txt for bad in ("en curso", "pendiente", "esperando", "por salir", "sin resultado")):
            continue
        # Prioridad 1: nombre exacto del animal en el texto visible
        num_txt = _extract_exact_animal(animal_txt, lottery_name) if animal_txt else None
        # Prioridad 2: imagen .webp únicamente si no hay nombre contradictorio
        num_img = None
        img = cell.find("img")
        if img and img.get("src"):
            m_src = re.search(r"/([a-z0-9-]+)_(\d{1,2})\.webp", img["src"], re.I)
            if m_src:
                cand = _norm_num(m_src.group(2))
                if _valid_for_lottery(cand, lottery_name):
                    num_img = cand
        num = num_txt or num_img
        # Si ambos existen pero NO coinciden, confiamos en el texto visible (evita falsos #17 Pavo)
        if not num:
            continue
        animal_name = ANIMALS.get(num)
        if not animal_name:
            continue
        seen_times.add(m_time)
        results.append({
            "lottery": lottery_name,
            "date": date_iso,
            "time": m_time,
            "animal": animal_name,
            "num": num or "?",
        })
    results.sort(key=lambda r: r["time"])
    return results


LOTOVEN_MAIN_TITLES = {
    "Lotto Activo": r"Resultados\s+Lotto\s+Activo(?!\s*2|\s*RD)",
    "La Granjita": r"Resultados\s+La\s+Granjita",
    "Guácharo Activo": r"Resultados\s+Gu[aá]charo\s+Activo",
    "Lotto Chaima": r"Resultados\s+Lot+o\s+Chaima",
    "Guacharito": r"Resultados\s+El\s+Guacharito\s+Millonario",
    "Centena Animalitos": r"Resultados\s+Centena\s+Animalitos",
    "Centena Plus": r"Resultados\s+Centena\s+Plus",
    "Selva Plus": r"Resultados\s+Selva\s+Plus",
}


def _parse_lotoven_main(html: str, lottery_name: str, date_iso: str, now_hhmm: str):
    """Extrae solo el bloque de la lotería desde https://lotoven.com/animalitos/."""
    title_pat = LOTOVEN_MAIN_TITLES.get(lottery_name)
    if not title_pat:
        return []
    # Buscar todas las coincidencias del título y usar la primera que contenga tarjetas counter-wrapper
    for m in re.finditer(title_pat, html, re.I):
        start = m.start()
        rest = html[m.end():]
        m_next = re.search(
            r"Resultados\s+(?:Lotto\s+Activo|La\s+Granjita|Gu[aá]charo\s+Activo|El\s+Guacharito|Selva\s+Plus|Centena\s+Plus|Centena\s+Animalitos|Mega\s+Animal|Ruleta\s+Activa|Chance\s+Con|La-Ricachona|Loto\s+Chaima|Quien\s+Somos)",
            rest,
            re.I,
        )
        section_html = html[start:m.end() + m_next.start()] if m_next else html[start:start + 30000]
        if "counter-wrapper" in section_html:
            res = _parse_strict_dom(section_html, lottery_name, date_iso, now_hhmm)
            if res:
                return res
    return []


def fetch_lottery(lottery_name: str, urls: list, date_iso: str, now_hhmm: str):
    url_errors = []
    for raw_url in urls:
        url = raw_url.format(date_iso=date_iso)
        try:
            resp = requests.get(url, headers=HEADERS, timeout=(5, 10))
            resp.raise_for_status()
            if url.rstrip("/") == "https://lotoven.com/animalitos":
                res = _parse_lotoven_main(resp.text, lottery_name, date_iso, now_hhmm)
            elif "lotoven.com" in url:
                res = _parse_lotoven_historial(resp.text, lottery_name, date_iso, now_hhmm)
            else:
                res = _parse_strict_dom(resp.text, lottery_name, date_iso, now_hhmm)
            _log(f"STRICT {lottery_name} ({url}): HTTP {resp.status_code}, {len(res)} verificados, len={len(resp.text)}")
            if len(res) == 0 and ("lotoven.com" in url or "loteriadehoy.com" in url):
                m_dbg = re.search(r"(08:00|09:00|10:00|Bufalo|Turpial|Caracol)", resp.text, re.I)
                if m_dbg:
                    s_i = max(0, m_dbg.start() - 120)
                    e_i = min(len(resp.text), m_dbg.end() + 180)
                    _log(f"LOTOVEN DBG {lottery_name}: {resp.text[s_i:e_i]!r}")
                else:
                    _log(f"LOTOVEN DBG {lottery_name}: sin coincidencia, tail={resp.text[-260:]!r}")
            if res:
                return lottery_name, res, url, None
            url_errors.append(f"{url}: 0 coincidencias estrictas")
        except Exception as exc:
            err_msg = f"{url}: {type(exc).__name__}: {exc}"
            _log(f"ERROR {lottery_name} -> {err_msg}")
            url_errors.append(err_msg)
    return lottery_name, [], None, " | ".join(url_errors)


def refresh_draws():
    global _refreshing, _refresh_started_at
    now_mono = time.monotonic()
    with _lock:
        if _refreshing and (now_mono - _refresh_started_at) < STUCK_REFRESH_SECONDS:
            return
        _refreshing = True
        _refresh_started_at = now_mono

    now_ve = datetime.now(VE_TZ)
    date_iso = now_ve.strftime("%Y-%m-%d")
    now_hhmm = now_ve.strftime("%H:%M")
    collected = []
    errors = []
    sources_used = {}

    try:
        with ThreadPoolExecutor(max_workers=4) as executor:
            futures = [
                executor.submit(fetch_lottery, lot_name, urls, date_iso, now_hhmm)
                for lot_name, urls in SOURCES.items()
            ]
            for fut in as_completed(futures):
                lot_name, res, used_url, err = fut.result()
                if res:
                    collected.extend(res)
                    sources_used[lot_name] = used_url
                elif err:
                    errors.append(f"{lot_name}: {err}")

        with _lock:
            # Reemplazar los sorteos de HOY solo para las loterías que devolvieron lectura limpia
            refreshed_lots = set(sources_used.keys())
            merged = {
                f"{d['lottery']}|{d['date']}|{d['time']}": d
                for d in _state["draws"]
                if not (d.get("date") == date_iso and d.get("lottery") in refreshed_lots)
            }
            for d in collected:
                merged[f"{d['lottery']}|{d['date']}|{d['time']}"] = d

            _state["draws"] = sorted(
                merged.values(),
                key=lambda x: (x["date"], x["time"], x["lottery"]),
            )
            _state["last_attempt_at"] = now_ve.isoformat()
            if collected:
                _state["updated_at"] = now_ve.isoformat()
            _state["last_error"] = "; ".join(errors) if errors else None
            if sources_used:
                _state["last_source"].update(sources_used)
            _save_cache()
        _log(f"Barrido estricto terminado: {len(collected)} hoy, {len(_state['draws'])} total")
    except Exception as exc:
        _log(f"Fallo general: {type(exc).__name__}: {exc}")
        with _lock:
            _state["last_attempt_at"] = now_ve.isoformat()
            _state["last_error"] = f"{type(exc).__name__}: {exc}"
    finally:
        with _lock:
            _refreshing = False


def _bg_loop():
    while True:
        try:
            refresh_draws()
        except Exception:
            pass
        time.sleep(REFRESH_SECONDS)


@app.route("/health", methods=["GET", "HEAD"])
def health():
    with _lock:
        return jsonify({
            "ok": True,
            "refreshing": _refreshing,
            "total_draws": len(_state["draws"]),
            "updated_at": _state["updated_at"],
            "last_attempt_at": _state["last_attempt_at"],
            "last_source": _state["last_source"],
            "last_error": _state["last_error"],
        })


@app.route("/api/sorteos")
def api_sorteos():
    with _lock:
        has_draws = bool(_state["draws"])
    if not has_draws:
        _load_cache()
        with _lock:
            has_draws = bool(_state["draws"])
    if not has_draws:
        refresh_draws()
    with _lock:
        resp = jsonify({
            "updated_at": _state["updated_at"],
            "count": len(_state["draws"]),
            "draws": _state["draws"],
        })
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return resp


@app.route("/api/actualizar", methods=["POST", "GET"])
def api_actualizar():
    refresh_draws()
    with _lock:
        resp = jsonify({
            "ok": True,
            "refreshing": False,
            "updated_at": _state["updated_at"],
            "last_attempt_at": _state["last_attempt_at"],
            "count": len(_state["draws"]),
            "last_source": _state["last_source"],
            "last_error": _state["last_error"],
        })
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return resp


_load_cache()
_bg_thread = threading.Thread(target=_bg_loop, daemon=True)
_bg_thread.start()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=port)