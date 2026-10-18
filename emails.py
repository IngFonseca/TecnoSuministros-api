import html
import logging
import os
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import requests

log = logging.getLogger("tecno.email")
_e = html.escape  # escapa HTML en todo dato que viene de usuarios


def _provider() -> str:
    p = os.getenv("EMAIL_PROVIDER", "").strip().lower()
    if p:
        return p
    if os.getenv("BREVO_API_KEY"):
        return "brevo"
    if os.getenv("EMAIL_USER") and os.getenv("EMAIL_PASSWORD"):
        return "smtp"
    return ""


def is_configured() -> bool:
    return bool(_provider())


def _remitente() -> tuple[str, str]:
    nombre = os.getenv("EMAIL_FROM_NAME", "TecnoSuministros S.A.S.").strip()
    correo = (os.getenv("EMAIL_FROM") or os.getenv("EMAIL_USER") or "").strip()
    return nombre, correo


def _send_brevo(to: str, subject: str, html_body: str) -> bool:
    key = os.getenv("BREVO_API_KEY", "").strip()
    nombre, correo = _remitente()
    if not key or not correo:
        log.error("Brevo: faltan BREVO_API_KEY o EMAIL_FROM.")
        return False
    r = requests.post(
        "https://api.brevo.com/v3/smtp/email",
        headers={"api-key": key, "accept": "application/json",
                 "content-type": "application/json"},
        json={"sender": {"name": nombre, "email": correo},
              "to": [{"email": to}],
              "subject": subject,
              "htmlContent": html_body},
        timeout=20,
    )
    if r.status_code not in (200, 201, 202):
        log.error("Brevo respondió %s: %s", r.status_code, r.text[:300])
        return False
    return True


def _send_smtp(to: str, subject: str, html_body: str) -> bool:
    host = os.getenv("EMAIL_HOST", "smtp.gmail.com").strip()
    port = int(os.getenv("EMAIL_PORT", "587").strip())
    user = os.getenv("EMAIL_USER", "").strip()
    password = os.getenv("EMAIL_PASSWORD", "").replace(" ", "").strip()
    nombre, _ = _remitente()
    if not user or not password:
        log.error("SMTP: faltan EMAIL_USER o EMAIL_PASSWORD.")
        return False

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = f"{nombre} <{user}>"
    msg["To"] = to
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    if port == 465:
        server = smtplib.SMTP_SSL(host, port, timeout=20)
    else:
        server = smtplib.SMTP(host, port, timeout=20)
    with server:
        server.ehlo()
        if port != 465:
            server.starttls()
            server.ehlo()
        server.login(user, password)
        server.sendmail(user, [to], msg.as_string())
    return True


def send_email(to: str, subject: str, html_body: str) -> bool:
    """Envía un correo. Nunca lanza excepciones: devuelve True/False."""
    to = (to or "").strip()
    prov = _provider()
    if not to or not prov:
        return False
    try:
        if prov == "brevo":
            return _send_brevo(to, subject, html_body)
        if prov == "smtp":
            return _send_smtp(to, subject, html_body)
        log.error("EMAIL_PROVIDER desconocido: %s", prov)
        return False
    except Exception as exc:
        log.error("No se pudo enviar correo a %s: %s: %s", to, type(exc).__name__, exc)
        return False


# ── Plantillas ───────────────────────────────────────────────────────────────

def _base_html(titulo: str, contenido: str) -> str:
    return f"""
    <html><body style="font-family:Arial,sans-serif;background:#f4f6f9;margin:0;padding:20px;">
    <div style="max-width:600px;margin:auto;background:#ffffff;border-radius:8px;
                box-shadow:0 2px 8px rgba(0,0,0,0.1);overflow:hidden;">
      <div style="background:#1a3a5c;padding:24px;text-align:center;">
        <h1 style="color:#ffffff;margin:0;font-size:22px;">TecnoSuministros S.A.S.</h1>
        <p style="color:#a8c4e0;margin:4px 0 0;">Sistema de Gestión Empresarial</p>
      </div>
      <div style="padding:32px;">
        <h2 style="color:#1a3a5c;border-bottom:2px solid #e8f0fe;padding-bottom:12px;">{titulo}</h2>
        {contenido}
      </div>
      <div style="background:#f0f4f8;padding:16px;text-align:center;">
        <p style="color:#666;font-size:12px;margin:0;">
          Este correo fue generado automáticamente por TecnoSuministros S.A.S.<br>
          Por favor no responder a este mensaje.
        </p>
      </div>
    </div>
    </body></html>
    """


def send_welcome_email(nombre: str, usuario: str, correo: str, rol: str) -> bool:
    rol_label = rol.capitalize() if rol else "Sin asignar"
    contenido = f"""
    <p style="color:#333;font-size:16px;">Hola, <strong>{_e(nombre)}</strong> 👋</p>
    <p style="color:#555;">Tu cuenta en TecnoSuministros S.A.S. ha sido creada exitosamente.
       A continuación tus datos de acceso:</p>
    <table style="width:100%;border-collapse:collapse;margin:20px 0;">
      <tr style="background:#e8f0fe;">
        <td style="padding:10px;font-weight:bold;color:#1a3a5c;width:40%;">Usuario</td>
        <td style="padding:10px;color:#333;">{_e(usuario)}</td>
      </tr>
      <tr>
        <td style="padding:10px;font-weight:bold;color:#1a3a5c;">Correo</td>
        <td style="padding:10px;color:#333;">{_e(correo)}</td>
      </tr>
      <tr style="background:#e8f0fe;">
        <td style="padding:10px;font-weight:bold;color:#1a3a5c;">Rol asignado</td>
        <td style="padding:10px;color:#333;">{_e(rol_label)}</td>
      </tr>
    </table>
    <p style="color:#555;">Bienvenido al equipo. 🎉</p>
    """
    return send_email(correo, "Bienvenido a TecnoSuministros S.A.S.",
                      _base_html("¡Bienvenido al sistema!", contenido))


def send_new_user_notification_to_manager(manager_email: str, manager_nombre: str,
                                          nuevo_nombre: str, nuevo_usuario: str,
                                          nuevo_correo: str) -> bool:
    contenido = f"""
    <p style="color:#333;font-size:16px;">Hola, <strong>{_e(manager_nombre)}</strong></p>
    <p style="color:#555;">Se registró un nuevo usuario que requiere un rol para poder acceder:</p>
    <table style="width:100%;border-collapse:collapse;margin:20px 0;">
      <tr style="background:#fff3cd;">
        <td style="padding:10px;font-weight:bold;color:#856404;width:40%;">Nombre completo</td>
        <td style="padding:10px;color:#333;">{_e(nuevo_nombre)}</td>
      </tr>
      <tr>
        <td style="padding:10px;font-weight:bold;color:#1a3a5c;">Usuario</td>
        <td style="padding:10px;color:#333;">{_e(nuevo_usuario)}</td>
      </tr>
      <tr style="background:#fff3cd;">
        <td style="padding:10px;font-weight:bold;color:#856404;">Correo</td>
        <td style="padding:10px;color:#333;">{_e(nuevo_correo)}</td>
      </tr>
    </table>
    <p style="color:#555;">Ingresa al módulo de <strong>Trabajadores</strong> y asígnale el rol correspondiente.</p>
    """
    return send_email(manager_email, "⚠️ Nuevo usuario requiere asignación de rol",
                      _base_html("Nuevo usuario registrado – acción requerida", contenido))


def send_low_stock_alert(proveedor_email: str, proveedor_nombre: str, productos: list) -> bool:
    filas = "".join(
        f"""<tr style="{'background:#f8f9fa' if i % 2 == 0 else ''}">
            <td style="padding:8px;border:1px solid #dee2e6;">{_e(str(p['codigo']))}</td>
            <td style="padding:8px;border:1px solid #dee2e6;">{_e(str(p['nombre']))}</td>
            <td style="padding:8px;border:1px solid #dee2e6;color:#dc3545;font-weight:bold;">{int(p['cantidad'])}</td>
        </tr>"""
        for i, p in enumerate(productos)
    )
    contenido = f"""
    <p style="color:#333;">Estimado(a) <strong>{_e(proveedor_nombre)}</strong>,</p>
    <p style="color:#555;">Los siguientes productos están con
       <strong style="color:#dc3545;">stock crítico (≤ 5 unidades)</strong> y
       requerimos reabastecimiento:</p>
    <table style="width:100%;border-collapse:collapse;margin:20px 0;">
      <thead><tr style="background:#1a3a5c;color:white;">
        <th style="padding:10px;text-align:left;">Código</th>
        <th style="padding:10px;text-align:left;">Producto</th>
        <th style="padding:10px;text-align:left;">Stock actual</th>
      </tr></thead>
      <tbody>{filas}</tbody>
    </table>
    <p style="color:#555;">Por favor comuníquese con nosotros para coordinar el pedido. Gracias.</p>
    """
    return send_email(proveedor_email, "🚨 Alerta de stock bajo – TecnoSuministros S.A.S.",
                      _base_html("🚨 Alerta de Stock Bajo – Reabastecimiento Requerido", contenido))