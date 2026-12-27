import io
import os
import shutil
import sqlite3
from datetime import datetime, timedelta
from functools import wraps
from flask import Flask, jsonify, redirect, render_template, request, send_file, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

try:
    import pandas as pd
except ImportError:
    pd = None

try:
    import openpyxl
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
except ImportError:
    openpyxl = None

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "cambia_esta_clave_control_gastos_2026")
DB_NAME = "control_de_gastos.db"
BACKUP_DB_NAME = "respaldo_control_gastos.db"


def fmt_mxn(valor):
    return f"${float(valor or 0):,.2f} MXN"


def fmt_fecha_es(fecha_str):
    if not fecha_str:
        return "Sin fecha"
    try:
        dt = datetime.strptime(fecha_str[:10], "%Y-%m-%d")
        return dt.strftime("%d/%m/%Y")
    except ValueError:
        return fecha_str


def conectar_db():
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    conn = conectar_db()
    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS usuarios (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            usuario TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            rol TEXT NOT NULL CHECK (rol IN ('papa', 'esposa', 'hijo'))
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS categorias (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nombre TEXT UNIQUE NOT NULL,
            es_fija INTEGER NOT NULL DEFAULT 0,
            tipo_default TEXT NOT NULL DEFAULT 'familiar',
            persona_default TEXT NOT NULL DEFAULT 'familiar'
        )
    """)

    cols_cat = [c[1] for c in cursor.execute("PRAGMA table_info(categorias)").fetchall()]
    if "es_fija" not in cols_cat:
        cursor.execute("ALTER TABLE categorias ADD COLUMN es_fija INTEGER NOT NULL DEFAULT 0")
    if "tipo_default" not in cols_cat:
        cursor.execute("ALTER TABLE categorias ADD COLUMN tipo_default TEXT NOT NULL DEFAULT 'familiar'")
    if "persona_default" not in cols_cat:
        cursor.execute("ALTER TABLE categorias ADD COLUMN persona_default TEXT NOT NULL DEFAULT 'familiar'")

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS conceptos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            categoria_id INTEGER NOT NULL,
            nombre TEXT NOT NULL,
            activo INTEGER NOT NULL DEFAULT 1,
            UNIQUE(categoria_id, nombre),
            FOREIGN KEY (categoria_id) REFERENCES categorias (id)
        )
    """)

    cols_cp = [c[1] for c in cursor.execute("PRAGMA table_info(conceptos)").fetchall()]
    if "activo" not in cols_cp:
        cursor.execute("ALTER TABLE conceptos ADD COLUMN activo INTEGER NOT NULL DEFAULT 1")

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS cortes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fecha_inicio TEXT NOT NULL,
            fecha_fin TEXT,
            estado TEXT NOT NULL DEFAULT 'abierto' CHECK (estado IN ('abierto', 'cerrado')),
            creado_en TEXT NOT NULL
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS gastos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            usuario_id INTEGER NOT NULL,
            concepto_id INTEGER NOT NULL,
            monto REAL NOT NULL,
            fecha TEXT NOT NULL,
            nota TEXT DEFAULT '',
            alcance TEXT NOT NULL DEFAULT 'familiar',
            beneficiario TEXT NOT NULL DEFAULT 'familiar',
            corte_id INTEGER,
            FOREIGN KEY (usuario_id) REFERENCES usuarios (id),
            FOREIGN KEY (concepto_id) REFERENCES conceptos (id)
        )
    """)

    cols_g = [c[1] for c in cursor.execute("PRAGMA table_info(gastos)").fetchall()]
    if "alcance" not in cols_g:
        cursor.execute("ALTER TABLE gastos ADD COLUMN alcance TEXT NOT NULL DEFAULT 'familiar'")
    if "beneficiario" not in cols_g:
        cursor.execute("ALTER TABLE gastos ADD COLUMN beneficiario TEXT NOT NULL DEFAULT 'familiar'")
    if "corte_id" not in cols_g:
        cursor.execute("ALTER TABLE gastos ADD COLUMN corte_id INTEGER")

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS ingresos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            usuario_id INTEGER NOT NULL,
            concepto TEXT NOT NULL,
            monto REAL NOT NULL,
            fecha TEXT NOT NULL,
            corte_id INTEGER,
            FOREIGN KEY (usuario_id) REFERENCES usuarios (id)
        )
    """)

    cols_i = [c[1] for c in cursor.execute("PRAGMA table_info(ingresos)").fetchall()]
    if "corte_id" not in cols_i:
        cursor.execute("ALTER TABLE ingresos ADD COLUMN corte_id INTEGER")

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS deuda_hijo (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            usuario_id INTEGER NOT NULL,
            adeudo_base REAL NOT NULL DEFAULT 0.0,
            actualizado_en TEXT NOT NULL,
            FOREIGN KEY (usuario_id) REFERENCES usuarios (id)
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS movimientos_deuda (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            deuda_id INTEGER NOT NULL,
            tipo TEXT NOT NULL CHECK (tipo IN ('cargo', 'abono', 'descuento')),
            monto REAL NOT NULL,
            motivo TEXT DEFAULT '',
            fecha TEXT NOT NULL,
            gasto_id INTEGER,
            FOREIGN KEY (deuda_id) REFERENCES deuda_hijo (id)
        )
    """)

    cols_md = [c[1] for c in cursor.execute("PRAGMA table_info(movimientos_deuda)").fetchall()]
    if "gasto_id" not in cols_md:
        cursor.execute("ALTER TABLE movimientos_deuda ADD COLUMN gasto_id INTEGER")

    usuarios_base = [
        ("papa", generate_password_hash("papa2026"), "papa"),
        ("esposa", generate_password_hash("esposa2026"), "esposa"),
        ("hijo", generate_password_hash("hijo2026"), "hijo"),
    ]
    for u, pwd, rol in usuarios_base:
        cursor.execute(
            "INSERT OR IGNORE INTO usuarios (usuario, password_hash, rol) VALUES (?, ?, ?)",
            (u, pwd, rol),
        )

    categorias_fijas = [
        ("Princesa", 1, "familiar", "familiar", ["Croquetas", "Veterinario", "Estética", "Accesorios"]),
        ("Préstamo", 1, "personal", "otro", ["Pago por pareja", "Compra encargada", "Efectivo prestado"]),
    ]
    for nombre_cat, fija, t_def, p_def, conceptos_init in categorias_fijas:
        cursor.execute(
            "INSERT OR IGNORE INTO categorias (nombre, es_fija, tipo_default, persona_default) VALUES (?, ?, ?, ?)",
            (nombre_cat, fija, t_def, p_def),
        )
        cursor.execute(
            "UPDATE categorias SET es_fija = 1, tipo_default = ?, persona_default = ? WHERE LOWER(nombre) = LOWER(?)",
            (t_def, p_def, nombre_cat),
        )
        cat_id = cursor.execute("SELECT id FROM categorias WHERE LOWER(nombre) = LOWER(?)", (nombre_cat,)).fetchone()["id"]
        for cp in conceptos_init:
            cursor.execute(
                "INSERT OR IGNORE INTO conceptos (categoria_id, nombre, activo) VALUES (?, ?, 1)",
                (cat_id, cp),
            )

    categorias_conceptos = {
        "Entretenimiento": ["Cine", "Patinar", "Teatro", "Conciertos", "Renta de película", "HBO"],
        "Gustos o antojos": ["Refrescos", "Galletas", "Sopas Maruchan", "Pan dulce"],
        "Despensa / Comida": ["Carne", "Pollo", "Verduras", "Tortillas", "Leche"],
        "Gastos extras": ["Relojes", "Pulseras", "Micas", "Temu", "Pilas", "Propinas", "Taxis", "Didi"],
    }
    for cat, conceptos in categorias_conceptos.items():
        cursor.execute(
            "INSERT OR IGNORE INTO categorias (nombre, es_fija, tipo_default, persona_default) VALUES (?, 0, 'familiar', 'familiar')",
            (cat,),
        )
        cat_id = cursor.execute("SELECT id FROM categorias WHERE nombre = ?", (cat,)).fetchone()["id"]
        for c in conceptos:
            cursor.execute(
                "INSERT OR IGNORE INTO conceptos (categoria_id, nombre, activo) VALUES (?, ?, 1)",
                (cat_id, c),
            )

    corte_abierto = cursor.execute("SELECT id FROM cortes WHERE estado = 'abierto' ORDER BY id DESC LIMIT 1").fetchone()
    if not corte_abierto:
        hoy_str = datetime.now().strftime("%Y-%m-%d")
        cursor.execute(
            "INSERT INTO cortes (fecha_inicio, fecha_fin, estado, creado_en) VALUES (?, NULL, 'abierto', ?)",
            (hoy_str, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        )
        corte_id = cursor.lastrowid
        cursor.execute("UPDATE gastos SET corte_id = ? WHERE corte_id IS NULL", (corte_id,))
        cursor.execute("UPDATE ingresos SET corte_id = ? WHERE corte_id IS NULL", (corte_id,))

    hijo = cursor.execute("SELECT id FROM usuarios WHERE usuario = 'hijo'").fetchone()
    if hijo:
        if not cursor.execute("SELECT id FROM deuda_hijo WHERE usuario_id = ?", (hijo["id"],)).fetchone():
            cursor.execute(
                "INSERT INTO deuda_hijo (usuario_id, adeudo_base, actualizado_en) VALUES (?, 0.0, ?)",
                (hijo["id"], datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
            )

    conn.commit()
    conn.close()


init_db()


def obtener_corte_actual(conn):
    corte = conn.execute("SELECT * FROM cortes WHERE estado = 'abierto' ORDER BY id DESC LIMIT 1").fetchone()
    if not corte:
        corte = conn.execute("SELECT * FROM cortes ORDER BY id DESC LIMIT 1").fetchone()
    return dict(corte) if corte else None


def calcular_balance_corte(conn, corte_id, rol_visor="papa"):
    if rol_visor == "hijo":
        return {
            "mostrar_prestamo": False,
            "favor_papa": 0.0,
            "favor_mama": 0.0,
            "neto_papa": 0.0,
            "abs_neto": 0.0,
            "leyenda": "",
            "leyenda_papa": "",
            "leyenda_mama": "",
            "resumen_corto": "",
            "total_princesa": 0.0,
            "tercio_hijo_princesa": 0.0,
            "total_prestamo_papa": 0.0,
            "total_prestamo_mama": 0.0,
            "total_familiar_50": 0.0,
        }

    rows = conn.execute(
        """
        SELECT g.id, g.monto, g.alcance, g.beneficiario, u.rol AS pagador_rol, c.nombre AS categoria
        FROM gastos g
        JOIN usuarios u ON g.usuario_id = u.id
        JOIN conceptos cp ON g.concepto_id = cp.id
        JOIN categorias c ON cp.categoria_id = c.id
        WHERE g.corte_id = ?
        """,
        (corte_id,),
    ).fetchall()

    favor_papa = 0.0
    favor_mama = 0.0
    total_princesa = 0.0
    total_prestamo_papa = 0.0
    total_prestamo_mama = 0.0
    total_familiar_50 = 0.0

    for r in rows:
        monto = float(r["monto"])
        cat_low = (r["categoria"] or "").strip().lower()
        pagador = r["pagador_rol"]
        alcance = (r["alcance"] or "familiar").lower()
        benef = (r["beneficiario"] or "familiar").lower()

        if cat_low in ("préstamo", "prestamo"):
            if pagador == "papa":
                favor_papa += monto
                total_prestamo_papa += monto
            elif pagador == "esposa":
                favor_mama += monto
                total_prestamo_mama += monto
        elif cat_low == "princesa":
            total_princesa += monto
            tercio = monto / 3.0
            if pagador == "papa":
                favor_papa += tercio
            elif pagador == "esposa":
                favor_mama += tercio
        elif alcance == "familiar":
            total_familiar_50 += monto
            mitad = monto / 2.0
            if pagador == "papa":
                favor_papa += mitad
            elif pagador == "esposa":
                favor_mama += mitad
        else:
            if pagador == "papa" and benef == "mama":
                favor_papa += monto
                total_prestamo_papa += monto
            elif pagador == "esposa" and benef == "papa":
                favor_mama += monto
                total_prestamo_mama += monto

    neto_papa = round(favor_papa - favor_mama, 2)

    if abs(neto_papa) < 0.01:
        leyenda_papa = "Cuentas en cero: ni tú ni tu esposa se deben reembolso en este corte."
        leyenda_mama = "Cuentas en cero: ni tú ni tu esposo se deben reembolso en este corte."
        resumen_corto = "$0.00 MXN (Al corriente)"
    elif neto_papa > 0:
        leyenda_papa = f"Tu esposa te debe {fmt_mxn(neto_papa)}"
        leyenda_mama = f"Le debes a tu esposo {fmt_mxn(neto_papa)}"
        resumen_corto = f"Esposa debe a Papá: {fmt_mxn(neto_papa)}"
    else:
        deuda_abs = abs(neto_papa)
        leyenda_papa = f"Le debes a tu esposa {fmt_mxn(deuda_abs)}"
        leyenda_mama = f"Tu esposo te debe {fmt_mxn(deuda_abs)}"
        resumen_corto = f"Papá debe a Esposa: {fmt_mxn(deuda_abs)}"

    leyenda_usuario = leyenda_mama if rol_visor == "esposa" else leyenda_papa

    return {
        "mostrar_prestamo": True,
        "favor_papa": round(favor_papa, 2),
        "favor_mama": round(favor_mama, 2),
        "neto_papa": neto_papa,
        "abs_neto": round(abs(neto_papa), 2),
        "leyenda": leyenda_usuario,
        "leyenda_papa": leyenda_papa,
        "leyenda_mama": leyenda_mama,
        "resumen_corto": resumen_corto,
        "total_princesa": round(total_princesa, 2),
        "tercio_hijo_princesa": round(total_princesa / 3.0, 2),
        "total_prestamo_papa": round(total_prestamo_papa, 2),
        "total_prestamo_mama": round(total_prestamo_mama, 2),
        "total_familiar_50": round(total_familiar_50, 2),
    }


def login_requerido(f):
    @wraps(f)
    def decorada(*args, **kwargs):
        if "user_id" not in session:
            if request.path.startswith("/api/"):
                return jsonify({"error": "No autenticado"}), 401
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorada


@app.route("/")
def index():
    if "user_id" in session:
        return redirect(url_for("capturar"))
    return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        usuario = (request.form.get("usuario") or "").strip().lower()
        password = request.form.get("password") or ""

        conn = conectar_db()
        user = conn.execute(
            "SELECT id, usuario, password_hash, rol FROM usuarios WHERE usuario = ?",
            (usuario,),
        ).fetchone()
        conn.close()

        if user and check_password_hash(user["password_hash"], password):
            session["user_id"] = user["id"]
            session["usuario"] = user["usuario"]
            session["rol"] = user["rol"]
            return redirect(url_for("capturar"))
        error = "Usuario o contraseña incorrectos."

    return render_template("login.html", error=error)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/capturar")
@login_requerido
def capturar():
    return render_template("capturar.html", usuario=session.get("usuario"), rol=session.get("rol"))


@app.route("/dashboard")
@login_requerido
def dashboard():
    return render_template("dashboard.html", usuario=session.get("usuario"), rol=session.get("rol"))


@app.route("/deuda")
@login_requerido
def deuda():
    if session.get("rol") not in ("papa", "hijo"):
        return redirect(url_for("capturar"))
    return render_template("deuda.html", usuario=session.get("usuario"), rol=session.get("rol"))


@app.route("/api/corte_actual", methods=["GET"])
@login_requerido
def api_corte_actual():
    conn = conectar_db()
    rol = session.get("rol")
    corte = obtener_corte_actual(conn)
    cortes_hist = [
        dict(r)
        for r in conn.execute("SELECT id, fecha_inicio, fecha_fin, estado FROM cortes ORDER BY id DESC LIMIT 20").fetchall()
    ]
    balance = calcular_balance_corte(conn, corte["id"], rol) if corte else {}
    conn.close()

    f_ini = fmt_fecha_es(corte["fecha_inicio"]) if corte else "-"
    f_fin = fmt_fecha_es(corte["fecha_fin"]) if (corte and corte["fecha_fin"]) else "Actualidad (Abierto)"
    periodo_texto = f"De {f_ini} a {f_fin}"

    for c in cortes_hist:
        c["etiqueta"] = f"Corte #{c['id']}: De {fmt_fecha_es(c['fecha_inicio'])} a {fmt_fecha_es(c['fecha_fin']) if c['fecha_fin'] else 'Abierto'}"

    return jsonify({
        "ok": True,
        "rol": rol,
        "corte": corte,
        "periodo_texto": periodo_texto,
        "balance": balance,
        "historial_cortes": cortes_hist,
    })


@app.route("/api/corte/iniciar", methods=["POST"])
@login_requerido
def api_iniciar_corte():
    datos = request.get_json() or {}
    fecha_inicio = (datos.get("fecha_inicio") or datetime.now().strftime("%Y-%m-%d")).strip()
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    conn = conectar_db()
    rol = session.get("rol")
    abierto = conn.execute("SELECT id FROM cortes WHERE estado = 'abierto'").fetchone()
    if abierto:
        cnt = conn.execute("SELECT COUNT(*) FROM gastos WHERE corte_id = ?", (abierto["id"],)).fetchone()[0]
        if cnt == 0:
            conn.execute("UPDATE cortes SET fecha_inicio = ? WHERE id = ?", (fecha_inicio, abierto["id"]))
            corte_id = abierto["id"]
        else:
            conn.execute(
                "UPDATE cortes SET fecha_fin = ?, estado = 'cerrado' WHERE id = ?",
                (fecha_inicio, abierto["id"]),
            )
            cur = conn.execute(
                "INSERT INTO cortes (fecha_inicio, fecha_fin, estado, creado_en) VALUES (?, NULL, 'abierto', ?)",
                (fecha_inicio, ahora),
            )
            corte_id = cur.lastrowid
    else:
        cur = conn.execute(
            "INSERT INTO cortes (fecha_inicio, fecha_fin, estado, creado_en) VALUES (?, NULL, 'abierto', ?)",
            (fecha_inicio, ahora),
        )
        corte_id = cur.lastrowid

    corte = conn.execute("SELECT * FROM cortes WHERE id = ?", (corte_id,)).fetchone()
    balance = calcular_balance_corte(conn, corte_id, rol)
    conn.commit()
    conn.close()

    return jsonify({
        "ok": True,
        "rol": rol,
        "corte": dict(corte),
        "periodo_texto": f"De {fmt_fecha_es(fecha_inicio)} a Actualidad (Abierto)",
        "balance": balance,
    })


@app.route("/api/corte/finalizar", methods=["POST"])
@login_requerido
def api_finalizar_corte():
    datos = request.get_json() or {}
    fecha_fin = (datos.get("fecha_fin") or datetime.now().strftime("%Y-%m-%d")).strip()

    conn = conectar_db()
    rol = session.get("rol")
    corte = obtener_corte_actual(conn)
    if not corte:
        conn.close()
        return jsonify({"ok": False, "error": "No hay corte activo."}), 404

    conn.execute(
        "UPDATE cortes SET fecha_fin = ?, estado = 'cerrado' WHERE id = ?",
        (fecha_fin, corte["id"]),
    )
    balance = calcular_balance_corte(conn, corte["id"], rol)
    conn.commit()
    conn.close()

    return jsonify({
        "ok": True,
        "rol": rol,
        "corte_id": corte["id"],
        "periodo_texto": f"De {fmt_fecha_es(corte['fecha_inicio'])} a {fmt_fecha_es(fecha_fin)}",
        "balance": balance,
    })


@app.route("/api/cambiar_password", methods=["POST"])
@login_requerido
def api_cambiar_password():
    datos = request.get_json() or {}
    actual = datos.get("actual") or ""
    nueva = datos.get("nueva") or ""

    if len(nueva) < 4:
        return jsonify({"ok": False, "error": "La nueva contraseña debe tener al menos 4 caracteres."}), 400

    conn = conectar_db()
    user = conn.execute("SELECT id, password_hash FROM usuarios WHERE id = ?", (session["user_id"],)).fetchone()

    if not user or not check_password_hash(user["password_hash"], actual):
        conn.close()
        return jsonify({"ok": False, "error": "La contraseña actual es incorrecta."}), 400

    nuevo_hash = generate_password_hash(nueva)
    conn.execute("UPDATE usuarios SET password_hash = ? WHERE id = ?", (nuevo_hash, session["user_id"]))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


@app.route("/api/ping_respaldo", methods=["POST"])
@login_requerido
def api_ping_respaldo():
    try:
        if os.path.exists(DB_NAME):
            shutil.copy2(DB_NAME, BACKUP_DB_NAME)
            tamano_mb = os.path.getsize(DB_NAME) / (1024 * 1024)
        else:
            tamano_mb = 0
    except Exception:
        tamano_mb = 0

    conn = conectar_db()
    total_registros = conn.execute("SELECT COUNT(*) FROM gastos").fetchone()[0]
    conn.close()

    aviso_capacidad = total_registros >= 5000 or tamano_mb >= 15.0
    hoy = datetime.now()
    return jsonify({
        "ok": True,
        "hora_respaldo": hoy.strftime("%H:%M:%S"),
        "total_registros": total_registros,
        "aviso_capacidad": aviso_capacidad,
        "es_cierre_semanal": hoy.weekday() in (4, 5, 6),
    })


@app.route("/api/catalogo_gastos", methods=["GET"])
@login_requerido
def api_catalogo_gastos():
    conn = conectar_db()
    rol = session.get("rol")
    categorias = conn.execute(
        "SELECT id, nombre, es_fija, tipo_default, persona_default FROM categorias ORDER BY es_fija DESC, id ASC"
    ).fetchall()
    conceptos = conn.execute(
        "SELECT id, categoria_id, nombre FROM conceptos WHERE activo = 1 ORDER BY nombre"
    ).fetchall()
    usuarios = []
    if rol == "papa":
        usuarios = [dict(r) for r in conn.execute("SELECT id, usuario, rol FROM usuarios ORDER BY id").fetchall()]
    conn.close()

    por_cat = {}
    for c in categorias:
        cat_low = (c["nombre"] or "").strip().lower()
        # Ocultar categoría fija 'Préstamo' al perfil 'hijo'
        if rol == "hijo" and cat_low in ("préstamo", "prestamo"):
            continue
        por_cat[c["id"]] = {
            "id": c["id"],
            "nombre": c["nombre"],
            "es_fija": int(c["es_fija"]),
            "tipo_default": c["tipo_default"],
            "persona_default": c["persona_default"],
            "conceptos": [],
        }

    for cp in conceptos:
        if cp["categoria_id"] in por_cat:
            por_cat[cp["categoria_id"]]["conceptos"].append(dict(cp))

    return jsonify({
        "rol": rol,
        "user_id": session.get("user_id"),
        "categorias": list(por_cat.values()),
        "usuarios": usuarios,
    })


@app.route("/api/categorias", methods=["POST"])
@login_requerido
def api_crear_categoria():
    datos = request.get_json() or {}
    nombre = (datos.get("nombre") or "").strip()
    tipo_default = (datos.get("tipo_default") or "familiar").strip().lower()
    persona_default = (datos.get("persona_default") or "familiar").strip().lower()
    if not nombre:
        return jsonify({"ok": False, "error": "El nombre de la categoría es obligatorio."}), 400

    conn = conectar_db()
    try:
        cur = conn.execute(
            "INSERT INTO categorias (nombre, es_fija, tipo_default, persona_default) VALUES (?, 0, ?, ?)",
            (nombre, tipo_default, persona_default),
        )
        conn.commit()
        nuevo_id = cur.lastrowid
    except sqlite3.IntegrityError:
        conn.close()
        return jsonify({"ok": False, "error": "Esa categoría ya existe."}), 409

    conn.close()
    return jsonify({"ok": True, "id": nuevo_id, "nombre": nombre}), 201


@app.route("/api/categorias/<int:cat_id>", methods=["DELETE"])
@login_requerido
def api_eliminar_categoria(cat_id):
    if session.get("rol") != "papa":
        return jsonify({"ok": False, "error": "Solo papá puede eliminar categorías completas."}), 403

    conn = conectar_db()
    cat = conn.execute("SELECT nombre, es_fija FROM categorias WHERE id = ?", (cat_id,)).fetchone()
    if not cat:
        conn.close()
        return jsonify({"ok": False, "error": "Categoría no encontrada."}), 404

    if int(cat["es_fija"]) == 1 or cat["nombre"].strip().lower() in ("princesa", "préstamo", "prestamo"):
        conn.close()
        return jsonify({
            "ok": False,
            "error": f"La categoría '{cat['nombre']}' es fija del sistema y no se puede eliminar (solo sus conceptos)."
        }), 403

    tiene_gastos = conn.execute(
        """
        SELECT COUNT(*) FROM gastos g
        JOIN conceptos c ON g.concepto_id = c.id
        WHERE c.categoria_id = ?
        """,
        (cat_id,),
    ).fetchone()[0]

    if tiene_gastos > 0:
        conn.close()
        return jsonify({
            "ok": False,
            "error": "No se puede eliminar la categoría porque ya tiene gastos históricos. Elimina o desactiva sus conceptos."
        }), 400

    conn.execute("DELETE FROM conceptos WHERE categoria_id = ?", (cat_id,))
    conn.execute("DELETE FROM categorias WHERE id = ?", (cat_id,))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


@app.route("/api/conceptos", methods=["POST"])
@login_requerido
def api_crear_concepto():
    datos = request.get_json() or {}
    categoria_id = datos.get("categoria_id")
    nombre = (datos.get("nombre") or "").strip()
    if not categoria_id or not nombre:
        return jsonify({"ok": False, "error": "Categoría y nombre son obligatorios."}), 400

    conn = conectar_db()
    existente = conn.execute(
        "SELECT id, activo FROM conceptos WHERE categoria_id = ? AND LOWER(nombre) = LOWER(?)",
        (int(categoria_id), nombre),
    ).fetchone()

    if existente:
        if existente["activo"] == 0:
            conn.execute("UPDATE conceptos SET activo = 1, nombre = ? WHERE id = ?", (nombre, existente["id"]))
            conn.commit()
            conn.close()
            return jsonify({"ok": True, "id": existente["id"], "nombre": nombre}), 201
        conn.close()
        return jsonify({"ok": False, "error": "Ese concepto ya existe en la categoría."}), 409

    cur = conn.execute(
        "INSERT INTO conceptos (categoria_id, nombre, activo) VALUES (?, ?, 1)",
        (int(categoria_id), nombre),
    )
    conn.commit()
    nuevo_id = cur.lastrowid
    conn.close()
    return jsonify({"ok": True, "id": nuevo_id, "nombre": nombre}), 201


@app.route("/api/conceptos/<int:concepto_id>", methods=["DELETE"])
@login_requerido
def api_eliminar_concepto(concepto_id):
    conn = conectar_db()
    tiene_gastos = conn.execute("SELECT COUNT(*) FROM gastos WHERE concepto_id = ?", (concepto_id,)).fetchone()[0]
    if tiene_gastos > 0:
        conn.execute("UPDATE conceptos SET activo = 0 WHERE id = ?", (concepto_id,))
    else:
        conn.execute("DELETE FROM conceptos WHERE id = ?", (concepto_id,))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


def evaluar_presupuesto_usuario(conn, usuario_id, corte_id=None):
    if corte_id:
        total_ingresos = conn.execute(
            "SELECT COALESCE(SUM(monto), 0) FROM ingresos WHERE usuario_id = ? AND corte_id = ?",
            (usuario_id, corte_id),
        ).fetchone()[0]
        total_gastos = conn.execute(
            "SELECT COALESCE(SUM(monto), 0) FROM gastos WHERE usuario_id = ? AND corte_id = ?",
            (usuario_id, corte_id),
        ).fetchone()[0]
    else:
        inicio_mes = datetime.now().date().replace(day=1).strftime("%Y-%m-%d")
        total_ingresos = conn.execute(
            "SELECT COALESCE(SUM(monto), 0) FROM ingresos WHERE usuario_id = ? AND fecha >= ?",
            (usuario_id, inicio_mes),
        ).fetchone()[0]
        total_gastos = conn.execute(
            "SELECT COALESCE(SUM(monto), 0) FROM gastos WHERE usuario_id = ? AND fecha >= ?",
            (usuario_id, inicio_mes),
        ).fetchone()[0]

    disponible = float(total_ingresos) - float(total_gastos)
    pct_usado = (float(total_gastos) / float(total_ingresos) * 100.0) if total_ingresos > 0 else 0.0

    if total_ingresos <= 0:
        alerta_presupuesto = f"Aún no registras ingresos en este corte. Llevas {fmt_mxn(total_gastos)} gastados."
    else:
        if disponible < 0:
            alerta_presupuesto = f"¡ALERTA! Te pasaste del presupuesto por {fmt_mxn(abs(disponible))} ({pct_usado:.0f}%)."
        elif pct_usado >= 80:
            alerta_presupuesto = f"¡Cuidado! Ya usaste el {pct_usado:.0f}% de tu presupuesto. Te quedan {fmt_mxn(disponible)}."
        elif pct_usado >= 60:
            alerta_presupuesto = f"Atención: llevas {pct_usado:.0f}% gastado. Restante: {fmt_mxn(disponible)}."
        else:
            alerta_presupuesto = f"Presupuesto saludable: te quedan {fmt_mxn(disponible)} ({100 - pct_usado:.0f}% libre)."

    return {
        "ingresos_mes": float(total_ingresos),
        "gastos_mes": float(total_gastos),
        "disponible": disponible,
        "pct_usado": round(pct_usado, 1),
        "alerta_presupuesto": alerta_presupuesto,
    }


@app.route("/api/gasto_unico", methods=["POST"])
@login_requerido
def api_gasto_unico():
    datos = request.get_json() or {}
    fecha = (datos.get("fecha") or datetime.now().strftime("%Y-%m-%d")).strip()
    nota = (datos.get("nota") or "").strip()
    alcance = (datos.get("alcance") or "familiar").strip().lower()
    beneficiario = (datos.get("beneficiario") or "familiar").strip().lower()
    rol = session.get("rol")

    if alcance not in ("familiar", "personal"):
        alcance = "familiar"
    if alcance == "familiar":
        beneficiario = "familiar"
    elif beneficiario not in ("papa", "mama", "hijo", "otro"):
        beneficiario = "papa"

    try:
        concepto_id = int(datos["concepto_id"])
        monto = float(datos["monto"])
    except (KeyError, TypeError, ValueError):
        return jsonify({"ok": False, "error": "Monto inválido."}), 400

    if monto <= 0:
        return jsonify({"ok": False, "error": "El monto debe ser mayor a 0."}), 400

    usuario_objetivo = session["user_id"]
    if rol == "papa" and datos.get("usuario_id"):
        usuario_objetivo = int(datos["usuario_id"])

    conn = conectar_db()
    cp = conn.execute(
        """
        SELECT cp.nombre AS concepto, c.nombre AS categoria
        FROM conceptos cp JOIN categorias c ON cp.categoria_id = c.id
        WHERE cp.id = ?
        """,
        (concepto_id,),
    ).fetchone()
    if not cp:
        conn.close()
        return jsonify({"ok": False, "error": "Concepto no encontrado."}), 404

    cat_low = cp["categoria"].strip().lower()
    if rol == "hijo" and cat_low in ("préstamo", "prestamo"):
        conn.close()
        return jsonify({"ok": False, "error": "No autorizado para registrar préstamos de pareja."}), 403

    if cat_low == "princesa":
        alcance = "familiar"
        beneficiario = "familiar"
    elif cat_low in ("préstamo", "prestamo"):
        alcance = "personal"
        pagador_row = conn.execute("SELECT rol FROM usuarios WHERE id = ?", (usuario_objetivo,)).fetchone()
        pag_rol = pagador_row["rol"] if pagador_row else "papa"
        beneficiario = "mama" if pag_rol == "papa" else "papa"

    corte = obtener_corte_actual(conn)
    corte_id = corte["id"] if corte else None

    cur = conn.execute(
        """
        INSERT INTO gastos (usuario_id, concepto_id, monto, fecha, nota, alcance, beneficiario, corte_id)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (usuario_objetivo, concepto_id, monto, fecha, nota, alcance, beneficiario, corte_id),
    )
    gasto_id = cur.lastrowid

    cargo_hijo_princesa = 0.0
    if cat_low == "princesa":
        hijo = conn.execute("SELECT id FROM usuarios WHERE usuario = 'hijo'").fetchone()
        if hijo:
            deuda_row = conn.execute("SELECT id FROM deuda_hijo WHERE usuario_id = ?", (hijo["id"],)).fetchone()
            if deuda_row:
                cargo_hijo_princesa = round(monto / 3.0, 2)
                ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                conn.execute(
                    """
                    INSERT INTO movimientos_deuda (deuda_id, tipo, monto, motivo, fecha, gasto_id)
                    VALUES (?, 'cargo', ?, ?, ?, ?)
                    """,
                    (
                        deuda_row["id"],
                        cargo_hijo_princesa,
                        f"1/3 Princesa: {cp['concepto']} ({fmt_mxn(monto)})",
                        ahora,
                        gasto_id,
                    ),
                )
                conn.execute("UPDATE deuda_hijo SET actualizado_en = ? WHERE id = ?", (ahora, deuda_row["id"]))

    estado_pres = evaluar_presupuesto_usuario(conn, usuario_objetivo, corte_id)
    balance_corte = calcular_balance_corte(conn, corte_id, rol) if corte_id else {}
    conn.commit()
    conn.close()

    return jsonify({
        "ok": True,
        "rol": rol,
        "gasto_id": gasto_id,
        "concepto": cp["concepto"],
        "categoria": cp["categoria"],
        "monto": monto,
        "cargo_hijo_princesa": cargo_hijo_princesa,
        "presupuesto": estado_pres,
        "balance_corte": balance_corte,
    }), 201


@app.route("/api/gastos/<int:gasto_id>", methods=["DELETE"])
@login_requerido
def api_deshacer_gasto(gasto_id):
    conn = conectar_db()
    conn.execute("DELETE FROM movimientos_deuda WHERE gasto_id = ?", (gasto_id,))
    if session.get("rol") == "papa":
        conn.execute("DELETE FROM gastos WHERE id = ?", (gasto_id,))
    else:
        conn.execute("DELETE FROM gastos WHERE id = ? AND usuario_id = ?", (gasto_id, session["user_id"]))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


@app.route("/api/ingresos", methods=["GET", "POST"])
@login_requerido
def api_ingresos():
    conn = conectar_db()
    rol = session.get("rol")
    user_id = session.get("user_id")
    corte = obtener_corte_actual(conn)
    corte_id = corte["id"] if corte else None

    if request.method == "POST":
        datos = request.get_json() or {}
        concepto = (datos.get("concepto") or "").strip()
        fecha = (datos.get("fecha") or datetime.now().strftime("%Y-%m-%d")).strip()
        try:
            monto = float(datos.get("monto", 0))
        except (TypeError, ValueError):
            monto = 0

        if not concepto or monto <= 0:
            conn.close()
            return jsonify({"ok": False, "error": "Concepto y monto mayor a 0 son obligatorios."}), 400

        usuario_objetivo = user_id
        if rol == "papa" and datos.get("usuario_id"):
            usuario_objetivo = int(datos["usuario_id"])

        conn.execute(
            "INSERT INTO ingresos (usuario_id, concepto, monto, fecha, corte_id) VALUES (?, ?, ?, ?, ?)",
            (usuario_objetivo, concepto, monto, fecha, corte_id),
        )
        estado_pres = evaluar_presupuesto_usuario(conn, usuario_objetivo, corte_id)
        conn.commit()
        conn.close()
        return jsonify({"ok": True, "presupuesto": estado_pres}), 201

    if rol == "papa":
        rows = conn.execute(
            """
            SELECT i.id, u.usuario AS persona, i.concepto, i.monto, i.fecha
            FROM ingresos i JOIN usuarios u ON i.usuario_id = u.id
            WHERE i.corte_id = ? ORDER BY i.fecha DESC, i.id DESC
            """,
            (corte_id,),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT i.id, u.usuario AS persona, i.concepto, i.monto, i.fecha
            FROM ingresos i JOIN usuarios u ON i.usuario_id = u.id
            WHERE i.corte_id = ? AND i.usuario_id = ? ORDER BY i.fecha DESC, i.id DESC
            """,
            (corte_id, user_id),
        ).fetchall()

    estado_pres = evaluar_presupuesto_usuario(conn, user_id, corte_id)
    balance_corte = calcular_balance_corte(conn, corte_id, rol) if corte_id else {}
    conn.close()
    return jsonify({
        "rol": rol,
        "ingresos": [dict(r) for r in rows],
        "presupuesto": estado_pres,
        "balance_corte": balance_corte,
    })


@app.route("/api/dashboard_datos", methods=["GET"])
@login_requerido
def api_dashboard_datos():
    periodo = request.args.get("periodo", "corte")
    persona = request.args.get("persona", "todos")
    corte_param = request.args.get("corte_id")
    hoy = datetime.now().date()

    conn = conectar_db()
    rol = session.get("rol")
    user_id = session.get("user_id")

    corte = None
    if corte_param:
        corte = conn.execute("SELECT * FROM cortes WHERE id = ?", (int(corte_param),)).fetchone()
        corte = dict(corte) if corte else None
    if not corte:
        corte = obtener_corte_actual(conn)

    corte_id = corte["id"] if corte else None

    if periodo == "corte" and corte_id:
        filtro_tiempo_sql = "g.corte_id = ?"
        filtro_tiempo_ing = "i.corte_id = ?"
        param_tiempo = corte_id
    elif periodo == "dia":
        filtro_tiempo_sql = "g.fecha >= ?"
        filtro_tiempo_ing = "i.fecha >= ?"
        param_tiempo = hoy.strftime("%Y-%m-%d")
    elif periodo == "semana":
        filtro_tiempo_sql = "g.fecha >= ?"
        filtro_tiempo_ing = "i.fecha >= ?"
        param_tiempo = (hoy - timedelta(days=hoy.weekday())).strftime("%Y-%m-%d")
    else:
        filtro_tiempo_sql = "g.fecha >= ?"
        filtro_tiempo_ing = "i.fecha >= ?"
        param_tiempo = hoy.replace(day=1).strftime("%Y-%m-%d")

    filtro_usuario_sql = ""
    params = [param_tiempo]

    if rol != "papa":
        filtro_usuario_sql = " AND g.usuario_id = ?"
        params.append(user_id)
    elif persona != "todos":
        filtro_usuario_sql = " AND g.usuario_id = ?"
        params.append(int(persona))

    filtro_cat_hijo = " AND LOWER(c.nombre) NOT IN ('préstamo', 'prestamo')" if rol == "hijo" else ""

    por_categoria = [
        dict(r)
        for r in conn.execute(
            f"""
            SELECT c.nombre AS categoria, COALESCE(SUM(g.monto), 0) AS total
            FROM gastos g
            JOIN conceptos cp ON g.concepto_id = cp.id
            JOIN categorias c ON cp.categoria_id = c.id
            WHERE {filtro_tiempo_sql} {filtro_usuario_sql} {filtro_cat_hijo}
            GROUP BY c.id, c.nombre
            ORDER BY total DESC
            """,
            params,
        ).fetchall()
    ]

    if rol == "papa":
        por_persona = [
            dict(r)
            for r in conn.execute(
                f"""
                SELECT u.id, u.usuario AS persona,
                       COALESCE((SELECT SUM(g.monto) FROM gastos g WHERE g.usuario_id = u.id AND {filtro_tiempo_sql}), 0) AS total_gastos,
                       COALESCE((SELECT SUM(i.monto) FROM ingresos i WHERE i.usuario_id = u.id AND {filtro_tiempo_ing}), 0) AS total_ingresos
                FROM usuarios u
                ORDER BY u.id
                """,
                (param_tiempo, param_tiempo),
            ).fetchall()
        ]
    else:
        por_persona = [
            dict(r)
            for r in conn.execute(
                f"""
                SELECT u.id, u.usuario AS persona,
                       COALESCE((SELECT SUM(g.monto) FROM gastos g WHERE g.usuario_id = u.id AND {filtro_tiempo_sql}), 0) AS total_gastos,
                       COALESCE((SELECT SUM(i.monto) FROM ingresos i WHERE i.usuario_id = u.id AND {filtro_tiempo_ing}), 0) AS total_ingresos
                FROM usuarios u
                WHERE u.id = ?
                """,
                (param_tiempo, param_tiempo, user_id),
            ).fetchall()
        ]

    ultimos_gastos = [
        dict(r)
        for r in conn.execute(
            f"""
            SELECT g.id, u.usuario AS persona, c.nombre AS categoria, cp.nombre AS concepto,
                   g.monto, g.fecha, g.nota, g.alcance, g.beneficiario
            FROM gastos g
            JOIN usuarios u ON g.usuario_id = u.id
            JOIN conceptos cp ON g.concepto_id = cp.id
            JOIN categorias c ON cp.categoria_id = c.id
            WHERE {filtro_tiempo_sql} {filtro_usuario_sql} {filtro_cat_hijo}
            ORDER BY g.fecha DESC, g.id DESC
            LIMIT 200
            """,
            params,
        ).fetchall()
    ]

    inicio_mes_actual = hoy.replace(day=1)
    fin_mes_anterior = inicio_mes_actual - timedelta(days=1)
    inicio_mes_anterior = fin_mes_anterior.replace(day=1)

    filtro_mes_sql = ""
    params_mes = [
        inicio_mes_anterior.strftime("%Y-%m-%d"),
        fin_mes_anterior.strftime("%Y-%m-%d"),
        inicio_mes_actual.strftime("%Y-%m-%d"),
    ]
    if rol != "papa":
        filtro_mes_sql = " AND g.usuario_id = ?"
        params_mes.append(user_id)
    elif persona != "todos":
        filtro_mes_sql = " AND g.usuario_id = ?"
        params_mes.append(int(persona))

    filtro_cat_comp = " WHERE LOWER(c.nombre) NOT IN ('préstamo', 'prestamo')" if rol == "hijo" else ""

    comparativa_rows = conn.execute(
        f"""
        SELECT c.nombre AS categoria,
               COALESCE(SUM(CASE WHEN g.fecha BETWEEN ? AND ? THEN g.monto ELSE 0 END), 0) AS mes_anterior,
               COALESCE(SUM(CASE WHEN g.fecha >= ? THEN g.monto ELSE 0 END), 0) AS mes_actual
        FROM categorias c
        LEFT JOIN conceptos cp ON cp.categoria_id = c.id
        LEFT JOIN gastos g ON g.concepto_id = cp.id {filtro_mes_sql}
        {filtro_cat_comp}
        GROUP BY c.id, c.nombre
        ORDER BY c.id
        """,
        params_mes,
    ).fetchall()

    comparativa = []
    for r in comparativa_rows:
        ant = float(r["mes_anterior"])
        act = float(r["mes_actual"])
        diff = act - ant
        alerta = False
        motivo_alerta = "Bajo control"
        if ant == 0 and act > 0:
            alerta = True
            motivo_alerta = "Fuga nueva (mes pasado $0.00 MXN)"
        elif ant > 0 and act >= ant * 1.25:
            pct = ((act - ant) / ant) * 100
            alerta = True
            motivo_alerta = f"Subió +{pct:.0f}% vs mes anterior"
        comparativa.append({
            "categoria": r["categoria"],
            "mes_anterior": ant,
            "mes_actual": act,
            "diferencia": diff,
            "alerta": alerta,
            "motivo_alerta": motivo_alerta,
        })

    hormiga_rows = conn.execute(
        f"""
        SELECT cp.nombre AS concepto, c.nombre AS categoria, COUNT(g.id) AS veces, SUM(g.monto) AS total_acumulado
        FROM gastos g
        JOIN conceptos cp ON g.concepto_id = cp.id
        JOIN categorias c ON cp.categoria_id = c.id
        WHERE {filtro_tiempo_sql} AND g.monto <= 120 {filtro_usuario_sql} {filtro_cat_hijo}
        GROUP BY cp.id, cp.nombre, c.nombre
        HAVING COUNT(g.id) >= 2
        ORDER BY total_acumulado DESC
        """,
        params,
    ).fetchall()

    gastos_hormiga = [
        {
            "concepto": r["concepto"],
            "categoria": r["categoria"],
            "veces": r["veces"],
            "total": float(r["total_acumulado"]),
            "consejo": f"Llevas {r['veces']} compras pequeñas de {r['concepto']} que suman {fmt_mxn(r['total_acumulado'])}.",
        }
        for r in hormiga_rows
    ]

    filtro_precio_sql = ""
    params_precio = []
    if rol != "papa":
        filtro_precio_sql = " WHERE g.usuario_id = ?"
        params_precio.append(user_id)
    elif persona != "todos":
        filtro_precio_sql = " WHERE g.usuario_id = ?"
        params_precio.append(int(persona))

    gastos_concepto = conn.execute(
        f"""
        SELECT cp.id AS concepto_id, cp.nombre AS concepto, c.nombre AS categoria, g.monto, g.fecha, g.id
        FROM gastos g
        JOIN conceptos cp ON g.concepto_id = cp.id
        JOIN categorias c ON cp.categoria_id = c.id
        {filtro_precio_sql}
        ORDER BY cp.id, g.fecha ASC, g.id ASC
        """,
        params_precio,
    ).fetchall()

    agrupado_cp = {}
    for row in gastos_concepto:
        agrupado_cp.setdefault(row["concepto_id"], []).append(dict(row))

    precios_subiendo = []
    for cp_id, lista in agrupado_cp.items():
        if len(lista) >= 2:
            ultimo = float(lista[-1]["monto"])
            previos = [float(x["monto"]) for x in lista[:-1]]
            prom_previo = sum(previos) / len(previos)
            if ultimo > prom_previo * 1.05:
                pct = ((ultimo - prom_previo) / prom_previo) * 100 if prom_previo > 0 else 100
                nombre_cp = lista[-1]["concepto"]
                precios_subiendo.append({
                    "categoria": lista[-1]["categoria"],
                    "concepto": nombre_cp,
                    "promedio_previo": prom_previo,
                    "ultimo_monto": ultimo,
                    "incremento_pct": round(pct, 1),
                    "recomendacion": f"Subió el costo de {nombre_cp} (+{pct:.0f}%, de {fmt_mxn(prom_previo)} a {fmt_mxn(ultimo)}).",
                })

    if rol == "papa" and persona == "todos":
        tot_ing = conn.execute(f"SELECT COALESCE(SUM(monto), 0) FROM ingresos i WHERE {filtro_tiempo_ing}", (param_tiempo,)).fetchone()[0]
        tot_gas = conn.execute(f"SELECT COALESCE(SUM(monto), 0) FROM gastos g WHERE {filtro_tiempo_sql}", (param_tiempo,)).fetchone()[0]
    else:
        uid_pres = int(persona) if (rol == "papa" and persona != "todos") else user_id
        tot_ing = conn.execute(
            f"SELECT COALESCE(SUM(monto), 0) FROM ingresos i WHERE i.usuario_id = ? AND {filtro_tiempo_ing}",
            (uid_pres, param_tiempo),
        ).fetchone()[0]
        tot_gas = conn.execute(
            f"SELECT COALESCE(SUM(monto), 0) FROM gastos g WHERE g.usuario_id = ? AND {filtro_tiempo_sql}",
            (uid_pres, param_tiempo),
        ).fetchone()[0]

    pct_pres = (float(tot_gas) / float(tot_ing) * 100.0) if tot_ing > 0 else 0.0
    presupuesto_info = {
        "ingresos": float(tot_ing),
        "gastos": float(tot_gas),
        "disponible": float(tot_ing) - float(tot_gas),
        "pct_usado": round(pct_pres, 1),
    }

    balance_corte = calcular_balance_corte(conn, corte_id, rol) if corte_id else {}
    usuarios = []
    if rol == "papa":
        usuarios = [dict(r) for r in conn.execute("SELECT id, usuario FROM usuarios ORDER BY id").fetchall()]

    conn.close()

    return jsonify({
        "rol": rol,
        "usuarios": usuarios,
        "corte": corte,
        "balance_corte": balance_corte,
        "presupuesto": presupuesto_info,
        "por_categoria": por_categoria,
        "por_persona": por_persona,
        "ultimos_gastos": ultimos_gastos,
        "comparativa": comparativa,
        "gastos_hormiga": gastos_hormiga,
        "precios_subiendo": precios_subiendo,
    })


@app.route("/api/exportar_excel", methods=["GET"])
@login_requerido
def api_exportar_excel():
    if openpyxl is None:
        return jsonify({"ok": False, "error": "Falta instalar openpyxl."}), 500

    conn = conectar_db()
    rol = session.get("rol")
    user_id = session.get("user_id")
    corte_param = request.args.get("corte_id")

    corte = None
    if corte_param:
        corte = conn.execute("SELECT * FROM cortes WHERE id = ?", (int(corte_param),)).fetchone()
        corte = dict(corte) if corte else None
    if not corte:
        corte = obtener_corte_actual(conn)

    corte_id = corte["id"] if corte else None
    periodo_txt = (
        f"De {fmt_fecha_es(corte['fecha_inicio'])} a {fmt_fecha_es(corte['fecha_fin']) if corte['fecha_fin'] else 'Actualidad'}"
        if corte
        else "Histórico"
    )

    if rol == "papa":
        gastos_rows = conn.execute(
            """
            SELECT g.fecha AS Fecha, u.usuario AS Pago_Por, c.nombre AS Categoria, cp.nombre AS Concepto,
                   g.alcance AS Tipo, g.beneficiario AS Para_Quien, g.monto AS Monto, g.nota AS Nota
            FROM gastos g
            JOIN usuarios u ON g.usuario_id = u.id
            JOIN conceptos cp ON g.concepto_id = cp.id
            JOIN categorias c ON cp.categoria_id = c.id
            WHERE g.corte_id = ?
            ORDER BY g.fecha DESC, g.id DESC
            """,
            (corte_id,),
        ).fetchall()
        ingresos_rows = conn.execute(
            """
            SELECT i.fecha AS Fecha, u.usuario AS Persona, i.concepto AS Concepto, i.monto AS Monto
            FROM ingresos i JOIN usuarios u ON i.usuario_id = u.id
            WHERE i.corte_id = ?
            ORDER BY i.fecha DESC, i.id DESC
            """,
            (corte_id,),
        ).fetchall()
    else:
        filtro_cat_sql = " AND LOWER(c.nombre) NOT IN ('préstamo', 'prestamo')" if rol == "hijo" else ""
        gastos_rows = conn.execute(
            f"""
            SELECT g.fecha AS Fecha, u.usuario AS Pago_Por, c.nombre AS Categoria, cp.nombre AS Concepto,
                   g.alcance AS Tipo, g.beneficiario AS Para_Quien, g.monto AS Monto, g.nota AS Nota
            FROM gastos g
            JOIN usuarios u ON g.usuario_id = u.id
            JOIN conceptos cp ON g.concepto_id = cp.id
            JOIN categorias c ON cp.categoria_id = c.id
            WHERE g.corte_id = ? AND g.usuario_id = ? {filtro_cat_sql}
            ORDER BY g.fecha DESC, g.id DESC
            """,
            (corte_id, user_id),
        ).fetchall()
        ingresos_rows = conn.execute(
            """
            SELECT i.fecha AS Fecha, u.usuario AS Persona, i.concepto AS Concepto, i.monto AS Monto
            FROM ingresos i JOIN usuarios u ON i.usuario_id = u.id
            WHERE i.corte_id = ? AND i.usuario_id = ?
            ORDER BY i.fecha DESC, i.id DESC
            """,
            (corte_id, user_id),
        ).fetchall()

    balance = calcular_balance_corte(conn, corte_id, rol) if corte_id else {}
    conn.close()

    wb = openpyxl.Workbook()
    ws_res = wb.active
    ws_res.title = "Resumen del Corte"

    fill_navy = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    fill_sub = PatternFill(start_color="DBEAFE", end_color="DBEAFE", fill_type="solid")
    fill_zebra = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
    fill_alert = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
    font_title = Font(name="Calibri", size=15, bold=True, color="FFFFFF")
    font_sub = Font(name="Calibri", size=11, bold=True, color="1E3A8A")
    font_head = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    font_bold = Font(name="Calibri", size=11, bold=True)
    font_reg = Font(name="Calibri", size=11)
    thin_side = Side(border_style="thin", color="CBD5E1")
    border_cell = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)
    fmt_moneda = '"$"#,##0.00" MXN"'

    ws_res.merge_cells("A1:D1")
    ws_res["A1"] = "REPORTE DE CONTROL DE GASTOS FAMILIAR"
    ws_res["A1"].font = font_title
    ws_res["A1"].fill = fill_navy
    ws_res["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws_res.row_dimensions[1].height = 30

    ws_res.merge_cells("A2:D2")
    ws_res["A2"] = f"Periodo del Corte: {periodo_txt}  |  Generado: {datetime.now().strftime('%d/%m/%Y %H:%M')}"
    ws_res["A2"].font = font_sub
    ws_res["A2"].fill = fill_sub
    ws_res["A2"].alignment = Alignment(horizontal="center", vertical="center")
    ws_res.row_dimensions[2].height = 22

    fila_actual = 4
    if rol != "hijo":
        ws_res.merge_cells(f"A{fila_actual}:D{fila_actual}")
        ws_res[f"A{fila_actual}"] = f"RESULTADO DEL CORTE: {balance.get('leyenda', 'Sin movimientos')}"
        ws_res[f"A{fila_actual}"].font = Font(name="Calibri", size=12, bold=True, color="92400E")
        ws_res[f"A{fila_actual}"].fill = fill_alert
        ws_res[f"A{fila_actual}"].alignment = Alignment(horizontal="center", vertical="center")
        ws_res.row_dimensions[fila_actual].height = 26
        fila_actual += 2

    tot_g = sum(float(r["Monto"]) for r in gastos_rows)
    tot_i = sum(float(r["Monto"]) for r in ingresos_rows)
    pct_usado = (tot_g / tot_i) if tot_i > 0 else 0.0

    headers_res = ["Concepto del Corte", "Detalle / Regla", "Monto (MXN)", "Observaciones"]
    header_row = fila_actual
    for col_idx, h in enumerate(headers_res, start=1):
        c = ws_res.cell(row=header_row, column=col_idx, value=h)
        c.font = font_head
        c.fill = fill_navy
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = border_cell

    filas_resumen = [
        ("Total Ingresos del Corte", "Presupuesto registrado", tot_i, ""),
        ("Total Gastos del Corte", f"{pct_usado*100:.1f}% del presupuesto", tot_g, ""),
        ("Presupuesto Disponible", "Ingresos - Gastos", tot_i - tot_g, ""),
    ]
    if rol != "hijo":
        filas_resumen.extend([
            ("Gastos Familiares (50% / 50%)", "División mitad Papá / mitad Mamá", balance.get("total_familiar_50", 0.0), ""),
            ("Categoría Fija: Princesa", "División entre 3 (1/3 Hijo)", balance.get("total_princesa", 0.0), f"Cargo a deuda Hijo: {fmt_mxn(balance.get('tercio_hijo_princesa', 0.0))}"),
            ("Préstamos pagados por Papá", "A reembolsar por Esposa", balance.get("total_prestamo_papa", 0.0), ""),
            ("Préstamos pagados por Esposa", "A reembolsar por Papá", balance.get("total_prestamo_mama", 0.0), ""),
            ("Saldo Neto de Reembolso", balance.get("resumen_corto", ""), balance.get("abs_neto", 0.0), balance.get("leyenda", "")),
        ])

    for idx, (c1, c2, c3, c4) in enumerate(filas_resumen, start=header_row + 1):
        ws_res.cell(row=idx, column=1, value=c1).font = font_bold if idx in (header_row + 1, header_row + 2, header_row + 3, header_row + len(filas_resumen)) else font_reg
        ws_res.cell(row=idx, column=2, value=c2).font = font_reg
        cell_m = ws_res.cell(row=idx, column=3, value=float(c3))
        cell_m.number_format = fmt_moneda
        cell_m.font = font_bold if idx in (header_row + 1, header_row + 2, header_row + 3, header_row + len(filas_resumen)) else font_reg
        ws_res.cell(row=idx, column=4, value=c4).font = font_reg
        for col_i in range(1, 5):
            cell = ws_res.cell(row=idx, column=col_i)
            cell.border = border_cell
            if idx % 2 == 1:
                cell.fill = fill_zebra

    ws_gas = wb.create_sheet("Detalle de Gastos")
    headers_g = ["Fecha", "Pagó", "Categoría", "Concepto", "Tipo", "Para Quién", "Monto (MXN)", "Nota"]
    ws_gas.append(headers_g)
    for col_i in range(1, len(headers_g) + 1):
        c = ws_gas.cell(row=1, column=col_i)
        c.font = font_head
        c.fill = fill_navy
        c.alignment = Alignment(horizontal="center")
        c.border = border_cell

    for r_idx, g in enumerate(gastos_rows, start=2):
        vals = [
            fmt_fecha_es(g["Fecha"]),
            g["Pago_Por"].upper(),
            g["Categoria"],
            g["Concepto"],
            g["Tipo"].capitalize(),
            g["Para_Quien"].capitalize(),
            float(g["Monto"]),
            g["Nota"] or "-",
        ]
        for c_i, val in enumerate(vals, start=1):
            cell = ws_gas.cell(row=r_idx, column=c_i, value=val)
            cell.font = font_reg
            cell.border = border_cell
            if c_i == 7:
                cell.number_format = fmt_moneda
            if r_idx % 2 == 1:
                cell.fill = fill_zebra

    ws_ing = wb.create_sheet("Ingresos")
    headers_i = ["Fecha", "Persona", "Concepto", "Monto (MXN)"]
    ws_ing.append(headers_i)
    for col_i in range(1, len(headers_i) + 1):
        c = ws_ing.cell(row=1, column=col_i)
        c.font = font_head
        c.fill = fill_navy
        c.alignment = Alignment(horizontal="center")
        c.border = border_cell

    for r_idx, ing in enumerate(ingresos_rows, start=2):
        vals = [fmt_fecha_es(ing["Fecha"]), ing["Persona"].upper(), ing["Concepto"], float(ing["Monto"])]
        for c_i, val in enumerate(vals, start=1):
            cell = ws_ing.cell(row=r_idx, column=c_i, value=val)
            cell.font = font_reg
            cell.border = border_cell
            if c_i == 4:
                cell.number_format = fmt_moneda

    for sheet in wb.worksheets:
        for col in sheet.columns:
            max_len = 0
            col_letter = get_column_letter(col[0].column)
            for cell in col:
                if cell.coordinate in sheet.merged_cells:
                    continue
                val_str = str(cell.value or "")
                if len(val_str) > max_len:
                    max_len = len(val_str)
            sheet.column_dimensions[col_letter].width = max(max_len + 5, 16)

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)

    fecha_str = datetime.now().strftime("%Y-%m-%d")
    return send_file(
        output,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name=f"Corte_Control_Gastos_{fecha_str}.xlsx",
    )


@app.route("/api/deuda_datos", methods=["GET"])
@login_requerido
def api_deuda_datos():
    if session.get("rol") not in ("papa", "hijo"):
        return jsonify({"error": "No autorizado"}), 403

    conn = conectar_db()
    hijo = conn.execute("SELECT id FROM usuarios WHERE usuario = 'hijo'").fetchone()
    deuda_row = conn.execute("SELECT * FROM deuda_hijo WHERE usuario_id = ?", (hijo["id"],)).fetchone()
    movs = [
        dict(r)
        for r in conn.execute(
            "SELECT id, tipo, monto, motivo, fecha FROM movimientos_deuda WHERE deuda_id = ? ORDER BY fecha DESC, id DESC",
            (deuda_row["id"],),
        ).fetchall()
    ]
    conn.close()

    cargos = sum(m["monto"] for m in movs if m["tipo"] == "cargo")
    abonos = sum(m["monto"] for m in movs if m["tipo"] == "abono")
    descuentos = sum(m["monto"] for m in movs if m["tipo"] == "descuento")
    adeudo_total = float(deuda_row["adeudo_base"]) + cargos
    saldo_restante = max(0.0, adeudo_total - abonos - descuentos)

    return jsonify({
        "rol": session.get("rol"),
        "adeudo_base": float(deuda_row["adeudo_base"]),
        "cargos_extra": cargos,
        "adeudo_total": adeudo_total,
        "abonos": abonos,
        "descuentos": descuentos,
        "saldo_restante": saldo_restante,
        "actualizado_en": deuda_row["actualizado_en"],
        "movimientos": movs,
    })


@app.route("/api/deuda_movimiento", methods=["POST"])
@login_requerido
def api_deuda_movimiento():
    if session.get("rol") != "papa":
        return jsonify({"ok": False, "error": "Solo papá puede registrar cargos, abonos o descuentos."}), 403

    datos = request.get_json() or {}
    accion = datos.get("accion")

    conn = conectar_db()
    hijo = conn.execute("SELECT id FROM usuarios WHERE usuario = 'hijo'").fetchone()
    deuda_row = conn.execute("SELECT id FROM deuda_hijo WHERE usuario_id = ?", (hijo["id"],)).fetchone()
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    if accion == "fijar_base":
        try:
            nuevo_base = float(datos.get("adeudo_base", 0))
        except (TypeError, ValueError):
            conn.close()
            return jsonify({"ok": False, "error": "Monto base inválido."}), 400
        conn.execute(
            "UPDATE deuda_hijo SET adeudo_base = ?, actualizado_en = ? WHERE id = ?",
            (nuevo_base, ahora, deuda_row["id"]),
        )
        conn.commit()
        conn.close()
        return jsonify({"ok": True})

    tipo = datos.get("tipo")
    motivo = (datos.get("motivo") or "").strip()
    try:
        monto = float(datos.get("monto", 0))
    except (TypeError, ValueError):
        monto = 0

    if tipo not in ("cargo", "abono", "descuento") or monto <= 0:
        conn.close()
        return jsonify({"ok": False, "error": "Tipo o monto inválido."}), 400

    conn.execute(
        "INSERT INTO movimientos_deuda (deuda_id, tipo, monto, motivo, fecha) VALUES (?, ?, ?, ?, ?)",
        (deuda_row["id"], tipo, monto, motivo, ahora),
    )
    conn.execute("UPDATE deuda_hijo SET actualizado_en = ? WHERE id = ?", (ahora, deuda_row["id"]))
    conn.commit()
    conn.close()
    return jsonify({"ok": True}), 201


if __name__ == "__main__":
    app.run(debug=True, port=5000)
