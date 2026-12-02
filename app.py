from flask import (
    Flask, render_template_string, request, jsonify,
    session, redirect, url_for, send_from_directory, Response
)
from datetime import datetime, timedelta
from functools import wraps
from email.message import EmailMessage
from PIL import Image, ImageDraw, ImageFont
import requests
import smtplib
import qrcode
import base64
import csv
import io
import os

app = Flask(__name__)
app.secret_key = "cambia_esta_clave_secreta_por_una_larga"

# ================= CONFIGURACIÓN =================
EMPRESA = "Banco Alba"

# Credenciales del Panel de Administrador
ADMIN_USER = "admin"
ADMIN_PASS = "admin123"

# Telegram
TELEGRAM_TOKEN = "9015101630:AAFgKTZjC-YR7asZuLShCev4sabrbnk32Wk"
TELEGRAM_CHAT_ID = "5383908792"

# Correo (Gmail con Contraseña de Aplicación)
SMTP_SERVER = "smtp.gmail.com"
SMTP_PORT = 465
SMTP_EMAIL = "josuesifuentesval@gmail.com"
SMTP_PASSWORD = "negyovtuxesnqgzz"

# Matriz de accesos (compatible con tus QRs actuales y roles adicionales)
MATRIZ_ACCESOS = {
    "Recepcion": ["Admin", "Recepcion", "Gerente", "Cajero", "Auditor Externo", "Visitante"],
    "Sala de Datos": ["Admin"]
}
ROLES_DISPONIBLES = ["Admin", "Recepcion", "Gerente", "Cajero", "Auditor Externo", "Visitante"]

# Archivos y carpetas
ARCHIVO_BITACORA = "bitacora_accesos.csv"
CARPETA_EVIDENCIAS = "evidencias"
CARPETA_QRS = "qrs_generados"
MAX_INTENTOS_ALERTA = 3

os.makedirs(CARPETA_EVIDENCIAS, exist_ok=True)
os.makedirs(CARPETA_QRS, exist_ok=True)

if not os.path.exists(ARCHIVO_BITACORA):
    with open(ARCHIVO_BITACORA, "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow([
            "Fecha y Hora", "ID", "Persona", "Rol", "Zona", "Resultado", "Detalle", "Evidencia"
        ])

# Contador en memoria: clave = "uid|persona|zona" -> int
intentos_fallidos = {}


# ================= FUNCIONES AUXILIARES =================
def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not session.get("admin_logged"):
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return wrapper


def enviar_alerta_telegram(uid, persona, rol, zona, fecha, detalle, intentos, ruta_foto=None):
    mensaje = (
        f"🚨 <b>ALERTA DE SEGURIDAD — {EMPRESA}</b> 🚨\n\n"
        f"⛔ <b>Múltiples intentos de acceso denegado ({intentos}/{MAX_INTENTOS_ALERTA})</b>\n"
        f"🆔 <b>ID:</b> {uid}\n"
        f"👤 <b>Persona:</b> {persona}\n"
        f"🏷️ <b>Rol:</b> {rol}\n"
        f"📍 <b>Zona intentada:</b> {zona}\n"
        f"⚠️ <b>Motivo:</b> {detalle}\n"
        f"🕒 <b>Fecha y hora:</b> {fecha}"
    )

    try:
        if ruta_foto and os.path.exists(ruta_foto):
            url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendPhoto"
            with open(ruta_foto, "rb") as foto:
                requests.post(
                    url,
                    data={"chat_id": TELEGRAM_CHAT_ID, "caption": mensaje, "parse_mode": "HTML"},
                    files={"photo": foto},
                    timeout=10
                )
        else:
            url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
            requests.post(
                url,
                json={"chat_id": TELEGRAM_CHAT_ID, "text": mensaje, "parse_mode": "HTML"},
                timeout=10
            )
    except Exception as e:
        print(f"Error enviando alerta a Telegram: {e}")


def guardar_evidencia(foto_b64, uid):
    if not foto_b64 or "," not in foto_b64:
        return ""
    try:
        datos = base64.b64decode(foto_b64.split(",", 1)[1])
        uid_limpio = "".join(c for c in uid if c.isalnum() or c in ("-", "_")) or "NA"
        nombre = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uid_limpio}.jpg"
        ruta = os.path.join(CARPETA_EVIDENCIAS, nombre)
        with open(ruta, "wb") as f:
            f.write(datos)
        return nombre
    except Exception as e:
        print(f"Error guardando evidencia: {e}")
        return ""


def generar_imagen_qr(uid, nombre, rol, expiracion):
    contenido_qr = f"{uid}|{nombre}|{rol}|{expiracion}"
    qr_img = qrcode.make(contenido_qr).convert("RGB")
    w, h = qr_img.size

    lienzo = Image.new("RGB", (w, h + 70), "white")
    lienzo.paste(qr_img, (0, 0))
    draw = ImageDraw.Draw(lienzo)

    try:
        font_main = ImageFont.truetype("arial.ttf", 16)
        font_sub = ImageFont.truetype("arial.ttf", 13)
    except OSError:
        font_main = ImageFont.load_default()
        font_sub = ImageFont.load_default()

    linea1 = f"{uid} | {nombre} ({rol})"
    linea2 = f"Vigencia: {expiracion}"

    b1 = draw.textbbox((0, 0), linea1, font=font_main)
    draw.text(((w - (b1[2] - b1[0])) / 2, h + 8), linea1, fill="black", font=font_main)

    b2 = draw.textbbox((0, 0), linea2, font=font_sub)
    draw.text(((w - (b2[2] - b2[0])) / 2, h + 34), linea2, fill="#333333", font=font_sub)

    nombre_archivo = f"{uid}_{nombre.replace(' ', '_')}_{datetime.now().strftime('%H%M%S')}.png"
    ruta = os.path.join(CARPETA_QRS, nombre_archivo)
    lienzo.save(ruta)
    return nombre_archivo, ruta


def enviar_correo_qr(destinatario, nombre, rol, expiracion, ruta_imagen):
    msg = EmailMessage()
    msg["Subject"] = f"Pase de Acceso QR — {EMPRESA}"
    msg["From"] = SMTP_EMAIL
    msg["To"] = destinatario
    msg.set_content(
        f"Hola {nombre},\n\n"
        f"Se ha generado tu pase de acceso QR para {EMPRESA}.\n"
        f"Rol asignado: {rol}\n"
        f"Vigencia: {expiracion}\n\n"
        f"Presenta el código QR adjunto en el lector de entrada.\n"
    )

    with open(ruta_imagen, "rb") as f:
        msg.add_attachment(
            f.read(),
            maintype="image",
            subtype="png",
            filename=os.path.basename(ruta_imagen)
        )

    try:
        with smtplib.SMTP_SSL(SMTP_SERVER, SMTP_PORT, timeout=10) as smtp:
            smtp.login(SMTP_EMAIL, SMTP_PASSWORD)
            smtp.send_message(msg)
        return True, f"QR enviado correctamente a {destinatario}."
    except Exception as e:
        return False, f"QR generado, pero falló el envío de correo: {e}"


# ================= PLANTILLAS HTML =================
CSS_COMUN = """
<style>
    * { box-sizing: border-box; }
    body { font-family: -apple-system, BlinkMacSystemFont, sans-serif; background: #0E1117; color: #FAFAFA; margin: 0; padding: 0; }
    nav { background: #161B22; border-bottom: 1px solid #30363D; padding: 14px 24px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; }
    .brand { font-weight: 700; font-size: 16px; color: #FAFAFA; }
    .nav-links a { color: #9CA3AF; text-decoration: none; margin-left: 18px; font-size: 14px; transition: color 0.2s; }
    .nav-links a:hover, .nav-links a.active { color: #FAFAFA; font-weight: 600; }
    .container { max-width: 1050px; margin: 28px auto; padding: 0 20px; }
    .card { background: #161B22; border: 1px solid #30363D; border-radius: 12px; padding: 24px; margin-bottom: 24px; }
    h2, h3 { margin-top: 0; }
    input, select, button { font-family: inherit; font-size: 14px; border-radius: 8px; }
    input, select { padding: 10px 12px; background: #0E1117; color: #FAFAFA; border: 1px solid #30363D; width: 100%; }
    button, .btn { padding: 10px 16px; background: #2563EB; color: white; border: none; cursor: pointer; font-weight: 600; text-decoration: none; display: inline-block; border-radius: 8px; }
    button:hover, .btn:hover { background: #1D4ED8; }
    .btn-sec { background: #1F2937; border: 1px solid #374151; }
    .btn-sec:hover { background: #374151; }
    .grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 20px; }
    label { display: block; font-size: 13px; color: #9CA3AF; margin-bottom: 6px; margin-top: 12px; }
    table { width: 100%; border-collapse: collapse; margin-top: 15px; font-size: 14px; }
    th, td { padding: 11px 12px; text-align: left; border-bottom: 1px solid #30363D; }
    th { background: #1F2937; color: #9CA3AF; font-size: 12px; text-transform: uppercase; }
    .PERMITIDO { color: #22C55E; font-weight: 700; }
    .DENEGADO { color: #EF4444; font-weight: 700; }
    .msg-ok { background: #14532D; border: 1px solid #22C55E; color: #DCFCE7; padding: 12px; border-radius: 8px; margin-bottom: 16px; }
    .msg-err { background: #7F1D1D; border: 1px solid #EF4444; color: #FEE2E2; padding: 12px; border-radius: 8px; margin-bottom: 16px; }
</style>
"""

NAV_HTML = """
<nav>
    <div class="brand">{{ empresa }} · Control de Acceso</div>
    <div class="nav-links">
        <a href="/" class="{{ 'active' if tab == 'escaner' else '' }}">Escáner QR</a>
        <a href="/bitacora" class="{{ 'active' if tab == 'bitacora' else '' }}">Bitácora</a>
        <a href="/admin" class="{{ 'active' if tab == 'admin' else '' }}">Panel Admin</a>
        {% if session.get('admin_logged') %}
            <a href="/logout" style="color:#F87171;">Cerrar sesión</a>
        {% endif %}
    </div>
</nav>
"""

HTML_ESCANER = f"""
<!DOCTYPE html>
<html lang="es">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Escáner QR - {{{{ empresa }}}}</title>
    <script src="https://unpkg.com/html5-qrcode"></script>
    {CSS_COMUN}
    <style>
        .scan-box {{ max-width: 440px; margin: 0 auto; text-align: center; }}
        #reader {{ width: 100%; border-radius: 12px; overflow: hidden; margin-top: 15px; }}
        #resultado {{ margin-top: 20px; padding: 20px; border-radius: 12px; font-size: 18px; font-weight: bold; display: none; }}
        .permitido {{ background: #14532D; border: 2px solid #22C55E; color: #DCFCE7; }}
        .denegado {{ background: #7F1D1D; border: 2px solid #EF4444; color: #FEE2E2; }}
        .timer {{ font-size: 12px; opacity: 0.85; margin-top: 10px; font-weight: normal; }}
    </style>
</head>
<body>
    {NAV_HTML}
    <div class="container">
        <div class="card scan-box">
            <h2>Escáner de Acceso</h2>
            <label for="zona" style="text-align:left;">Zona del lector</label>
            <select id="zona">
                {{% for z in zonas %}}
                <option value="{{{{ z }}}}">{{{{ z }}}}</option>
                {{% endfor %}}
            </select>
            <div id="reader"></div>
            <div id="resultado"></div>
        </div>
    </div>

    <script>
        const TIEMPO_MENSAJE_SEG = 7;
        let bloqueado = false;

        function capturarFoto() {{
            const video = document.querySelector("#reader video");
            if (!video || video.videoWidth === 0) return "";
            const canvas = document.createElement("canvas");
            canvas.width = video.videoWidth;
            canvas.height = video.videoHeight;
            canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);
            return canvas.toDataURL("image/jpeg", 0.75);
        }}

        function onScanSuccess(decodedText) {{
            if (bloqueado) return;
            bloqueado = true;

            const zona = document.getElementById("zona").value;
            const foto = capturarFoto();

            fetch("/validar", {{
                method: "POST",
                headers: {{ "Content-Type": "application/json" }},
                body: JSON.stringify({{ qr: decodedText, zona: zona, foto: foto }})
            }})
            .then(res => res.json())
            .then(data => {{
                const div = document.getElementById("resultado");
                div.style.display = "block";
                div.className = data.acceso ? "permitido" : "denegado";

                let restante = TIEMPO_MENSAJE_SEG;
                const renderMsg = () => {{
                    div.innerHTML = `
                        ${{data.acceso ? "✅ ACCESO PERMITIDO" : "⛔ ACCESO DENEGADO"}}<br>
                        <span style="font-size:15px; font-weight:normal;">${{data.persona}} (${{data.rol}})</span><br>
                        <span style="font-size:13px; font-weight:normal; opacity:0.9;">${{data.detalle}}</span>
                        <div class="timer">Listo para el siguiente escaneo en ${{restante}}s...</div>
                    `;
                }};
                renderMsg();

                const intervalo = setInterval(() => {{
                    restante--;
                    if (restante <= 0) {{
                        clearInterval(intervalo);
                        div.style.display = "none";
                        bloqueado = false;
                    }} else {{
                        renderMsg();
                    }}
                }}, 1000);
            }})
            .catch(() => {{
                setTimeout(() => {{ bloqueado = false; }}, 3000);
            }});
        }}

        const scanner = new Html5QrcodeScanner("reader", {{ fps: 10, qrbox: 250 }});
        scanner.render(onScanSuccess);
    </script>
</body>
</html>
"""

HTML_BITACORA = f"""
<!DOCTYPE html>
<html lang="es">
<head>
    <meta charset="UTF-8">
    <meta http-equiv="refresh" content="5">
    <title>Bitácora - {{{{ empresa }}}}</title>
    {CSS_COMUN}
</head>
<body>
    {NAV_HTML}
    <div class="container">
        <div class="card">
            <h2>Bitácora de Accesos en Vivo</h2>
            <div style="overflow-x:auto;">
                <table>
                    <thead>
                        <tr>
                            <th>Fecha y Hora</th><th>ID</th><th>Persona</th><th>Rol</th>
                            <th>Zona</th><th>Resultado</th><th>Detalle</th><th>Evidencia</th>
                        </tr>
                    </thead>
                    <tbody>
                        {{% for fila in registros %}}
                        <tr>
                            <td>{{{{ fila[0] }}}}</td>
                            <td>{{{{ fila[1] }}}}</td>
                            <td>{{{{ fila[2] }}}}</td>
                            <td>{{{{ fila[3] }}}}</td>
                            <td>{{{{ fila[4] }}}}</td>
                            <td class="{{{{ fila[5] }}}}">{{{{ fila[5] }}}}</td>
                            <td>{{{{ fila[6] }}}}</td>
                            <td>
                                {{% if fila[7] %}}
                                    <a href="/evidencias/{{{{ fila[7] }}}}" target="_blank" style="color:#60A5FA;">Ver foto</a>
                                {{% else %}}
                                    —
                                {{% endif %}}
                            </td>
                        </tr>
                        {{% endfor %}}
                    </tbody>
                </table>
            </div>
        </div>
    </div>
</body>
</html>
"""

HTML_LOGIN = f"""
<!DOCTYPE html>
<html lang="es">
<head>
    <meta charset="UTF-8">
    <title>Acceso Admin - {{{{ empresa }}}}</title>
    {CSS_COMUN}
</head>
<body>
    {NAV_HTML}
    <div class="container" style="max-width:420px;">
        <div class="card">
            <h2>Acceso de Administrador</h2>
            {{% if error %}}<div class="msg-err">{{{{ error }}}}</div>{{% endif %}}
            <form method="POST">
                <label>Usuario</label>
                <input type="text" name="usuario" required autofocus>
                <label>Contraseña</label>
                <input type="password" name="password" required>
                <button type="submit" style="width:100%; margin-top:18px;">Ingresar</button>
            </form>
        </div>
    </div>
</body>
</html>
"""

HTML_ADMIN = f"""
<!DOCTYPE html>
<html lang="es">
<head>
    <meta charset="UTF-8">
    <title>Panel Admin - {{{{ empresa }}}}</title>
    {CSS_COMUN}
</head>
<body>
    {NAV_HTML}
    <div class="container">
        {{% if mensaje %}}<div class="{{{{ 'msg-ok' if ok else 'msg-err' }}}}">{{{{ mensaje }}}}</div>{{% endif %}}

        <div class="grid-2">
            <!-- GENERADOR DE QR -->
            <div class="card">
                <h3>Generar Código QR</h3>
                <form method="POST" action="/admin/crear_qr">
                    <label>ID de Usuario</label>
                    <input type="text" name="uid" placeholder="Ej. USR04 o VIS01" required>

                    <label>Nombre Completo</label>
                    <input type="text" name="nombre" placeholder="Ej. Ana López" required>

                    <label>Rol / Nivel de Acceso</label>
                    <select name="rol">
                        {{% for r in roles %}}
                        <option value="{{{{ r }}}}">{{{{ r }}}}</option>
                        {{% endfor %}}
                    </select>

                    <label>Duración del QR</label>
                    <select name="duracion" id="duracion" onchange="toggleFecha()">
                        <option value="permanente">Permanente</option>
                        <option value="1h">1 hora</option>
                        <option value="4h">4 horas</option>
                        <option value="8h">8 horas (Turno)</option>
                        <option value="24h">24 horas</option>
                        <option value="7d">7 días</option>
                        <option value="fecha">Fecha y hora exacta</option>
                    </select>

                    <div id="campo_fecha" style="display:none;">
                        <label>Válido hasta</label>
                        <input type="datetime-local" name="fecha_limite">
                    </div>

                    <label>Enviar por correo (opcional)</label>
                    <input type="email" name="correo" placeholder="destinatario@ejemplo.com">

                    <button type="submit" style="width:100%; margin-top:18px;">Generar QR y Enviar</button>
                </form>

                {{% if qr_generado %}}
                <div style="text-align:center; margin-top:20px; padding-top:16px; border-top:1px solid #30363D;">
                    <img src="/qrs/{{{{ qr_generado }}}}" style="max-width:240px; border-radius:8px; border:4px solid white;">
                    <div style="margin-top:12px;">
                        <a href="/qrs/{{{{ qr_generado }}}}" download class="btn btn-sec">Descargar PNG</a>
                    </div>
                </div>
                {{% endif %}}
            </div>

            <!-- DESCARGA DE BITÁCORA -->
            <div class="card">
                <h3>Exportar Bitácora por Fechas</h3>
                <p style="color:#9CA3AF; font-size:14px;">Descarga los registros en formato CSV compatibles con Excel.</p>

                <label>Accesos rápidos</label>
                <div style="display:flex; gap:10px; flex-wrap:wrap; margin-bottom:18px;">
                    <a href="/admin/descargar_bitacora?dias=1" class="btn btn-sec">Últimas 24 h</a>
                    <a href="/admin/descargar_bitacora?dias=7" class="btn btn-sec">Últimos 7 días</a>
                    <a href="/admin/descargar_bitacora?dias=30" class="btn btn-sec">Últimos 30 días</a>
                    <a href="/admin/descargar_bitacora" class="btn btn-sec">Todo el historial</a>
                </div>

                <form method="GET" action="/admin/descargar_bitacora">
                    <label>Fecha de inicio</label>
                    <input type="date" name="inicio" required>

                    <label>Fecha de fin</label>
                    <input type="date" name="fin" required>

                    <button type="submit" style="width:100%; margin-top:18px;">Descargar Intervalo (CSV)</button>
                </form>

                <hr style="border:0; border-top:1px solid #30363D; margin:24px 0;">
                <h4 style="margin:0 0 8px 0;">Matriz de Permisos Actual</h4>
                <ul style="color:#9CA3AF; font-size:13px; padding-left:18px; margin:0;">
                    {{% for zona, roles_z in matriz.items() %}}
                    <li><b>{{{{ zona }}}}:</b> {{{{ ", ".join(roles_z) }}}}</li>
                    {{% endfor %}}
                </ul>
            </div>
        </div>
    </div>

    <script>
        function toggleFecha() {{
            const val = document.getElementById("duracion").value;
            document.getElementById("campo_fecha").style.display = (val === "fecha") ? "block" : "none";
        }}
    </script>
</body>
</html>
"""


# ================= RUTAS =================
@app.route("/")
def index():
    return render_template_string(
        HTML_ESCANER, empresa=EMPRESA, zonas=list(MATRIZ_ACCESOS.keys()), tab="escaner"
    )


@app.route("/bitacora")
def bitacora():
    registros = []
    if os.path.exists(ARCHIVO_BITACORA):
        with open(ARCHIVO_BITACORA, "r", encoding="utf-8") as f:
            for fila in list(csv.reader(f))[1:]:
                registros.append(fila + [""] * (8 - len(fila)))
    registros.reverse()
    return render_template_string(
        HTML_BITACORA, empresa=EMPRESA, registros=registros, tab="bitacora"
    )


@app.route("/evidencias/<path:filename>")
def ver_evidencia(filename):
    return send_from_directory(CARPETA_EVIDENCIAS, filename)


@app.route("/qrs/<path:filename>")
@login_required
def ver_qr(filename):
    return send_from_directory(CARPETA_QRS, filename)


@app.route("/validar", methods=["POST"])
def validar():
    data = request.json or {}
    qr_texto = data.get("qr", "").strip()
    zona = data.get("zona", "").strip()
    foto_b64 = data.get("foto", "")

    partes = [p.strip() for p in qr_texto.split("|")]
    expiracion = "PERMANENTE"

    if len(partes) == 3:
        uid, persona, rol = partes
    elif len(partes) == 4:
        uid, persona, rol, expiracion = partes
    else:
        uid, persona, rol = "N/A", "QR Inválido", "Desconocido"

    ahora = datetime.now()
    fecha_str = ahora.strftime("%Y-%m-%d %H:%M:%S")
    qr_expirado = False

    if expiracion != "PERMANENTE":
        try:
            fecha_exp = datetime.strptime(expiracion, "%Y-%m-%d %H:%M")
            if ahora > fecha_exp:
                qr_expirado = True
        except ValueError:
            qr_expirado = True

    tiene_permiso = rol in MATRIZ_ACCESOS.get(zona, [])
    acceso = tiene_permiso and not qr_expirado
    resultado = "PERMITIDO" if acceso else "DENEGADO"

    evidencia = ""
    clave = f"{uid}|{persona}|{zona}"

    if acceso:
        detalle = "Acceso autorizado"
        intentos_fallidos.pop(clave, None)
    else:
        evidencia = guardar_evidencia(foto_b64, uid)
        ruta_foto = os.path.join(CARPETA_EVIDENCIAS, evidencia) if evidencia else None

        intentos_fallidos[clave] = intentos_fallidos.get(clave, 0) + 1
        num_intentos = intentos_fallidos[clave]

        motivo = "QR expirado" if qr_expirado else "Sin permiso en esta zona"
        detalle = f"{motivo} (Intento {num_intentos}/{MAX_INTENTOS_ALERTA})"

        if num_intentos >= MAX_INTENTOS_ALERTA:
            enviar_alerta_telegram(uid, persona, rol, zona, fecha_str, motivo, num_intentos, ruta_foto)
            detalle = f"{motivo} — ALERTA TELEGRAM ENVIADA ({num_intentos}/{MAX_INTENTOS_ALERTA})"
            intentos_fallidos[clave] = 0

    with open(ARCHIVO_BITACORA, "a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow([fecha_str, uid, persona, rol, zona, resultado, detalle, evidencia])

    return jsonify({
        "acceso": acceso,
        "persona": persona,
        "rol": rol,
        "resultado": resultado,
        "detalle": detalle
    })


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        if request.form.get("usuario") == ADMIN_USER and request.form.get("password") == ADMIN_PASS:
            session["admin_logged"] = True
            return redirect(url_for("admin"))
        error = "Usuario o contraseña incorrectos."
    return render_template_string(HTML_LOGIN, empresa=EMPRESA, error=error, tab="admin")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/admin")
@login_required
def admin():
    return render_template_string(
        HTML_ADMIN,
        empresa=EMPRESA,
        roles=ROLES_DISPONIBLES,
        matriz=MATRIZ_ACCESOS,
        tab="admin",
        mensaje=None,
        ok=True,
        qr_generado=None
    )


@app.route("/admin/crear_qr", methods=["POST"])
@login_required
def crear_qr():
    uid = request.form.get("uid", "").strip()
    nombre = request.form.get("nombre", "").strip()
    rol = request.form.get("rol", "Visitante").strip()
    duracion = request.form.get("duracion", "permanente")
    fecha_limite = request.form.get("fecha_limite", "").strip()
    correo = request.form.get("correo", "").strip()

    ahora = datetime.now()
    deltas = {
        "1h": timedelta(hours=1),
        "4h": timedelta(hours=4),
        "8h": timedelta(hours=8),
        "24h": timedelta(hours=24),
        "7d": timedelta(days=7),
    }

    if duracion in deltas:
        expiracion = (ahora + deltas[duracion]).strftime("%Y-%m-%d %H:%M")
    elif duracion == "fecha" and fecha_limite:
        expiracion = fecha_limite.replace("T", " ")
    else:
        expiracion = "PERMANENTE"

    archivo_qr, ruta_qr = generar_imagen_qr(uid, nombre, rol, expiracion)

    ok = True
    mensaje = f"QR generado para {nombre} (Vigencia: {expiracion})."

    if correo:
        ok, msg_correo = enviar_correo_qr(correo, nombre, rol, expiracion, ruta_qr)
        mensaje = msg_correo

    return render_template_string(
        HTML_ADMIN,
        empresa=EMPRESA,
        roles=ROLES_DISPONIBLES,
        matriz=MATRIZ_ACCESOS,
        tab="admin",
        mensaje=mensaje,
        ok=ok,
        qr_generado=archivo_qr
    )


@app.route("/admin/descargar_bitacora")
@login_required
def descargar_bitacora():
    inicio_str = request.args.get("inicio", "").strip()
    fin_str = request.args.get("fin", "").strip()
    dias = request.args.get("dias", "").strip()

    fecha_inicio = None
    fecha_fin = None

    if dias.isdigit():
        fecha_fin = datetime.now()
        fecha_inicio = fecha_fin - timedelta(days=int(dias))
    else:
        if inicio_str:
            fecha_inicio = datetime.strptime(inicio_str, "%Y-%m-%d")
        if fin_str:
            fecha_fin = datetime.strptime(fin_str, "%Y-%m-%d").replace(hour=23, minute=59, second=59)

    salida = io.StringIO()
    salida.write("\ufeff")  # BOM para que Excel respete acentos
    writer = csv.writer(salida)

    if os.path.exists(ARCHIVO_BITACORA):
        with open(ARCHIVO_BITACORA, "r", encoding="utf-8") as f:
            lector = list(csv.reader(f))
            if lector:
                writer.writerow(lector[0])
                for fila in lector[1:]:
                    if not fila:
                        continue
                    try:
                        f_reg = datetime.strptime(fila[0], "%Y-%m-%d %H:%M:%S")
                    except ValueError:
                        continue
                    if fecha_inicio and f_reg < fecha_inicio:
                        continue
                    if fecha_fin and f_reg > fecha_fin:
                        continue
                    writer.writerow(fila)

    nombre_csv = f"bitacora_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"
    return Response(
        salida.getvalue(),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename={nombre_csv}"}
    )


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)