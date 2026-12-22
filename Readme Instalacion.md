# Bot API de Animalitos (Python)

IMPORTANTE: Este archivo **NO** se sube en Netlify Drop (Netlify solo sirve páginas HTML).
Se sube en un servidor que ejecute Python 24/7, por ejemplo **Render** o **Railway**.

## Pasos rápidos en Render (gratis para probar)
1. Crea un repositorio nuevo en https://github.com y sube estos 4 archivos:
   - `app.py`
   - `requirements.txt`
   - `Procfile`
   - `README_INSTALACION.md`
2. Entra a https://render.com → **New +** → **Web Service**.
3. Conecta tu repositorio de GitHub.
4. Configuración:
   - **Runtime:** Python 3
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `gunicorn app:app --bind 0.0.0.0:$PORT --workers 1 --threads 2 --timeout 60`
5. Toca **Create Web Service**.
6. Render te dará un enlace HTTPS, por ejemplo:
   `https://mi-bot-animalitos.onrender.com`
7. Tu API quedará lista en:
   `https://mi-bot-animalitos.onrender.com/api/sorteos`

## Siguiente paso
Cuando tengas ese enlace HTTPS, pásamelo y lo conecto directamente a tu `index.html` de `wwwrapronosticos.netlify.app` para que los sorteos se actualicen solos.
