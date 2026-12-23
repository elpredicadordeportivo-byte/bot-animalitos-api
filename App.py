"""
API + recolector automático para Panel Animalitos (Venezuela).
Expone /api/sorteos en JSON compatible con wwwrapronosticos.netlify.app.

Uso en Render / Railway / VPS:
    pip install -r requirements.txt
    gunicorn app:app --bind 0.0.0.0:$PORT --workers 1 --threads 4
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
CACHE_FILE = os.environ.get("CACHE_FILE", "sorteos_cache.json")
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

MAX_NUM_BY_LOTTERY = {
    "Lotto Activo": 36,
    "La Granjita": 36,
    "Guácharo Activo": 75,
}

SOURCES = {
    "Lotto Activo": [
        "https://www.lottoresultados.com/resultados/animalitos/lotto-activo",
        "https://www.lottoactivo.com/resultados/lotto_activo/",
        "https://www.loteriadehoy.com/animalito/lottoactivo/resultados/",
    ],
    "La Granjita": [
        "https://1000resultados.com/resultados/la-granjita/",
        "https://www.lottoresultados.com/resultados/animalitos/la-granjita",
        "https://www.loteriadehoy.com/animalito/lagranjita/resultados/",
    ],
    "Guácharo Activo": [
        "https://www.lottoresultados.com/resultados/animalitos/guacharo-activo",
        "https://guacharoactivo.com.ve/",
        "https://www.loteriadehoy.com/animalito/guacharoactivo/resultados/",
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
        if val == 0:
            return "0"
        return f"{val:02d}"
    return s


def _valid_for_lottery(num: str, lottery_name: str) -> bool:
    if num not in ANIMALES:
        return False
    if num in ("0", "00"):
        return True
    return int(num) <= MAX_NUM_BY_LOTTERY.get(lottery_name, 75)


def _to_24h(hhmm_ampm: str):
    m = re.search(r"(\d{1,2}):(\d{2})\s*(AM|PM)", hhmm_ampm, re.I)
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


def _extract_animal_num(window_text: str, lottery_name: str):
    # Quitar el nombre de la lotería para que "Guácharo Activo" no se confunda con #75 Guácharo
    cleaned = re.sub(r"gu[aá]charo\s+activo", " ", window_text, flags=re.I)
    cleaned = re.sub(r"lotto\s+activo|la\s+granjita", " ", cleaned, flags=re.I)
    norm_text = _strip_accents(cleaned)
    for key in NAME_KEYS_SORTED:
        if re.search(rf"\b{re.escape(key)}\b", norm_text):
            num = NAME_TO_NUM[key]
            if _valid_for_lottery(num, lottery_name):
                return num
    for m_num in re.finditer(r"(?<!:)\b(00|[0-9]{1,2})\b(?!:)", window_text):
        num = _norm_num(m_num.group(1))
        if _valid_for_lottery(num, lottery_name):
            return num
    return None


def _load_cache():
    if os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and isinstance(data.get("draws"), list):
                _state["draws"] = data["draws"]
                _state["updated_at"] = data.get("updated_at")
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


def fetch_lottery_from_url(lottery_name: str, url: str, date_iso: str):
    _log(f"GET {lottery_name} -> {url}")
    resp = requests.get(url, headers=HEADERS, timeout=(3, 5))
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    text = soup.get_text("\n", strip=True)
    results = []
    seen_times = set()
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    for i, ln in enumerate(lines):
        m_time = _to_24h(ln)
        if not m_time or m_time in seen_times:
            continue
        now_ve_dt = datetime.now(VE_TZ)
        if date_iso == now_ve_dt.strftime("%Y-%m-%d") and m_time > now_ve_dt.strftime("%H:%M"):
            continue
        window_before = " ".join(lines[max(0, i - 3):i + 1])
        window_after = " ".join(lines[i:min(len(lines), i + 4)])
        num = _extract_animal_num(window_before, lottery_name) or _extract_animal_num(window_after, lottery_name)
        if not num:
            continue
        seen_times.add(m_time)
        results.append({
            "lottery": lottery_name,
            "date": date_iso,
            "time": m_time,
            "num": num,
            "animal": ANIMALES[num],
        })
    _log(f"OK {lottery_name} ({url}): HTTP {resp.status_code}, {len(resp.text)} bytes, {len(results)} sorteos")
    return results


def fetch_lottery(lottery_name: str, urls: list, date_iso: str):
    url_errors = []
    for url in urls:
        try:
            res = fetch_lottery_from_url(lottery_name, url, date_iso)
            if res:
                return lottery_name, res, url, None
            url_errors.append(f"{url}: sin coincidencias")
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
    _log(f"Iniciando barrido para {date_iso}...")
    collected = []
    errors = []
    sources_used = {}

    try:
        with ThreadPoolExecutor(max_workers=3) as executor:
            futures = [
                executor.submit(fetch_lottery, lot_name, urls, date_iso)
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
            merged = {
                f"{d['lottery']}|{d['date']}|{d['time']}": d
                for d in _state["draws"]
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
        _log(f"Barrido terminado: {len(collected)} nuevos, {len(_state['draws'])} total")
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


@app.route("/health")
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


@app.route("/debug")
def debug_sources():
    """Prueba cada URL en vivo y muestra qué responde."""
    date_iso = datetime.now(VE_TZ).strftime("%Y-%m-%d")
    report = {}
    for lot_name, urls in SOURCES.items():
        report[lot_name] = []
        for url in urls:
            try:
                resp = requests.get(url, headers=HEADERS, timeout=(3, 5))
                res = fetch_lottery_from_url(lot_name, url, date_iso) if resp.ok else []
                report[lot_name].append({
                    "url": url,
                    "status": resp.status_code,
                    "bytes": len(resp.text),
                    "draws_found": len(res),
                })
            except Exception as exc:
                report[lot_name].append({
                    "url": url,
                    "error": f"{type(exc).__name__}: {exc}",
                })
    return jsonify(report)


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
    threading.Thread(target=refresh_draws, daemon=True).start()
    with _lock:
        return jsonify({
            "ok": True,
            "refreshing": True,
            "updated_at": _state["updated_at"],
            "last_attempt_at": _state["last_attempt_at"],
            "count": len(_state["draws"]),
            "last_source": _state["last_source"],
            "last_error": _state["last_error"],
        })


_load_cache()
_bg_thread = threading.Thread(target=_bg_loop, daemon=True)
_bg_thread.start()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=port)
