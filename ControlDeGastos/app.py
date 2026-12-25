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

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "cambia_esta_clave_control_gastos_2026")
DB_NAME = "control_de_gastos.db"
BACKUP_DB_NAME = "respaldo_control_gastos.db"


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
            nombre TEXT UNIQUE NOT NULL
        )
    """)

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

    # Migración segura por si ya existía conceptos sin columna 'activo'
    cols_cp = [c[1] for c in cursor.execute("PRAGMA table_info(conceptos)").fetchall()]
    if "activo" not in cols_cp:
        cursor.execute("ALTER TABLE conceptos ADD COLUMN activo INTEGER NOT NULL DEFAULT 1")

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS gastos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            usuario_id INTEGER NOT NULL,
            concepto_id INTEGER NOT NULL,
            monto REAL NOT NULL,
            fecha TEXT NOT NULL,
            nota TEXT DEFAULT '',
            FOREIGN KEY (usuario_id) REFERENCES usuarios (id),
            FOREIGN KEY (concepto_id) REFERENCES conceptos (id)
        )
    """)

    # Nueva tabla: Ingresos para cálculo de presupuesto
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS ingresos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            usuario_id INTEGER NOT NULL,
            concepto TEXT NOT NULL,
            monto REAL NOT NULL,
            fecha TEXT NOT NULL,
            FOREIGN KEY (usuario_id) REFERENCES usuarios (id)
        )
    """)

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
            FOREIGN KEY (deuda_id) REFERENCES deuda_hijo (id)
        )
    """)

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

    categorias_conceptos = {
        "Entretenimiento": ["Cine", "Patinar", "Teatro", "Conciertos", "Renta de película", "HBO"],
        "Gustos o antojos": ["Refrescos", "Galletas", "Sopas Maruchan", "Pan dulce"],
        "Despensa / Comida": ["Carne", "Pollo", "Verduras", "Tortillas", "Leche"],
        "Gastos extras": ["Relojes", "Pulseras", "Micas", "Temu", "Pilas", "Propinas", "Taxis", "Didi"],
    }
    for cat, conceptos in categorias_conceptos.items():
        cursor.execute("INSERT OR IGNORE INTO categorias (nombre) VALUES (?)", (cat,))
        cursor.execute("SELECT id FROM categorias WHERE nombre = ?", (cat,))
        cat_id = cursor.fetchone()["id"]
        for c in conceptos:
            cursor.execute(
                "INSERT OR IGNORE INTO conceptos (categoria_id, nombre, activo) VALUES (?, ?, 1)",
                (cat_id, c),
            )

    cursor.execute("SELECT id FROM usuarios WHERE usuario = 'hijo'")
    hijo = cursor.fetchone()
    if hijo:
        cursor.execute("SELECT id FROM deuda_hijo WHERE usuario_id = ?", (hijo["id"],))
        if not cursor.fetchone():
            cursor.execute(
                "INSERT INTO deuda_hijo (usuario_id, adeudo_base, actualizado_en) VALUES (?, 0.0, ?)",
                (hijo["id"], datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
            )

    conn.commit()
    conn.close()


init_db()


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


# --- RESPALDO AUTOMÁTICO CADA 5 MINUTOS CON ACTIVIDAD Y CHEQUEO DE CAPACIDAD ---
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

    # Aviso si pasa de 5,000 registros o 15 MB para descargar Excel y limpiar si se desea
    aviso_capacidad = total_registros >= 5000 or tamano_mb >= 15.0
    hoy = datetime.now()
    # Aviso semanal (viernes, sábado o domingo)
    es_cierre_semanal = hoy.weekday() in (4, 5, 6)

    return jsonify({
        "ok": True,
        "hora_respaldo": hoy.strftime("%H:%M:%S"),
        "total_registros": total_registros,
        "aviso_capacidad": aviso_capacidad,
        "es_cierre_semanal": es_cierre_semanal,
    })


# --- CATEGORÍAS Y CONCEPTOS (AGREGAR Y QUITAR) ---
@app.route("/api/catalogo_gastos", methods=["GET"])
@login_requerido
def api_catalogo_gastos():
    conn = conectar_db()
    categorias = conn.execute("SELECT id, nombre FROM categorias ORDER BY id").fetchall()
    conceptos = conn.execute("SELECT id, categoria_id, nombre FROM conceptos WHERE activo = 1 ORDER BY nombre").fetchall()
    usuarios = []
    if session.get("rol") == "papa":
        usuarios = [dict(r) for r in conn.execute("SELECT id, usuario, rol FROM usuarios ORDER BY id").fetchall()]
    conn.close()

    por_cat = {c["id"]: {"id": c["id"], "nombre": c["nombre"], "conceptos": []} for c in categorias}
    for cp in conceptos:
        if cp["categoria_id"] in por_cat:
            por_cat[cp["categoria_id"]]["conceptos"].append(dict(cp))

    return jsonify({
        "rol": session.get("rol"),
        "user_id": session.get("user_id"),
        "categorias": list(por_cat.values()),
        "usuarios": usuarios,
    })


@app.route("/api/categorias", methods=["POST"])
@login_requerido
def api_crear_categoria():
    datos = request.get_json() or {}
    nombre = (datos.get("nombre") or "").strip()
    if not nombre:
        return jsonify({"ok": False, "error": "El nombre de la categoría es obligatorio."}), 400

    conn = conectar_db()
    try:
        cur = conn.execute("INSERT INTO categorias (nombre) VALUES (?)", (nombre,))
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
        # Lo ocultamos (activo=0) para no perder el historial en los reportes y gráficas
        conn.execute("UPDATE conceptos SET activo = 0 WHERE id = ?", (concepto_id,))
    else:
        conn.execute("DELETE FROM conceptos WHERE id = ?", (concepto_id,))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


# --- CÁLCULO DE ESTADO DE PRESUPUESTO ---
def evaluar_presupuesto_usuario(conn, usuario_id):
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
    alerta_presupuesto = None

    if total_ingresos <= 0:
        alerta_presupuesto = "Aún no registras ingresos este mes. Llevas $" + f"{total_gastos:.2f} gastados."
    else:
        pct_usado = (total_gastos / total_ingresos) * 100
        if disponible < 0:
            alerta_presupuesto = f"¡ALERTA! Te pasaste del presupuesto por ${abs(disponible):.2f} este mes."
        elif pct_usado >= 80:
            alerta_presupuesto = f"¡Cuidado! Ya usaste el {pct_usado:.0f}% de tus ingresos. Solo te quedan ${disponible:.2f}."
        elif pct_usado >= 60:
            alerta_presupuesto = f"Atención: llevas {pct_usado:.0f}% gastado. Presupuesto restante: ${disponible:.2f}."
        else:
            alerta_presupuesto = f"Presupuesto saludable: te quedan ${disponible:.2f} disponibles ({100 - pct_usado:.0f}%)."

    return {
        "ingresos_mes": float(total_ingresos),
        "gastos_mes": float(total_gastos),
        "disponible": disponible,
        "alerta_presupuesto": alerta_presupuesto,
    }


# --- GUARDADO INMEDIATO DE UN GASTO (AUTO-SAVE) ---
@app.route("/api/gasto_unico", methods=["POST"])
@login_requerido
def api_gasto_unico():
    datos = request.get_json() or {}
    fecha = (datos.get("fecha") or datetime.now().strftime("%Y-%m-%d")).strip()
    nota = (datos.get("nota") or "").strip()

    try:
        concepto_id = int(datos["concepto_id"])
        monto = float(datos["monto"])
    except (KeyError, TypeError, ValueError):
        return jsonify({"ok": False, "error": "Monto inválido."}), 400

    if monto <= 0:
        return jsonify({"ok": False, "error": "El monto debe ser mayor a 0."}), 400

    usuario_objetivo = session["user_id"]
    if session.get("rol") == "papa" and datos.get("usuario_id"):
        usuario_objetivo = int(datos["usuario_id"])

    conn = conectar_db()
    cp = conn.execute("SELECT nombre FROM conceptos WHERE id = ?", (concepto_id,)).fetchone()
    if not cp:
        conn.close()
        return jsonify({"ok": False, "error": "Concepto no encontrado."}), 404

    cur = conn.execute(
        "INSERT INTO gastos (usuario_id, concepto_id, monto, fecha, nota) VALUES (?, ?, ?, ?, ?)",
        (usuario_objetivo, concepto_id, monto, fecha, nota),
    )
    gasto_id = cur.lastrowid
    estado_pres = evaluar_presupuesto_usuario(conn, usuario_objetivo)
    conn.commit()
    conn.close()

    return jsonify({
        "ok": True,
        "gasto_id": gasto_id,
        "concepto": cp["nombre"],
        "monto": monto,
        "presupuesto": estado_pres,
    }), 201


@app.route("/api/gastos/<int:gasto_id>", methods=["DELETE"])
@login_requerido
def api_deshacer_gasto(gasto_id):
    conn = conectar_db()
    if session.get("rol") == "papa":
        conn.execute("DELETE FROM gastos WHERE id = ?", (gasto_id,))
    else:
        conn.execute("DELETE FROM gastos WHERE id = ? AND usuario_id = ?", (gasto_id, session["user_id"]))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


# --- INGRESOS ---
@app.route("/api/ingresos", methods=["GET", "POST"])
@login_requerido
def api_ingresos():
    conn = conectar_db()
    rol = session.get("rol")
    user_id = session.get("user_id")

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
            "INSERT INTO ingresos (usuario_id, concepto, monto, fecha) VALUES (?, ?, ?, ?)",
            (usuario_objetivo, concepto, monto, fecha),
        )
        estado_pres = evaluar_presupuesto_usuario(conn, usuario_objetivo)
        conn.commit()
        conn.close()
        return jsonify({"ok": True, "presupuesto": estado_pres}), 201

    # GET: listar últimos ingresos del mes
    inicio_mes = datetime.now().date().replace(day=1).strftime("%Y-%m-%d")
    if rol == "papa":
        rows = conn.execute(
            """
            SELECT i.id, u.usuario AS persona, i.concepto, i.monto, i.fecha
            FROM ingresos i JOIN usuarios u ON i.usuario_id = u.id
            WHERE i.fecha >= ? ORDER BY i.fecha DESC, i.id DESC
            """,
            (inicio_mes,),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT i.id, u.usuario AS persona, i.concepto, i.monto, i.fecha
            FROM ingresos i JOIN usuarios u ON i.usuario_id = u.id
            WHERE i.fecha >= ? AND i.usuario_id = ? ORDER BY i.fecha DESC, i.id DESC
            """,
            (inicio_mes, user_id),
        ).fetchall()

    estado_pres = evaluar_presupuesto_usuario(conn, user_id)
    conn.close()
    return jsonify({
        "ingresos": [dict(r) for r in rows],
        "presupuesto": estado_pres,
    })


# --- PANEL Y ANÁLISIS INTELIGENTE ---
@app.route("/api/dashboard_datos", methods=["GET"])
@login_requerido
def api_dashboard_datos():
    periodo = request.args.get("periodo", "mes")
    persona = request.args.get("persona", "todos")
    hoy = datetime.now().date()

    if periodo == "dia":
        fecha_inicio = hoy.strftime("%Y-%m-%d")
    elif periodo == "semana":
        fecha_inicio = (hoy - timedelta(days=hoy.weekday())).strftime("%Y-%m-%d")
    else:
        fecha_inicio = hoy.replace(day=1).strftime("%Y-%m-%d")

    conn = conectar_db()
    rol = session.get("rol")
    user_id = session.get("user_id")

    filtro_usuario_sql = ""
    params = [fecha_inicio]

    if rol != "papa":
        filtro_usuario_sql = " AND g.usuario_id = ?"
        params.append(user_id)
    elif persona != "todos":
        filtro_usuario_sql = " AND g.usuario_id = ?"
        params.append(int(persona))

    por_categoria = [
        dict(r)
        for r in conn.execute(
            f"""
            SELECT c.nombre AS categoria, COALESCE(SUM(g.monto), 0) AS total
            FROM gastos g
            JOIN conceptos cp ON g.concepto_id = cp.id
            JOIN categorias c ON cp.categoria_id = c.id
            WHERE g.fecha >= ? {filtro_usuario_sql}
            GROUP BY c.id, c.nombre
            ORDER BY total DESC
            """,
            params,
        ).fetchall()
    ]

    # Para papá siempre mostramos el desglose de los 3 perfiles en la gráfica/tabla de personas
    if rol == "papa":
        por_persona = [
            dict(r)
            for r in conn.execute(
                """
                SELECT u.id, u.usuario AS persona,
                       COALESCE((SELECT SUM(g.monto) FROM gastos g WHERE g.usuario_id = u.id AND g.fecha >= ?), 0) AS total_gastos,
                       COALESCE((SELECT SUM(i.monto) FROM ingresos i WHERE i.usuario_id = u.id AND i.fecha >= ?), 0) AS total_ingresos
                FROM usuarios u
                ORDER BY u.id
                """,
                (fecha_inicio, fecha_inicio),
            ).fetchall()
        ]
    else:
        por_persona = [
            dict(r)
            for r in conn.execute(
                """
                SELECT u.id, u.usuario AS persona,
                       COALESCE((SELECT SUM(g.monto) FROM gastos g WHERE g.usuario_id = u.id AND g.fecha >= ?), 0) AS total_gastos,
                       COALESCE((SELECT SUM(i.monto) FROM ingresos i WHERE i.usuario_id = u.id AND i.fecha >= ?), 0) AS total_ingresos
                FROM usuarios u
                WHERE u.id = ?
                """,
                (fecha_inicio, fecha_inicio, user_id),
            ).fetchall()
        ]

    # Últimos movimientos detallados (para que papá vea exactamente en qué gastó esposa e hijo)
    ultimos_gastos = [
        dict(r)
        for r in conn.execute(
            f"""
            SELECT g.id, u.usuario AS persona, c.nombre AS categoria, cp.nombre AS concepto, g.monto, g.fecha, g.nota
            FROM gastos g
            JOIN usuarios u ON g.usuario_id = u.id
            JOIN conceptos cp ON g.concepto_id = cp.id
            JOIN categorias c ON cp.categoria_id = c.id
            WHERE g.fecha >= ? {filtro_usuario_sql}
            ORDER BY g.fecha DESC, g.id DESC
            LIMIT 40
            """,
            params,
        ).fetchall()
    ]

    # 1) Comparativa mes actual vs mes anterior + detección de GASTOS HORMIGA
    # (Gastos hormiga = compras pequeñas <= $120 repetidas varias veces en el mes o fugas nuevas en antojos/extras)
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

    comparativa_rows = conn.execute(
        f"""
        SELECT c.nombre AS categoria,
               COALESCE(SUM(CASE WHEN g.fecha BETWEEN ? AND ? THEN g.monto ELSE 0 END), 0) AS mes_anterior,
               COALESCE(SUM(CASE WHEN g.fecha >= ? THEN g.monto ELSE 0 END), 0) AS mes_actual
        FROM categorias c
        LEFT JOIN conceptos cp ON cp.categoria_id = c.id
        LEFT JOIN gastos g ON g.concepto_id = cp.id {filtro_mes_sql}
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
            motivo_alerta = "Fuga nueva (mes pasado $0)"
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

    # Gastos hormiga del mes (compras individuales <= $120 que se repiten >= 2 veces en el mes)
    hormiga_rows = conn.execute(
        f"""
        SELECT cp.nombre AS concepto, c.nombre AS categoria, COUNT(g.id) AS veces, SUM(g.monto) AS total_acumulado
        FROM gastos g
        JOIN conceptos cp ON g.concepto_id = cp.id
        JOIN categorias c ON cp.categoria_id = c.id
        WHERE g.fecha >= ? AND g.monto <= 120 {filtro_usuario_sql}
        GROUP BY cp.id, cp.nombre, c.nombre
        HAVING COUNT(g.id) >= 2
        ORDER BY total_acumulado DESC
        """,
        [inicio_mes_actual.strftime("%Y-%m-%d")] + params[1:],
    ).fetchall()

    gastos_hormiga = [
        {
            "concepto": r["concepto"],
            "categoria": r["categoria"],
            "veces": r["veces"],
            "total": float(r["total_acumulado"]),
            "consejo": f"Llevas {r['veces']} compras pequeñas de {r['concepto']} que ya suman ${float(r['total_acumulado']):.2f} en el mes."
        }
        for r in hormiga_rows
    ]

    # 2) Análisis de subida de precios con recomendación práctica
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
                    "recomendacion": f"Oye, este mes subió el costo de {nombre_cp} (+{pct:.0f}%, de ${prom_previo:.2f} a ${ultimo:.2f}). Conviene buscar otro proveedor o comparar opciones."
                })

    # Presupuesto global o del usuario seleccionado
    if rol == "papa" and persona == "todos":
        tot_ing = conn.execute("SELECT COALESCE(SUM(monto), 0) FROM ingresos WHERE fecha >= ?", (fecha_inicio,)).fetchone()[0]
        tot_gas = conn.execute("SELECT COALESCE(SUM(monto), 0) FROM gastos WHERE fecha >= ?", (fecha_inicio,)).fetchone()[0]
        presupuesto_info = {
            "ingresos": float(tot_ing),
            "gastos": float(tot_gas),
            "disponible": float(tot_ing) - float(tot_gas),
        }
    else:
        uid_pres = int(persona) if (rol == "papa" and persona != "todos") else user_id
        tot_ing = conn.execute("SELECT COALESCE(SUM(monto), 0) FROM ingresos WHERE usuario_id = ? AND fecha >= ?", (uid_pres, fecha_inicio)).fetchone()[0]
        tot_gas = conn.execute("SELECT COALESCE(SUM(monto), 0) FROM gastos WHERE usuario_id = ? AND fecha >= ?", (uid_pres, fecha_inicio)).fetchone()[0]
        presupuesto_info = {
            "ingresos": float(tot_ing),
            "gastos": float(tot_gas),
            "disponible": float(tot_ing) - float(tot_gas),
        }

    usuarios = []
    if rol == "papa":
        usuarios = [dict(r) for r in conn.execute("SELECT id, usuario FROM usuarios ORDER BY id").fetchall()]

    conn.close()

    return jsonify({
        "rol": rol,
        "usuarios": usuarios,
        "presupuesto": presupuesto_info,
        "por_categoria": por_categoria,
        "por_persona": por_persona,
        "ultimos_gastos": ultimos_gastos,
        "comparativa": comparativa,
        "gastos_hormiga": gastos_hormiga,
        "precios_subiendo": precios_subiendo,
    })


# --- EXPORTAR REPORTE SEMANAL / COMPLETO A EXCEL ---
@app.route("/api/exportar_excel", methods=["GET"])
@login_requerido
def api_exportar_excel():
    if pd is None:
        return jsonify({"ok": False, "error": "Falta instalar pandas y openpyxl."}), 500

    conn = conectar_db()
    rol = session.get("rol")
    user_id = session.get("user_id")

    if rol == "papa":
        gastos_rows = conn.execute(
            """
            SELECT g.id AS ID, u.usuario AS Persona, c.nombre AS Categoria, cp.nombre AS Concepto,
                   g.monto AS Monto, g.fecha AS Fecha, g.nota AS Nota
            FROM gastos g
            JOIN usuarios u ON g.usuario_id = u.id
            JOIN conceptos cp ON g.concepto_id = cp.id
            JOIN categorias c ON cp.categoria_id = c.id
            ORDER BY g.fecha DESC, g.id DESC
            """
        ).fetchall()
        ingresos_rows = conn.execute(
            """
            SELECT i.id AS ID, u.usuario AS Persona, i.concepto AS Concepto, i.monto AS Monto, i.fecha AS Fecha
            FROM ingresos i JOIN usuarios u ON i.usuario_id = u.id
            ORDER BY i.fecha DESC, i.id DESC
            """
        ).fetchall()
    else:
        gastos_rows = conn.execute(
            """
            SELECT g.id AS ID, u.usuario AS Persona, c.nombre AS Categoria, cp.nombre AS Concepto,
                   g.monto AS Monto, g.fecha AS Fecha, g.nota AS Nota
            FROM gastos g
            JOIN usuarios u ON g.usuario_id = u.id
            JOIN conceptos cp ON g.concepto_id = cp.id
            JOIN categorias c ON cp.categoria_id = c.id
            WHERE g.usuario_id = ?
            ORDER BY g.fecha DESC, g.id DESC
            """,
            (user_id,),
        ).fetchall()
        ingresos_rows = conn.execute(
            """
            SELECT i.id AS ID, u.usuario AS Persona, i.concepto AS Concepto, i.monto AS Monto, i.fecha AS Fecha
            FROM ingresos i JOIN usuarios u ON i.usuario_id = u.id
            WHERE i.usuario_id = ?
            ORDER BY i.fecha DESC, i.id DESC
            """,
            (user_id,),
        ).fetchall()

    conn.close()

    df_gastos = pd.DataFrame([dict(r) for r in gastos_rows]) if gastos_rows else pd.DataFrame(columns=["ID", "Persona", "Categoria", "Concepto", "Monto", "Fecha", "Nota"])
    df_ingresos = pd.DataFrame([dict(r) for r in ingresos_rows]) if ingresos_rows else pd.DataFrame(columns=["ID", "Persona", "Concepto", "Monto", "Fecha"])

    tot_g = float(df_gastos["Monto"].sum()) if not df_gastos.empty else 0.0
    tot_i = float(df_ingresos["Monto"].sum()) if not df_ingresos.empty else 0.0
    df_resumen = pd.DataFrame([
        {"Concepto": "Total Ingresos", "Monto ($)": tot_i},
        {"Concepto": "Total Gastos", "Monto ($)": tot_g},
        {"Concepto": "Balance / Presupuesto Restante", "Monto ($)": tot_i - tot_g},
    ])

    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df_resumen.to_excel(writer, sheet_name="Resumen Presupuesto", index=False)
        df_gastos.to_excel(writer, sheet_name="Gastos", index=False)
        df_ingresos.to_excel(writer, sheet_name="Ingresos", index=False)
    output.seek(0)

    fecha_str = datetime.now().strftime("%Y-%m-%d")
    return send_file(
        output,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name=f"Reporte_Control_Gastos_{fecha_str}.xlsx",
    )


# --- DEUDA DEL HIJO ---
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