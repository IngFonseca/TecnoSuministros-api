import os
import time

import bcrypt
import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

import database as db

ALGORITHM = "HS256"
TOKEN_HORAS = int(os.getenv("TOKEN_HORAS", "8"))

ROLES = ("gerente", "administrador", "vendedor", "bodega")
TODOS = ROLES
INVENTARIO = ("gerente", "administrador", "bodega")
VENTAS = ("gerente", "administrador", "vendedor")
ADMIN = ("gerente", "administrador")


def _secret() -> str:
    s = os.getenv("JWT_SECRET", "")
    if len(s) < 16:
        raise RuntimeError("Falta JWT_SECRET (mínimo 16 caracteres) en el .env")
    return s


# ── Contraseñas ──────────────────────────────────────────────────────────────

def hash_password(plana: str) -> str:
    return bcrypt.hashpw(plana.encode(), bcrypt.gensalt()).decode()


def verify_password(plana: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plana.encode(), hashed.encode())
    except ValueError:
        return False


_DUMMY = hash_password("no-existe")


def verify_dummy(plana: str) -> None:
    """Gasta el mismo tiempo cuando el usuario no existe (no revela si existe)."""
    verify_password(plana, _DUMMY)


# ── Tokens ───────────────────────────────────────────────────────────────────

def crear_token(usuario_id: int) -> str:
    ahora = int(time.time())
    return jwt.encode(
        {"sub": str(usuario_id), "iat": ahora, "exp": ahora + TOKEN_HORAS * 3600},
        _secret(), algorithm=ALGORITHM,
    )


_bearer = HTTPBearer(auto_error=False)


def current_user(creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> dict:
    """Identifica quién hace la petición (se consulta la base cada vez)."""
    if creds is None:
        raise HTTPException(401, "No autenticado.")
    try:
        payload = jwt.decode(creds.credentials, _secret(), algorithms=[ALGORITHM])
        uid = int(payload["sub"])
    except jwt.ExpiredSignatureError:
        raise HTTPException(401, "Tu sesión expiró. Inicia sesión de nuevo.")
    except (jwt.PyJWTError, KeyError, ValueError):
        raise HTTPException(401, "Sesión inválida. Inicia sesión de nuevo.")

    user = db.fetch_one(
        "SELECT id, nombre_completo, usuario, correo, rol FROM usuarios "
        "WHERE id=%s AND activo=1", (uid,))
    if not user or user["rol"] is None:
        raise HTTPException(401, "Sesión inválida. Inicia sesión de nuevo.")
    return user


def require(*roles: str):
    """Exige que el usuario tenga uno de los roles indicados."""
    def dep(user: dict = Depends(current_user)) -> dict:
        if user["rol"] not in roles:
            raise HTTPException(403, "No tienes permiso para realizar esta acción.")
        return user
    return dep


# ── Límite de intentos fallidos de login (en memoria) ────────────────────────

MAX_FALLOS = 5
VENTANA_SEG = 300
_fallos: dict[str, list[float]] = {}


def _limpiar(key: str) -> list[float]:
    ahora = time.time()
    lst = [t for t in _fallos.get(key, []) if ahora - t < VENTANA_SEG]
    _fallos[key] = lst
    return lst


def check_rate_limit(key: str) -> None:
    if len(_limpiar(key)) >= MAX_FALLOS:
        raise HTTPException(
            429, "Demasiados intentos fallidos. Espera unos minutos e inténtalo de nuevo.")


def register_failure(key: str) -> None:
    _limpiar(key).append(time.time())


def clear_failures(key: str) -> None:
    _fallos.pop(key, None)