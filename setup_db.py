import os
import sys

import bcrypt
import mysql.connector
from dotenv import load_dotenv
from mysql.connector import Error

load_dotenv()

TABLAS = [
    """CREATE TABLE IF NOT EXISTS usuarios (
        id INT AUTO_INCREMENT PRIMARY KEY,
        nombre_completo VARCHAR(150) NOT NULL,
        correo VARCHAR(150) UNIQUE NOT NULL,
        usuario VARCHAR(80) UNIQUE NOT NULL,
        contrasena VARCHAR(255) NOT NULL,
        rol ENUM('gerente','administrador','vendedor','bodega') DEFAULT NULL,
        activo TINYINT(1) DEFAULT 1,
        fecha_creacion DATETIME DEFAULT CURRENT_TIMESTAMP
    ) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS categorias (
        id INT AUTO_INCREMENT PRIMARY KEY,
        nombre VARCHAR(100) UNIQUE NOT NULL,
        fecha_creacion DATETIME DEFAULT CURRENT_TIMESTAMP
    ) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS proveedores (
        id INT AUTO_INCREMENT PRIMARY KEY,
        nombre VARCHAR(150) NOT NULL,
        telefono VARCHAR(30),
        correo VARCHAR(150),
        tipo_producto VARCHAR(150),
        fecha_creacion DATETIME DEFAULT CURRENT_TIMESTAMP
    ) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS productos (
        id INT AUTO_INCREMENT PRIMARY KEY,
        codigo VARCHAR(20) UNIQUE NOT NULL,
        nombre VARCHAR(200) NOT NULL,
        cantidad INT DEFAULT 0,
        precio DECIMAL(12,2) DEFAULT 0.00,
        categoria_id INT,
        proveedor_id INT,
        fecha_creacion DATETIME DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (categoria_id) REFERENCES categorias(id) ON DELETE SET NULL,
        FOREIGN KEY (proveedor_id) REFERENCES proveedores(id) ON DELETE SET NULL
    ) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS ventas (
        id INT AUTO_INCREMENT PRIMARY KEY,
        producto_id INT,
        nombre_producto VARCHAR(200),
        cantidad INT NOT NULL,
        precio_unitario DECIMAL(12,2) NOT NULL,
        descuento DECIMAL(5,2) DEFAULT 0,
        iva DECIMAL(5,2) DEFAULT 19,
        total DECIMAL(12,2) NOT NULL,
        usuario_id INT,
        fecha DATETIME DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (producto_id) REFERENCES productos(id) ON DELETE SET NULL,
        FOREIGN KEY (usuario_id) REFERENCES usuarios(id) ON DELETE SET NULL
    ) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS movimientos_stock (
        id INT AUTO_INCREMENT PRIMARY KEY,
        producto_id INT,
        nombre_producto VARCHAR(200),
        tipo ENUM('entrada','salida') NOT NULL,
        cantidad INT NOT NULL,
        motivo VARCHAR(255),
        usuario_id INT,
        fecha DATETIME DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (producto_id) REFERENCES productos(id) ON DELETE SET NULL,
        FOREIGN KEY (usuario_id) REFERENCES usuarios(id) ON DELETE SET NULL
    ) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS log_actividad (
        id INT AUTO_INCREMENT PRIMARY KEY,
        usuario_id INT,
        usuario_nombre VARCHAR(150),
        accion VARCHAR(500) NOT NULL,
        modulo VARCHAR(100),
        fecha DATETIME DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (usuario_id) REFERENCES usuarios(id) ON DELETE SET NULL
    ) ENGINE=InnoDB""",
]


def conectar():
    cfg = dict(
        host=os.getenv("DB_HOST", "localhost"),
        port=int(os.getenv("DB_PORT", "3306")),
        user=os.getenv("DB_USER", "root"),
        password=os.getenv("DB_PASSWORD", ""),
        charset="utf8mb4",
    )
    if os.getenv("DB_SSL", "true").strip().lower() in ("0", "false", "no"):
        cfg["ssl_disabled"] = True
    db_name = os.getenv("DB_NAME", "tecnosuministros")

    # 1) Conectar directo a la base (en Aiven, 'defaultdb' ya existe)
    try:
        return mysql.connector.connect(database=db_name, **cfg), db_name
    except Error as e:
        if e.errno != 1049:  # 1049 = la base no existe
            print(f"\n❌ No se pudo conectar a MySQL: {e}")
            sys.exit(1)

    # 2) Si no existe, crearla
    try:
        conn = mysql.connector.connect(**cfg)
        cur = conn.cursor()
        cur.execute(f"CREATE DATABASE `{db_name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
        conn.database = db_name
        return conn, db_name
    except Error as e:
        print(f"\n❌ No se pudo crear la base '{db_name}': {e}")
        sys.exit(1)


def migrar_proveedores(cur, db_name):
    """Versiones antiguas usaban `contacto` y `tipo`; se renombran sin perder datos."""
    cur.execute(
        "SELECT COLUMN_NAME FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA=%s AND TABLE_NAME='proveedores'", (db_name,))
    cols = {r[0] for r in cur.fetchall()}
    if "contacto" in cols and "correo" not in cols:
        cur.execute("ALTER TABLE proveedores CHANGE contacto correo VARCHAR(150)")
    if "tipo" in cols and "tipo_producto" not in cols:
        cur.execute("ALTER TABLE proveedores CHANGE tipo tipo_producto VARCHAR(150)")


def run_setup():
    print("=" * 55)
    print("  TecnoSuministros S.A.S. – Configuración inicial")
    print("=" * 55)

    conn, db_name = conectar()
    cur = conn.cursor()
    print(f"✅ Conectado a la base '{db_name}'.")

    for sql in TABLAS:
        cur.execute(sql)
    migrar_proveedores(cur, db_name)
    print("✅ Tablas listas.")

    for cat in ["Electrónica", "Cables y Conectores", "Herramientas",
                "Redes", "Computadores", "Accesorios"]:
        cur.execute("INSERT IGNORE INTO categorias (nombre) VALUES (%s)", (cat,))
    conn.commit()
    print("✅ Categorías iniciales listas.")

    cur.execute("SELECT id FROM usuarios WHERE rol='gerente' LIMIT 1")
    if cur.fetchone():
        print("✅ Ya existe un gerente en el sistema.")
    else:
        print("\n── Crear cuenta de Gerente ──────────────────")
        nombre = input("Nombre completo [Gerente General]: ").strip() or "Gerente General"
        correo = input("Correo: ").strip()
        usuario = input("Nombre de usuario [gerente]: ").strip() or "gerente"
        password = input("Contraseña (mínimo 8 caracteres): ").strip()
        if len(password) < 8 or len(password.encode()) > 72:
            print("\n❌ La contraseña debe tener entre 8 y 72 caracteres. Vuelve a ejecutar.")
            sys.exit(1)
        hashed = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
        cur.execute(
            "INSERT INTO usuarios (nombre_completo, correo, usuario, contrasena, rol) "
            "VALUES (%s,%s,%s,%s,'gerente')", (nombre, correo, usuario, hashed))
        conn.commit()
        print(f"\n✅ Gerente '{usuario}' creado. Guarda su contraseña en un lugar seguro.")

    cur.close()
    conn.close()
    print("\n  ✅ Listo. Ahora puedes iniciar la API.")


if __name__ == "__main__":
    run_setup()