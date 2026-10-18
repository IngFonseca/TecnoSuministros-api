import logging
import os
import re
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal

import mysql.connector
from dotenv import load_dotenv
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator

load_dotenv()

import database as db            # noqa: E402
import emails                    # noqa: E402
import security as sec           # noqa: E402
from security import ADMIN, INVENTARIO, TODOS, VENTAS, require  # noqa: E402

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("tecno.api")

DESCUENTO_UMBRAL = 10      # unidades totales para aplicar descuento
DESCUENTO_PCT = Decimal("5.0")
IVA_PCT = Decimal("19.0")
STOCK_BAJO = 5

_docs = os.getenv("ENABLE_DOCS", "").lower() in ("1", "true", "yes")
app = FastAPI(
    title="TecnoSuministros API",
    docs_url="/docs" if _docs else None,
    redoc_url=None,
    openapi_url="/openapi.json" if _docs else None,
)


# ═══ Manejo global de errores ═══════════════════════════════════════════════

@app.exception_handler(mysql.connector.errors.IntegrityError)
async def _integrity(_: Request, exc):
    log.warning("IntegrityError: %s", exc)
    return JSONResponse({"detail": "Ya existe un registro con esos datos."}, status_code=409)


@app.exception_handler(mysql.connector.Error)
async def _mysql(_: Request, exc):
    log.error("Error de base de datos: %s", exc)
    return JSONResponse(
        {"detail": "El servidor no pudo acceder a la base de datos. "
                   "Inténtalo de nuevo en un momento."},
        status_code=503)


# ═══ Esquemas de entrada (validación automática) ════════════════════════════

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
Rol = Literal["gerente", "administrador", "vendedor", "bodega"]


class _Base(BaseModel):
    model_config = {"str_strip_whitespace": True}


class LoginIn(_Base):
    usuario: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=200)


class _ConPassword(_Base):
    password: str = Field(min_length=6, max_length=200)

    @field_validator("password")
    @classmethod
    def _bcrypt_72(cls, v: str) -> str:
        if len(v.encode()) > 72:
            raise ValueError("la contraseña no puede superar 72 bytes")
        return v


class _ConCorreo(_Base):
    correo: str = Field(max_length=150)

    @field_validator("correo")
    @classmethod
    def _correo(cls, v: str) -> str:
        if not _EMAIL_RE.match(v):
            raise ValueError("formato de correo inválido")
        return v


class RegistroIn(_ConPassword, _ConCorreo):
    nombre: str = Field(min_length=1, max_length=150)
    usuario: str = Field(min_length=1, max_length=80)


class UsuarioIn(_ConPassword, _ConCorreo):
    nombre: str = Field(min_length=1, max_length=150)
    usuario: str = Field(min_length=1, max_length=80)
    rol: Rol | None = None


class RolIn(_Base):
    rol: Rol


class CategoriaIn(_Base):
    nombre: str = Field(min_length=1, max_length=100)


class ProductoIn(_Base):
    nombre: str = Field(min_length=1, max_length=200)
    cantidad: int = Field(ge=0, le=100_000_000)
    precio: float = Field(ge=0, le=9_999_999_999)
    categoria_id: int | None = None
    proveedor_id: int | None = None


class MovimientoIn(_Base):
    tipo: Literal["entrada", "salida"]
    cantidad: int = Field(gt=0, le=100_000_000)
    motivo: str = Field(default="", max_length=255)


class ProveedorIn(_Base):
    nombre: str = Field(min_length=1, max_length=150)
    telefono: str = Field(default="", max_length=30)
    correo: str = Field(default="", max_length=150)
    tipo_producto: str = Field(default="", max_length=150)


class VentaItemIn(_Base):
    producto_id: int
    cantidad: int = Field(gt=0, le=1_000_000)


class VentaIn(_Base):
    items: list[VentaItemIn] = Field(min_length=1, max_length=200)


class LogIn(_Base):
    accion: str = Field(min_length=1, max_length=500)
    modulo: str = Field(default="", max_length=100)


# ═══ Utilidades ═════════════════════════════════════════════════════════════

def _money(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _dec(x: float) -> Decimal:
    return _money(Decimal(str(x)))


def _registrar(user: dict, accion: str, modulo: str, cur=None) -> None:
    """Escribe en el registro de actividad. Nunca rompe la operación."""
    sql = ("INSERT INTO log_actividad (usuario_id, usuario_nombre, accion, modulo) "
           "VALUES (%s,%s,%s,%s)")
    params = (user["id"], user["nombre_completo"], accion[:500], modulo)
    try:
        if cur is not None:
            cur.execute(sql, params)
        else:
            db.execute(sql, params)
    except Exception as exc:
        log.warning("No se pudo registrar actividad: %s", exc)


def _gerentes() -> list[dict]:
    return db.fetch_all(
        "SELECT correo, nombre_completo FROM usuarios WHERE rol='gerente' AND activo=1")


def _notificar_nuevo_sin_rol(nombre: str, usuario: str, correo: str) -> None:
    for g in _gerentes():
        emails.send_new_user_notification_to_manager(
            g["correo"], g["nombre_completo"], nombre, usuario, correo)
    emails.send_welcome_email(nombre, usuario, correo, "pendiente de asignación")


def _alertas_stock_bajo(producto_ids: list[int]) -> None:
    if not producto_ids:
        return
    ph = ",".join(["%s"] * len(producto_ids))
    rows = db.fetch_all(
        f"SELECT p.codigo, p.nombre, p.cantidad, pr.correo AS prov_correo, pr.nombre AS prov_nombre "
        f"FROM productos p JOIN proveedores pr ON p.proveedor_id=pr.id "
        f"WHERE p.id IN ({ph})", tuple(producto_ids))
    por_prov: dict[tuple, list] = defaultdict(list)
    for r in rows:
        if r["prov_correo"]:
            por_prov[(r["prov_correo"], r["prov_nombre"])].append(r)
    for (correo, nombre), prods in por_prov.items():
        emails.send_low_stock_alert(correo, nombre, prods)


# ═══ Estado ═════════════════════════════════════════════════════════════════

@app.get("/health")
def health():
    return {"ok": True}


# ═══ Autenticación ══════════════════════════════════════════════════════════

@app.post("/auth/login")
def login(data: LoginIn):
    key = data.usuario.lower()
    sec.check_rate_limit(key)

    user = db.fetch_one("SELECT * FROM usuarios WHERE usuario=%s AND activo=1", (data.usuario,))
    if user is None:
        sec.verify_dummy(data.password)
        ok = False
    else:
        ok = sec.verify_password(data.password, user["contrasena"])

    if not ok:
        sec.register_failure(key)
        raise HTTPException(401, "Credenciales incorrectas. Intenta de nuevo.")
    if user["rol"] is None:
        raise HTTPException(
            403, "Tu cuenta no tiene rol asignado.\nEspera a que el gerente te asigne uno.")

    sec.clear_failures(key)
    publico = {k: user[k] for k in ("id", "nombre_completo", "usuario", "correo", "rol")}
    _registrar(publico, "Inicio de sesión", "Auth")
    return {"token": sec.crear_token(user["id"]), "usuario": publico}


@app.post("/auth/registro", status_code=201)
def registro(data: RegistroIn, bg: BackgroundTasks):
    """Registro público: la cuenta queda SIN rol hasta que el gerente la apruebe."""
    if db.fetch_one("SELECT id FROM usuarios WHERE usuario=%s OR correo=%s",
                    (data.usuario, data.correo)):
        raise HTTPException(409, "El usuario o correo ya está registrado.")

    uid = db.execute(
        "INSERT INTO usuarios (nombre_completo, correo, usuario, contrasena, rol) "
        "VALUES (%s,%s,%s,%s,NULL)",
        (data.nombre, data.correo, data.usuario, sec.hash_password(data.password)))
    _registrar({"id": uid, "nombre_completo": data.nombre},
               "Registro de nuevo usuario (sin rol)", "Auth")
    bg.add_task(_notificar_nuevo_sin_rol, data.nombre, data.usuario, data.correo)

    aviso = (f"Se enviará un correo de bienvenida a {data.correo}.\n"
             if emails.is_configured() else "")
    return {"mensaje": f"¡Cuenta creada!\nHola {data.nombre}.\n{aviso}"
                       "Espera a que el gerente te asigne un rol."}


# ═══ Usuarios / trabajadores ════════════════════════════════════════════════

@app.get("/usuarios")
def listar_usuarios(_=Depends(require(*ADMIN))):
    return db.fetch_all(
        "SELECT id, nombre_completo, usuario, correo, rol, activo "
        "FROM usuarios ORDER BY nombre_completo")


@app.post("/usuarios", status_code=201)
def crear_usuario(data: UsuarioIn, bg: BackgroundTasks, user=Depends(require(*ADMIN))):
    if db.fetch_one("SELECT id FROM usuarios WHERE usuario=%s OR correo=%s",
                    (data.usuario, data.correo)):
        raise HTTPException(409, "El usuario o correo ya está registrado.")

    rol = data.rol if user["rol"] == "gerente" else None   # solo el gerente asigna rol
    db.execute(
        "INSERT INTO usuarios (nombre_completo, correo, usuario, contrasena, rol) "
        "VALUES (%s,%s,%s,%s,%s)",
        (data.nombre, data.correo, data.usuario, sec.hash_password(data.password), rol))
    _registrar(user, f"Creó usuario: {data.nombre} ({data.usuario})", "Trabajadores")

    if rol:
        bg.add_task(emails.send_welcome_email, data.nombre, data.usuario, data.correo, rol)
    else:
        bg.add_task(_notificar_nuevo_sin_rol, data.nombre, data.usuario, data.correo)
    return {"mensaje": f"Usuario '{data.usuario}' creado correctamente."}


@app.put("/usuarios/{uid}/rol")
def asignar_rol(uid: int, data: RolIn, bg: BackgroundTasks, user=Depends(require("gerente"))):
    target = db.fetch_one(
        "SELECT id, nombre_completo, usuario, correo, rol FROM usuarios WHERE id=%s", (uid,))
    if not target:
        raise HTTPException(404, "Usuario no encontrado.")
    if (target["rol"] == "gerente" and data.rol != "gerente"
            and db.fetch_one("SELECT COUNT(*) AS c FROM usuarios WHERE rol='gerente' AND activo=1")["c"] <= 1):
        raise HTTPException(409, "No puedes quitar el rol al único gerente del sistema.")

    db.execute("UPDATE usuarios SET rol=%s WHERE id=%s", (data.rol, uid))
    _registrar(user, f"Asignó rol '{data.rol}' a {target['nombre_completo']}", "Trabajadores")
    if target["rol"] is None:  # primera asignación
        bg.add_task(emails.send_welcome_email, target["nombre_completo"],
                    target["usuario"], target["correo"], data.rol)
    return {"mensaje": f"Rol '{data.rol}' asignado a {target['nombre_completo']}."}


@app.delete("/usuarios/{uid}")
def eliminar_usuario(uid: int, user=Depends(require(*ADMIN))):
    if uid == user["id"]:
        raise HTTPException(409, "No puedes eliminar tu propia cuenta.")
    target = db.fetch_one("SELECT id, nombre_completo, rol FROM usuarios WHERE id=%s", (uid,))
    if not target:
        raise HTTPException(404, "Usuario no encontrado.")
    if target["rol"] == "gerente" and user["rol"] != "gerente":
        raise HTTPException(403, "Solo un gerente puede eliminar a otro gerente.")
    db.execute("DELETE FROM usuarios WHERE id=%s", (uid,))
    _registrar(user, f"Eliminó usuario: {target['nombre_completo']}", "Trabajadores")
    return {"mensaje": f"Usuario '{target['nombre_completo']}' eliminado."}


# ═══ Categorías ═════════════════════════════════════════════════════════════

@app.get("/categorias")
def listar_categorias(_=Depends(require(*TODOS))):
    return db.fetch_all("SELECT id, nombre FROM categorias ORDER BY nombre")


@app.post("/categorias", status_code=201)
def crear_categoria(data: CategoriaIn, user=Depends(require(*INVENTARIO))):
    if db.fetch_one("SELECT id FROM categorias WHERE nombre=%s", (data.nombre,)):
        raise HTTPException(409, "Esa categoría ya existe.")
    cid = db.execute("INSERT INTO categorias (nombre) VALUES (%s)", (data.nombre,))
    _registrar(user, f"Creó categoría: {data.nombre}", "Inventario")
    return {"id": cid, "mensaje": "Categoría creada."}


# ═══ Productos ══════════════════════════════════════════════════════════════
# OJO: las rutas fijas (/disponibles, /reporte) van ANTES de /productos/{pid}

@app.get("/productos")
def listar_productos(buscar: str = Query("", max_length=100),
                     categoria: str = Query("", max_length=100),
                     _=Depends(require(*INVENTARIO))):
    sql = """SELECT p.id, p.codigo, p.nombre,
                    IFNULL(c.nombre,'–') AS categoria,
                    IFNULL(pr.nombre,'–') AS proveedor,
                    p.cantidad, p.precio, p.proveedor_id
             FROM productos p
             LEFT JOIN categorias c ON p.categoria_id=c.id
             LEFT JOIN proveedores pr ON p.proveedor_id=pr.id
             WHERE 1=1"""
    params: list = []
    if buscar:
        sql += " AND p.nombre LIKE %s"
        params.append(f"%{buscar}%")
    if categoria and categoria != "Todas":
        sql += " AND c.nombre=%s"
        params.append(categoria)
    sql += " ORDER BY p.codigo"
    return db.fetch_all(sql, tuple(params))


@app.get("/productos/disponibles")
def productos_disponibles(categoria: str = Query("", max_length=100),
                          _=Depends(require(*VENTAS))):
    sql = """SELECT p.id, p.nombre, p.precio, p.cantidad,
                    IFNULL(c.nombre,'') AS categoria
             FROM productos p
             LEFT JOIN categorias c ON p.categoria_id=c.id
             WHERE p.cantidad>0"""
    params: list = []
    if categoria and categoria != "Todas":
        sql += " AND c.nombre=%s"
        params.append(categoria)
    sql += " ORDER BY p.nombre"
    return db.fetch_all(sql, tuple(params))


@app.get("/productos/reporte")
def productos_reporte(_=Depends(require(*INVENTARIO))):
    return db.fetch_all("""
        SELECT p.codigo, p.nombre,
               IFNULL(c.nombre,'–') AS categoria,
               IFNULL(pr.nombre,'–') AS proveedor,
               p.cantidad, p.precio
        FROM productos p
        LEFT JOIN categorias c ON p.categoria_id=c.id
        LEFT JOIN proveedores pr ON p.proveedor_id=pr.id
        ORDER BY p.codigo""")


@app.get("/productos/{pid}")
def obtener_producto(pid: int, _=Depends(require(*INVENTARIO))):
    p = db.fetch_one("SELECT * FROM productos WHERE id=%s", (pid,))
    if not p:
        raise HTTPException(404, "Producto no encontrado.")
    return p


def _validar_fk(data: ProductoIn) -> None:
    if data.categoria_id is not None and not db.fetch_one(
            "SELECT id FROM categorias WHERE id=%s", (data.categoria_id,)):
        raise HTTPException(422, "La categoría indicada no existe.")
    if data.proveedor_id is not None and not db.fetch_one(
            "SELECT id FROM proveedores WHERE id=%s", (data.proveedor_id,)):
        raise HTTPException(422, "El proveedor indicado no existe.")


@app.post("/productos", status_code=201)
def crear_producto(data: ProductoIn, user=Depends(require(*INVENTARIO))):
    _validar_fk(data)
    precio = _dec(data.precio)
    for _intento in range(5):  # reintenta si dos personas piden el mismo código a la vez
        try:
            with db.transaction() as cur:
                cur.execute("SELECT MAX(CAST(SUBSTRING(codigo,4) AS UNSIGNED)) AS mx FROM productos")
                codigo = f"PRD{(cur.fetchone()['mx'] or 0) + 1:04d}"
                cur.execute(
                    "INSERT INTO productos (codigo, nombre, cantidad, precio, categoria_id, proveedor_id) "
                    "VALUES (%s,%s,%s,%s,%s,%s)",
                    (codigo, data.nombre, data.cantidad, precio,
                     data.categoria_id, data.proveedor_id))
                pid = cur.lastrowid
                if data.cantidad > 0:
                    cur.execute(
                        "INSERT INTO movimientos_stock "
                        "(producto_id, nombre_producto, tipo, cantidad, motivo, usuario_id) "
                        "VALUES (%s,%s,'entrada',%s,'Stock inicial',%s)",
                        (pid, data.nombre, data.cantidad, user["id"]))
                _registrar(user, f"Registró producto: {codigo} – {data.nombre}", "Inventario", cur)
            return {"id": pid, "codigo": codigo, "mensaje": f"Producto {codigo} registrado."}
        except mysql.connector.errors.IntegrityError as exc:
            if exc.errno != 1062:
                raise
    raise HTTPException(409, "No se pudo generar un código único. Inténtalo de nuevo.")


@app.put("/productos/{pid}")
def editar_producto(pid: int, data: ProductoIn, user=Depends(require(*INVENTARIO))):
    if not db.fetch_one("SELECT id FROM productos WHERE id=%s", (pid,)):
        raise HTTPException(404, "Producto no encontrado.")
    _validar_fk(data)
    db.execute(
        "UPDATE productos SET nombre=%s, cantidad=%s, precio=%s, categoria_id=%s, proveedor_id=%s "
        "WHERE id=%s",
        (data.nombre, data.cantidad, _dec(data.precio), data.categoria_id, data.proveedor_id, pid))
    _registrar(user, f"Editó producto: {data.nombre}", "Inventario")
    return {"mensaje": "Producto actualizado."}


@app.delete("/productos/{pid}")
def eliminar_producto(pid: int, user=Depends(require(*INVENTARIO))):
    p = db.fetch_one("SELECT nombre FROM productos WHERE id=%s", (pid,))
    if not p:
        raise HTTPException(404, "Producto no encontrado.")
    db.execute("DELETE FROM productos WHERE id=%s", (pid,))
    _registrar(user, f"Eliminó producto: {p['nombre']}", "Inventario")
    return {"mensaje": "Producto eliminado."}


@app.post("/productos/{pid}/movimientos")
def registrar_movimiento(pid: int, data: MovimientoIn, user=Depends(require(*INVENTARIO))):
    with db.transaction() as cur:
        cur.execute("SELECT nombre, cantidad FROM productos WHERE id=%s FOR UPDATE", (pid,))
        p = cur.fetchone()
        if not p:
            raise HTTPException(404, "Producto no encontrado.")
        if data.tipo == "salida" and data.cantidad > p["cantidad"]:
            raise HTTPException(409, f"Stock insuficiente. Disponible: {p['cantidad']}")
        delta = data.cantidad if data.tipo == "entrada" else -data.cantidad
        cur.execute("UPDATE productos SET cantidad=cantidad+%s WHERE id=%s", (delta, pid))
        cur.execute(
            "INSERT INTO movimientos_stock "
            "(producto_id, nombre_producto, tipo, cantidad, motivo, usuario_id) "
            "VALUES (%s,%s,%s,%s,%s,%s)",
            (pid, p["nombre"], data.tipo, data.cantidad,
             data.motivo or data.tipo.capitalize(), user["id"]))
        _registrar(user, f"{data.tipo.capitalize()} de {data.cantidad} uds – {p['nombre']}",
                   "Inventario", cur)
    return {"mensaje": "Movimiento registrado.", "stock": p["cantidad"] + delta}


@app.get("/movimientos")
def listar_movimientos(_=Depends(require(*INVENTARIO))):
    return db.fetch_all("""
        SELECT m.fecha, m.nombre_producto, m.tipo, m.cantidad, m.motivo,
               IFNULL(u.nombre_completo,'–') AS usuario_nombre
        FROM movimientos_stock m
        LEFT JOIN usuarios u ON m.usuario_id=u.id
        ORDER BY m.fecha DESC""")


# ═══ Proveedores ════════════════════════════════════════════════════════════

@app.get("/proveedores")
def listar_proveedores(_=Depends(require(*INVENTARIO))):
    return db.fetch_all(
        "SELECT id, nombre, correo, telefono, tipo_producto FROM proveedores ORDER BY nombre")


@app.get("/proveedores/reporte")
def proveedores_reporte(_=Depends(require(*ADMIN))):
    return db.fetch_all(
        "SELECT nombre, correo, telefono, tipo_producto FROM proveedores ORDER BY nombre")


@app.get("/proveedores/{prov_id}")
def obtener_proveedor(prov_id: int, _=Depends(require(*INVENTARIO))):
    p = db.fetch_one(
        "SELECT id, nombre, correo, telefono, tipo_producto FROM proveedores WHERE id=%s",
        (prov_id,))
    if not p:
        raise HTTPException(404, "Proveedor no encontrado.")
    return p


@app.post("/proveedores", status_code=201)
def crear_proveedor(data: ProveedorIn, user=Depends(require(*ADMIN))):
    pid = db.execute(
        "INSERT INTO proveedores (nombre, telefono, correo, tipo_producto) VALUES (%s,%s,%s,%s)",
        (data.nombre, data.telefono, data.correo, data.tipo_producto))
    _registrar(user, f"Registró proveedor: {data.nombre}", "Proveedores")
    return {"id": pid, "mensaje": "Proveedor registrado."}


@app.put("/proveedores/{prov_id}")
def editar_proveedor(prov_id: int, data: ProveedorIn, user=Depends(require(*ADMIN))):
    if not db.fetch_one("SELECT id FROM proveedores WHERE id=%s", (prov_id,)):
        raise HTTPException(404, "Proveedor no encontrado.")
    db.execute(
        "UPDATE proveedores SET nombre=%s, telefono=%s, correo=%s, tipo_producto=%s WHERE id=%s",
        (data.nombre, data.telefono, data.correo, data.tipo_producto, prov_id))
    _registrar(user, f"Editó proveedor: {data.nombre}", "Proveedores")
    return {"mensaje": "Proveedor actualizado."}


@app.delete("/proveedores/{prov_id}")
def eliminar_proveedor(prov_id: int, user=Depends(require(*ADMIN))):
    p = db.fetch_one("SELECT nombre FROM proveedores WHERE id=%s", (prov_id,))
    if not p:
        raise HTTPException(404, "Proveedor no encontrado.")
    db.execute("DELETE FROM proveedores WHERE id=%s", (prov_id,))
    _registrar(user, f"Eliminó proveedor: {p['nombre']}", "Proveedores")
    return {"mensaje": "Proveedor eliminado."}


# ═══ Ventas ═════════════════════════════════════════════════════════════════

@app.post("/ventas", status_code=201)
def crear_venta(data: VentaIn, bg: BackgroundTasks, user=Depends(require(*VENTAS))):
    """
    Una venta completa en UNA transacción. El cliente solo manda (producto, cantidad):
    precio, descuento e IVA los calcula el servidor con los datos de la base.
    """
    pedido: dict[int, int] = defaultdict(int)
    for it in data.items:
        pedido[it.producto_id] += it.cantidad
    ids = sorted(pedido)
    bajo_stock: list[int] = []

    with db.transaction() as cur:
        ph = ",".join(["%s"] * len(ids))
        # FOR UPDATE bloquea esas filas: dos ventas a la vez no pueden vender el mismo stock
        cur.execute(
            f"SELECT id, nombre, precio, cantidad FROM productos "
            f"WHERE id IN ({ph}) ORDER BY id FOR UPDATE", tuple(ids))
        prods = {p["id"]: p for p in cur.fetchall()}

        for pid in ids:
            p = prods.get(pid)
            if not p:
                raise HTTPException(404, f"El producto {pid} no existe.")
            if pedido[pid] > p["cantidad"]:
                raise HTTPException(
                    409, f"Stock insuficiente de '{p['nombre']}'. Disponible: {p['cantidad']}")

        total_uds = sum(pedido.values())
        desc = DESCUENTO_PCT if total_uds > DESCUENTO_UMBRAL else Decimal("0")
        subtotal = Decimal("0")
        total = Decimal("0")

        for pid in ids:
            p, cant = prods[pid], pedido[pid]
            precio = Decimal(p["precio"])          # precio de la BASE, no del cliente
            bruto = precio * cant
            item_total = _money(bruto * (1 - desc / 100) * (1 + IVA_PCT / 100))
            subtotal += bruto
            total += item_total

            cur.execute(
                "INSERT INTO ventas (producto_id, nombre_producto, cantidad, precio_unitario, "
                "descuento, iva, total, usuario_id) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                (pid, p["nombre"], cant, precio, desc, IVA_PCT, item_total, user["id"]))
            cur.execute("UPDATE productos SET cantidad=cantidad-%s WHERE id=%s", (cant, pid))
            cur.execute(
                "INSERT INTO movimientos_stock "
                "(producto_id, nombre_producto, tipo, cantidad, motivo, usuario_id) "
                "VALUES (%s,%s,'salida',%s,'Venta',%s)",
                (pid, p["nombre"], cant, user["id"]))
            if p["cantidad"] - cant <= STOCK_BAJO:
                bajo_stock.append(pid)

        _registrar(user, f"Venta por ${total:,.0f} – {len(ids)} ítem(s)", "Ventas", cur)

    if bajo_stock:   # fuera de la transacción: avisa a proveedores sin hacer esperar al usuario
        bg.add_task(_alertas_stock_bajo, bajo_stock)

    return {
        "mensaje": "Venta registrada exitosamente.",
        "subtotal": float(_money(subtotal)),
        "descuento_pct": float(desc),
        "total": float(total),
    }


@app.get("/ventas/recientes")
def ventas_recientes(limite: int = Query(10, ge=1, le=500), _=Depends(require(*TODOS))):
    return db.fetch_all(
        """SELECT fecha,
                  COALESCE(NULLIF(nombre_producto, ''), 'Venta histórica') AS nombre_producto,
                  cantidad, precio_unitario, descuento, total
           FROM ventas ORDER BY fecha DESC LIMIT %s""", (limite,))


@app.get("/ventas/todas")
def ventas_todas(_=Depends(require(*VENTAS))):
    return db.fetch_all(
        "SELECT fecha, nombre_producto, cantidad, precio_unitario, descuento, iva, total "
        "FROM ventas ORDER BY fecha DESC")


# ═══ Dashboard y registro de actividad ══════════════════════════════════════

@app.get("/dashboard/metricas")
def metricas(_=Depends(require(*TODOS))):
    return db.fetch_one(
        """SELECT
             (SELECT COUNT(*) FROM productos)                          AS total_productos,
             (SELECT COUNT(*) FROM ventas WHERE DATE(fecha)=CURDATE()) AS ventas_hoy,
             (SELECT COUNT(*) FROM productos WHERE cantidad<=%s)       AS stock_bajo,
             (SELECT COUNT(*) FROM proveedores)                        AS total_proveedores""",
        (STOCK_BAJO,))


@app.post("/log", status_code=201)
def registrar_actividad(data: LogIn, user=Depends(require(*TODOS))):
    """Para eventos que solo existen en el cliente (cerrar sesión, exportar PDF)."""
    _registrar(user, data.accion, data.modulo)
    return {"ok": True}