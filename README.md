# TecnoSuministros API

API REST del sistema de gestión de inventario y ventas de TecnoSuministros S.A.S. Es el servidor al que se conecta la [aplicación de escritorio](https://github.com/IngFonseca/TecnoSuministrosS.A.S) (Tkinter): es el único componente que accede a la base de datos MySQL y el único que conoce las credenciales.

El servidor está construido con FastAPI y separa las responsabilidades en módulos: endpoints y reglas de negocio, seguridad, acceso a datos y notificaciones por correo.

## Descripción

TecnoSuministros S.A.S. es un sistema de gestión empresarial desarrollado para centralizar y facilitar las operaciones relacionadas con el inventario y las ventas.

Esta API expone todas las operaciones del sistema: autenticación, usuarios, productos, categorías, proveedores, movimientos de stock, ventas, métricas del dashboard y registro de actividad. La aplicación de escritorio no accede nunca a la base de datos: envía peticiones HTTPS a la API con un token de sesión, y la API decide si el usuario tiene permiso para realizar cada acción.

```text
App de escritorio ──HTTPS + token──► API (FastAPI) ──► MySQL
```

Las reglas de negocio más importantes (precios, descuentos, IVA, stock y permisos por rol) se aplican en el servidor, por lo que no pueden ser alteradas desde la aplicación.

## Características

- Autenticación con contraseñas cifradas (bcrypt) y sesiones con token JWT
- Cuatro roles con permisos verificados en el servidor: gerente, administrador, vendedor y bodega
- Gestión de productos, categorías, proveedores y usuarios
- Entradas y salidas de stock con historial
- Ventas en una sola transacción: el precio, el descuento por volumen (5 % si supera 10 unidades) y el IVA (19 %) los calcula el servidor
- Protección contra ventas simultáneas sobre el mismo stock
- Bloqueo temporal tras 5 intentos fallidos de inicio de sesión
- Registro de actividad de los usuarios
- Validación automática de los datos de entrada
- Correos automáticos (bienvenida, nuevo usuario, alerta de stock bajo)
- Endpoint de estado (`/health`) para monitoreo y despliegue

## Arquitectura

La API se organiza en cuatro módulos con responsabilidades separadas.

### Endpoints y reglas de negocio (`main.py`)

Define las rutas de la API, valida los datos de entrada y aplica las reglas de negocio: cálculo de ventas, validación de stock, generación de códigos de producto y control de permisos.

### Seguridad (`security.py`)

Gestiona el cifrado y la verificación de contraseñas, la creación de tokens, la identificación del usuario en cada petición, los roles permitidos por endpoint y el límite de intentos fallidos de login.

### Acceso a datos (`database.py`)

Administra el pool de conexiones a MySQL y las transacciones. Una transacción garantiza que, si falla cualquier paso de una operación, se deshace todo.

### Notificaciones (`emails.py`)

Envía los correos automáticos mediante SMTP (por ejemplo, Gmail) o mediante la API HTTPS de Brevo. Si el correo no está configurado, los correos se omiten y el resto del sistema funciona normalmente.

## Roles y Permisos

El sistema cuenta con cuatro roles. La API verifica el rol del usuario en cada petición consultando la base de datos, por lo que un cambio de rol o la eliminación de una cuenta se aplican de inmediato.

| Módulo | Gerente | Administrador | Vendedor | Bodega |
|---|:---:|:---:|:---:|:---:|
| Dashboard | ✅ | ✅ | ✅ | ✅ |
| Inventario | ✅ | ✅ | ❌ | ✅ |
| Ventas | ✅ | ✅ | ✅ | ❌ |
| Proveedores | ✅ | ✅ | ❌ | ❌ |
| Reportes PDF | ✅ | ✅ | ❌ | ❌ |
| Trabajadores | ✅ | ✅ | ❌ | ❌ |
| Asignar roles | ✅ | ❌ | ❌ | ❌ |

Un usuario sin rol asignado no puede iniciar sesión.

## Reglas de Negocio

### Ventas

- El cliente solo envía qué producto y cuántas unidades se venden. El precio se toma siempre de la base de datos.
- Se valida la disponibilidad de stock antes de registrar la venta.
- Se aplica un descuento automático del 5 % cuando la venta supera las 10 unidades totales.
- Se aplica un IVA del 19 % sobre el subtotal después del descuento.
- La venta, el descuento de stock y los movimientos se registran en una sola transacción: si algo falla, no se guarda nada.
- Los productos de una venta se bloquean durante el proceso, de modo que dos ventas simultáneas no pueden vender el mismo stock.

### Inventario

- Los códigos de producto se generan automáticamente (`PRD0001`, `PRD0002`...).
- Al crear un producto con existencias se registra un movimiento de entrada con el motivo "Stock inicial".
- Las entradas y salidas de productos quedan registradas con el producto, la cantidad, el motivo y el usuario responsable.
- No se puede registrar una salida mayor al stock disponible.
- Cuando una venta deja el stock de un producto en 5 unidades o menos, se envía una alerta al proveedor correspondiente, agrupando los productos por proveedor.

### Usuarios

- El registro público crea cuentas sin rol, y se avisa a los gerentes.
- Solo el gerente puede asignar o modificar roles.
- No se puede quitar el rol al único gerente del sistema.
- Un usuario no puede eliminar su propia cuenta.
- Solo un gerente puede eliminar a otro gerente.
- Las contraseñas tienen entre 6 caracteres y 72 bytes, y se almacenan con bcrypt.
- Las actividades realizadas por los usuarios quedan registradas en el sistema.

## Tecnologías

- Lenguaje: Python 3.12
- Framework web: FastAPI
- Servidor: Uvicorn
- Base de datos: MySQL
- Conector de base de datos: mysql-connector-python
- Seguridad de contraseñas: bcrypt
- Tokens de sesión: PyJWT
- Variables de entorno: python-dotenv
- Correo: smtplib (SMTP) y requests (API de Brevo)

## Requisitos

- Python >= 3.10 (se recomienda 3.12)
- pip
- Una base de datos MySQL, local o en la nube (por ejemplo, Aiven)
- Para los correos (opcional): una cuenta de Gmail con contraseña de aplicación, o una cuenta de Brevo

## Instalación

Clona el repositorio:

```bash
git clone https://github.com/IngFonseca/tecnosuministros-api.git
cd tecnosuministros-api
```

Crea y activa un entorno virtual:

En Windows:

```bash
python -m venv .venv
.venv\Scripts\activate
```

En Linux / macOS:

```bash
python -m venv .venv
source .venv/bin/activate
```

Instala las dependencias:

```bash
pip install -r requirements.txt
```

Crea un archivo `.env` en la raíz del proyecto con las credenciales de tu base de datos:

```
DB_HOST=localhost
DB_PORT=3306
DB_NAME=tecnosuministros
DB_USER=root
DB_PASSWORD=TU_PASSWORD

JWT_SECRET=UNA_CLAVE_LARGA_Y_ALEATORIA
ENABLE_DOCS=1
```

Para generar una clave segura:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Si usas MySQL local sin SSL, agrega también `DB_SSL=false`.

**Importante:** el archivo `.env` contiene información sensible y no debe subirse a GitHub. Está incluido en `.gitignore`.

Inicializa la base de datos (una sola vez):

```bash
python setup_db.py
```

Este proceso crea las tablas, las categorías iniciales y la cuenta del gerente. Te pedirá el nombre, correo, usuario y una contraseña de al menos 8 caracteres. Es seguro volver a ejecutarlo: no borra datos.

Inicia la API:

```bash
uvicorn main:app --reload
```

Con `ENABLE_DOCS=1`, la documentación interactiva queda disponible en `http://127.0.0.1:8000/docs`.

## Variables de entorno

Las credenciales no están en el repositorio. Se configuran como variables de entorno, en un archivo `.env` local o en el panel del servicio de despliegue.

| Variable | Descripción |
|---|---|
| `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | Conexión a MySQL |
| `DB_SSL` | `false` desactiva SSL (solo para MySQL local). Por defecto está activado |
| `DB_TIMEZONE` | Zona horaria de la base de datos. Por defecto `-05:00` (hora de Colombia) |
| `DB_POOL_SIZE` | Conexiones simultáneas del pool. Por defecto `5` |
| `JWT_SECRET` | Clave para firmar los tokens (larga y aleatoria) |
| `TOKEN_HORAS` | Duración de la sesión en horas. Por defecto `8` |
| `ENABLE_DOCS` | `1` activa `/docs` (solo en desarrollo) |
| `EMAIL_PROVIDER` | `smtp` o `brevo` (opcional) |
| `EMAIL_FROM`, `EMAIL_FROM_NAME`, `BREVO_API_KEY` | Correo por Brevo (opcional) |
| `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_USER`, `EMAIL_PASSWORD` | Correo por SMTP (opcional) |

## Uso

Todos los endpoints, excepto los marcados como públicos, requieren el encabezado `Authorization: Bearer <token>`. El token se obtiene al iniciar sesión.

### Autenticación y estado

| Método y ruta | Descripción | Acceso |
|---|---|---|
| `GET /health` | Estado del servidor | Público |
| `POST /auth/login` | Inicia sesión y devuelve el token | Público |
| `POST /auth/registro` | Registra una cuenta nueva sin rol | Público |

### Usuarios

| Método y ruta | Descripción | Roles |
|---|---|---|
| `GET /usuarios` | Lista los usuarios | Gerente, administrador |
| `POST /usuarios` | Crea un usuario (solo el gerente asigna rol) | Gerente, administrador |
| `PUT /usuarios/{id}/rol` | Asigna o modifica un rol | Gerente |
| `DELETE /usuarios/{id}` | Elimina un usuario | Gerente, administrador |

### Inventario

| Método y ruta | Descripción | Roles |
|---|---|---|
| `GET /categorias` | Lista las categorías | Todos |
| `POST /categorias` | Crea una categoría | Gerente, administrador, bodega |
| `GET /productos` | Lista productos (filtros `buscar` y `categoria`) | Gerente, administrador, bodega |
| `GET /productos/{id}` | Consulta un producto | Gerente, administrador, bodega |
| `POST /productos` | Crea un producto | Gerente, administrador, bodega |
| `PUT /productos/{id}` | Actualiza un producto | Gerente, administrador, bodega |
| `DELETE /productos/{id}` | Elimina un producto | Gerente, administrador, bodega |
| `POST /productos/{id}/movimientos` | Registra una entrada o salida de stock | Gerente, administrador, bodega |
| `GET /movimientos` | Historial de movimientos | Gerente, administrador, bodega |

### Proveedores

| Método y ruta | Descripción | Roles |
|---|---|---|
| `GET /proveedores` | Lista los proveedores | Gerente, administrador, bodega |
| `GET /proveedores/{id}` | Consulta un proveedor | Gerente, administrador, bodega |
| `POST /proveedores` | Crea un proveedor | Gerente, administrador |
| `PUT /proveedores/{id}` | Actualiza un proveedor | Gerente, administrador |
| `DELETE /proveedores/{id}` | Elimina un proveedor | Gerente, administrador |

### Ventas

| Método y ruta | Descripción | Roles |
|---|---|---|
| `GET /productos/disponibles` | Productos con stock disponible | Gerente, administrador, vendedor |
| `POST /ventas` | Registra una venta completa | Gerente, administrador, vendedor |
| `GET /ventas/recientes` | Últimas ventas | Todos |
| `GET /ventas/todas` | Historial completo de ventas | Gerente, administrador, vendedor |

### Dashboard y reportes

| Método y ruta | Descripción | Roles |
|---|---|---|
| `GET /dashboard/metricas` | Métricas generales del sistema | Todos |
| `GET /productos/reporte` | Datos para el reporte de inventario | Gerente, administrador, bodega |
| `GET /proveedores/reporte` | Datos para el reporte de proveedores | Gerente, administrador |
| `POST /log` | Registra eventos del cliente (cerrar sesión, exportar PDF) | Todos |

La API devuelve los datos; los reportes PDF los genera la aplicación de escritorio.

## Correos Automáticos

La API envía notificaciones por correo para los siguientes eventos:

| Evento | Destinatario |
|---|---|
| Nuevo usuario registrado | Gerente |
| Registro de nuevo usuario | Usuario |
| Asignación inicial de rol | Usuario |
| Venta con stock ≤ 5 unidades | Proveedor |

Los correos se envían en segundo plano, después de responder a la aplicación, por lo que no hacen esperar al usuario. Si el envío falla, la operación principal no se ve afectada.

Hay dos formas de enviar correos:

- **`smtp` (Gmail):** recomendado cuando la API se ejecuta en un computador propio. Requiere una contraseña de aplicación de Gmail.
- **`brevo`:** envía por HTTPS. Es la opción necesaria en servicios de despliegue que bloquean los puertos SMTP, como el plan gratuito de Render.

Si no hay ningún proveedor configurado, los correos se omiten.

## Estructura del Proyecto

```text
tecnosuministros-api/
│
├── main.py                              # Endpoints y reglas de negocio
├── security.py                          # Contraseñas, tokens, roles y límite de intentos
├── database.py                          # Pool de conexiones y transacciones
├── emails.py                            # Envío de correos y plantillas
├── setup_db.py                          # Creación de tablas y gerente inicial
├── requirements.txt                     # Dependencias del proyecto
└── .gitignore                           # Archivos excluidos de Git
```

Tablas de la base de datos creadas por `setup_db.py`:

| Tabla | Contenido |
|---|---|
| `usuarios` | Cuentas, contraseñas cifradas y roles |
| `categorias` | Categorías de productos |
| `proveedores` | Datos de los proveedores |
| `productos` | Productos, existencias y precios |
| `ventas` | Detalle de las ventas realizadas |
| `movimientos_stock` | Entradas y salidas de inventario |
| `log_actividad` | Registro de actividad de los usuarios |

## Seguridad

El sistema incorpora diferentes mecanismos de seguridad:

- Contraseñas protegidas mediante bcrypt.
- Las contraseñas nunca se almacenan en texto plano ni se devuelven en las respuestas.
- Sesiones con token JWT que expira automáticamente.
- El usuario se verifica contra la base de datos en cada petición.
- Control de acceso basado en roles, verificado en cada endpoint.
- Bloqueo temporal tras 5 intentos fallidos de inicio de sesión.
- Validación de todos los datos de entrada.
- Los precios y totales de las ventas los calcula el servidor.
- Transacciones y bloqueo de filas para evitar inconsistencias de stock.
- La documentación interactiva (`/docs`) está desactivada en producción.
- Los errores de base de datos no se exponen al cliente.
- Los datos que se insertan en los correos se escapan para evitar HTML malicioso.
- Las credenciales se manejan mediante variables de entorno.
- El archivo `.env` está incluido en `.gitignore`.
- Se registra la actividad realizada por los usuarios.

**Importante:** nunca se deben subir credenciales reales, contraseñas, claves de correo o archivos `.env` al repositorio de GitHub.

## Despliegue

La API está pensada para ejecutarse como un servicio web de Python (por ejemplo, en Render) conectado a una base de datos MySQL en la nube (por ejemplo, Aiven).

Configuración del servicio:

- **Build:** `pip install -r requirements.txt`
- **Start:** `uvicorn main:app --host 0.0.0.0 --port $PORT`
- **Variables de entorno:** `PYTHON_VERSION=3.12.3`, `JWT_SECRET`, `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` y, para correos, `EMAIL_PROVIDER=brevo`, `EMAIL_FROM`, `EMAIL_FROM_NAME`, `BREVO_API_KEY`.
- **No** se debe definir `ENABLE_DOCS` en producción.

Comprobación de estado: `GET /health` debe responder `{"ok":true}`.

Notas sobre los planes gratuitos:

- El servicio puede "dormirse" tras un tiempo sin uso, y la primera petición puede tardar hasta un minuto.
- La base de datos gratuita también puede apagarse por inactividad y debe encenderse de nuevo desde su consola.
- Cada cambio subido a la rama `main` vuelve a desplegar el servicio automáticamente.

## Roadmap

- Paginación en los listados de productos, ventas y movimientos.
- Endpoints de estadísticas para gráficos del dashboard.
- Exportación de información a Excel.
- Ampliar el sistema de auditoría y trazabilidad.
- Pruebas automatizadas de los endpoints.
- Posible interfaz web que reutilice esta misma API.

## Autor

Juan Fernando Fonseca Martínez

## Licencia

Este proyecto no especifica una licencia por el momento.

## Soporte

Para reportar problemas o sugerir mejoras:

- Abre un Issue en GitHub.
- Describe claramente el problema encontrado.
- Incluye los pasos necesarios para reproducirlo.
- Si es posible, proporciona mensajes de error o capturas de pantalla.
