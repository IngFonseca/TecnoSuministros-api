# TecnoSuministros API

API REST del sistema de gestión de inventario y ventas de **TecnoSuministros S.A.S.**
Es el servidor al que se conecta la aplicación de escritorio (Tkinter): es el único
componente que accede a la base de datos MySQL y el único que conoce las credenciales.

```
App de escritorio ──HTTPS + token──► API (FastAPI) ──► MySQL
```

## Características

- Autenticación con contraseñas cifradas (bcrypt) y sesiones con token JWT
- Cuatro roles con permisos verificados en el servidor: gerente, administrador, vendedor y bodega
- Gestión de productos, categorías, proveedores y usuarios
- Entradas y salidas de stock con historial
- Ventas en una sola transacción: el precio, el descuento por volumen (5 % si supera 10 unidades) y el IVA (19 %) los calcula el servidor
- Protección contra ventas simultáneas sobre el mismo stock
- Bloqueo temporal tras 5 intentos fallidos de inicio de sesión
- Registro de actividad de los usuarios
- Correos automáticos (bienvenida, nuevo usuario, alerta de stock bajo)

## Tecnologías

Python 3.12 · FastAPI · Uvicorn · MySQL (mysql-connector-python) · bcrypt · PyJWT

## Archivos

| Archivo | Función |
|---|---|
| `main.py` | Endpoints y reglas de negocio |
| `security.py` | Contraseñas, tokens, roles y límite de intentos |
| `database.py` | Pool de conexiones y transacciones |
| `emails.py` | Envío de correos |
| `setup_db.py` | Crea las tablas y el gerente inicial (se ejecuta una sola vez) |

## Variables de entorno

Las credenciales **no** están en el repositorio. Se configuran como variables de entorno
(en un archivo `.env` local o en el panel del servicio de despliegue):

| Variable | Descripción |
|---|---|
| `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | Conexión a MySQL |
| `JWT_SECRET` | Clave para firmar los tokens (larga y aleatoria) |
| `EMAIL_PROVIDER` | `smtp` o `brevo` (opcional) |
| `EMAIL_FROM`, `EMAIL_FROM_NAME`, `BREVO_API_KEY` | Correo por Brevo (opcional) |
| `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_USER`, `EMAIL_PASSWORD` | Correo por SMTP (opcional) |
| `ENABLE_DOCS` | `1` activa `/docs` (solo en desarrollo) |

## Ejecutar en local

```bash
pip install -r requirements.txt
python setup_db.py          # una sola vez: crea tablas y el gerente
uvicorn main:app --reload
```

Con `ENABLE_DOCS=1`, la documentación interactiva queda en `http://127.0.0.1:8000/docs`.

## Despliegue

Pensada para un servicio web de Python:

- **Build:** `pip install -r requirements.txt`
- **Start:** `uvicorn main:app --host 0.0.0.0 --port $PORT`

Comprobación de estado: `GET /health`

## Autor

Juan Fernando Fonseca Martínez
