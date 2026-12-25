let huboActividad = false;

function initThemeSwitcher() {
    const saved = localStorage.getItem('cg_theme') || '1';
    aplicarTema(saved);
}

function aplicarTema(themeId) {
    document.body.setAttribute('data-theme', themeId);
    localStorage.setItem('cg_theme', themeId);
    document.querySelectorAll('.theme-pill').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.themeBtn === themeId);
    });
}

function notificar(titulo, detalle = '', esAlerta = false, gastoIdParaDeshacer = null) {
    let cont = document.getElementById('toast-container');
    if (!cont) {
        cont = document.createElement('div');
        cont.id = 'toast-container';
        cont.className = 'toast-container';
        document.body.appendChild(cont);
    }

    const card = document.createElement('div');
    card.className = `toast-card ${esAlerta ? 'warn' : ''}`;
    const btnDeshacer = gastoIdParaDeshacer
        ? `<div style="margin-top:8px;"><button type="button" class="btn-danger-sm" onclick="deshacerGasto(${gastoIdParaDeshacer}, this)">Deshacer cargo</button></div>`
        : '';

    card.innerHTML = `
        <strong>${titulo}</strong>
        ${detalle ? `<div style="margin-top:4px; color:var(--muted); font-size:0.84rem;">${detalle}</div>` : ''}
        ${btnDeshacer}
    `;
    cont.appendChild(card);

    setTimeout(() => {
        if (card.parentNode) card.remove();
    }, 6500);
}

async function deshacerGasto(gastoId, btn) {
    const res = await fetch(`/api/gastos/${gastoId}`, { method: 'DELETE' });
    const data = await res.json();
    if (data.ok) {
        if (btn && btn.closest('.toast-card')) btn.closest('.toast-card').remove();
        notificar('Cargo cancelado', 'Se eliminó el registro.');
        cargarIngresosYPresupuesto();
    }
}

// Respaldo automático cada 5 minutos mientras haya actividad
setInterval(async () => {
    if (!huboActividad) return;
    huboActividad = false;
    try {
        const res = await fetch('/api/ping_respaldo', { method: 'POST' });
        const data = await res.json();
        if (data.ok && data.aviso_capacidad) {
            notificar(
                'Aviso de capacidad de base de datos',
                `Llevas ${data.total_registros} registros. Descarga tu respaldo en Excel desde el Panel.`,
                true
            );
        }
    } catch (e) {}
}, 5 * 60 * 1000);

['click', 'keydown', 'change'].forEach(ev => {
    document.addEventListener(ev, () => { huboActividad = true; });
});

function abrirModalPassword() {
    document.getElementById('msg-password').innerText = '';
    document.getElementById('modal-password').style.display = 'flex';
}

function cerrarModalPassword() {
    document.getElementById('modal-password').style.display = 'none';
    document.getElementById('pwd-actual').value = '';
    document.getElementById('pwd-nueva').value = '';
}

async function guardarNuevaPassword() {
    const actual = document.getElementById('pwd-actual').value;
    const nueva = document.getElementById('pwd-nueva').value;
    const msg = document.getElementById('msg-password');

    const res = await fetch('/api/cambiar_password', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ actual, nueva })
    });
    const data = await res.json();
    if (data.ok) {
        msg.innerText = 'Contraseña actualizada.';
        setTimeout(cerrarModalPassword, 900);
    } else {
        msg.innerText = data.error || 'No se pudo actualizar.';
    }
}

async function cargarIngresosYPresupuesto() {
    const bannerPres = document.getElementById('banner-presupuesto');
    const tbodyIng = document.getElementById('tbody-ingresos');
    if (!bannerPres && !tbodyIng) return;

    const res = await fetch('/api/ingresos');
    const data = await res.json();

    if (bannerPres && data.presupuesto) {
        const p = data.presupuesto;
        bannerPres.innerHTML = `
            <strong>Ingresos del mes:</strong> $${p.ingresos_mes.toFixed(2)} &nbsp;|&nbsp;
            <strong>Gastado:</strong> $${p.gastos_mes.toFixed(2)} &nbsp;|&nbsp;
            <strong>Disponible:</strong> $${p.disponible.toFixed(2)}
            <div style="margin-top:4px; font-weight:700;">${p.alerta_presupuesto}</div>
        `;
    }

    if (tbodyIng) {
        if (!data.ingresos.length) {
            tbodyIng.innerHTML = '<tr><td colspan="4" style="color:var(--muted);">Aún no registras ingresos este mes.</td></tr>';
        } else {
            tbodyIng.innerHTML = data.ingresos.map(i => `
                <tr>
                    <td>${i.fecha}</td>
                    <td>${i.persona.toUpperCase()}</td>
                    <td>${i.concepto}</td>
                    <td><strong>$${Number(i.monto).toFixed(2)}</strong></td>
                </tr>
            `).join('');
        }
    }
}

async function registrarIngreso() {
    const concepto = document.getElementById('ing-concepto').value.trim();
    const monto = parseFloat(document.getElementById('ing-monto').value);
    const fecha = document.getElementById('fecha-gasto').value;
    const selPersona = document.getElementById('select-persona');
    const usuarioId = selPersona ? selPersona.value : null;

    if (!concepto || !(monto > 0)) {
        notificar('Datos incompletos', 'Escribe el concepto y un monto mayor a $0.', true);
        return;
    }

    const res = await fetch('/api/ingresos', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ concepto, monto, fecha, usuario_id: usuarioId })
    });
    const data = await res.json();
    if (data.ok) {
        document.getElementById('ing-concepto').value = '';
        document.getElementById('ing-monto').value = '';
        notificar('Ingreso registrado', `${concepto}: +$${monto.toFixed(2)}`);
        cargarIngresosYPresupuesto();
    } else {
        notificar('Error', data.error || 'No se pudo guardar.', true);
    }
}

async function cargarCatalogoCaptura() {
    const cont = document.getElementById('contenedor-categorias');
    if (!cont) return;

    const fechaInput = document.getElementById('fecha-gasto');
    if (fechaInput && !fechaInput.value) {
        fechaInput.value = new Date().toISOString().split('T')[0];
    }

    const res = await fetch('/api/catalogo_gastos');
    const data = await res.json();

    const selPersona = document.getElementById('select-persona');
    if (selPersona && data.rol === 'papa' && selPersona.options.length === 0) {
        selPersona.innerHTML = data.usuarios
            .map(u => `<option value="${u.id}">${u.usuario.toUpperCase()}</option>`)
            .join('');
    }

    cont.innerHTML = '';
    data.categorias.forEach(cat => {
        const filas = cat.conceptos.map(cp => `
            <div class="concepto-row">
                <strong>${cp.nombre}</strong>
                <input type="number" min="0" step="0.01" placeholder="$ 0.00"
                       class="input-monto" data-concepto-id="${cp.id}"
                       onchange="autoguardarGastoFila(this)">
                <input type="text" placeholder="Nota opcional (ej. 1 kg)" class="input-nota" data-concepto-id="${cp.id}">
                <button type="button" class="btn-danger-sm" title="Quitar concepto" onclick="eliminarConcepto(${cp.id})">Quitar</button>
            </div>
        `).join('');

        const btnEliminarCat = data.rol === 'papa'
            ? `<button type="button" class="btn-danger-sm" onclick="eliminarCategoria(${cat.id})">Quitar categoría</button>`
            : '';

        cont.innerHTML += `
            <div class="card">
                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:10px;">
                    <div style="display:flex; align-items:center; gap:8px;">
                        <h3 style="margin:0;">${cat.nombre}</h3>
                        ${btnEliminarCat}
                    </div>
                    <div style="display:flex; gap:6px;">
                        <input type="text" id="nuevo-cp-${cat.id}" placeholder="Nuevo concepto..." style="width:170px;">
                        <button type="button" class="btn-outline" onclick="agregarConcepto(${cat.id})">+ Concepto</button>
                    </div>
                </div>
                ${filas || '<p style="color:var(--muted);">Sin conceptos activos.</p>'}
            </div>
        `;
    });
}

// Guardado inmediato en cuanto se captura el monto y se confirma/sale del campo
async function autoguardarGastoFila(inputEl) {
    const monto = parseFloat(inputEl.value);
    if (!(monto > 0)) return;

    const conceptoId = parseInt(inputEl.dataset.conceptoId, 10);
    const notaEl = document.querySelector(`.input-nota[data-concepto-id="${conceptoId}"]`);
    const nota = notaEl ? notaEl.value.trim() : '';
    const fecha = document.getElementById('fecha-gasto').value;
    const selPersona = document.getElementById('select-persona');
    const usuarioId = selPersona ? selPersona.value : null;

    // Limpiar de inmediato para evitar doble registro si vuelve a enfocar
    inputEl.value = '';
    if (notaEl) notaEl.value = '';

    const res = await fetch('/api/gasto_unico', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ concepto_id: conceptoId, monto, fecha, nota, usuario_id: usuarioId })
    });
    const data = await res.json();
    if (data.ok) {
        const alertaPres = data.presupuesto ? data.presupuesto.alerta_presupuesto : '';
        const esWarn = alertaPres.includes('ALERTA') || alertaPres.includes('Cuidado');
        notificar(
            `Cargo registrado: ${data.concepto} ($${Number(data.monto).toFixed(2)})`,
            alertaPres,
            esWarn,
            data.gasto_id
        );
        cargarIngresosYPresupuesto();
    } else {
        notificar('Error al registrar', data.error || 'No se pudo guardar.', true);
    }
}

async function agregarCategoria() {
    const input = document.getElementById('nueva-categoria-nombre');
    const nombre = (input.value || '').trim();
    if (!nombre) return;

    const res = await fetch('/api/categorias', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ nombre })
    });
    const data = await res.json();
    if (data.ok) {
        input.value = '';
        notificar('Categoría agregada', nombre);
        await cargarCatalogoCaptura();
    } else {
        notificar('Aviso', data.error || 'No se pudo agregar.', true);
    }
}

async function eliminarCategoria(catId) {
    if (!confirm('¿Quitar esta categoría?')) return;
    const res = await fetch(`/api/categorias/${catId}`, { method: 'DELETE' });
    const data = await res.json();
    if (data.ok) {
        notificar('Categoría eliminada', '');
        await cargarCatalogoCaptura();
    } else {
        notificar('No se pudo eliminar', data.error || 'Error.', true);
    }
}

async function agregarConcepto(categoriaId) {
    const input = document.getElementById(`nuevo-cp-${categoriaId}`);
    const nombre = (input.value || '').trim();
    if (!nombre) return;

    const res = await fetch('/api/conceptos', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ categoria_id: categoriaId, nombre })
    });
    const data = await res.json();
    if (data.ok) {
        input.value = '';
        notificar('Concepto agregado', nombre);
        await cargarCatalogoCaptura();
    } else {
        notificar('Aviso', data.error || 'No se pudo agregar.', true);
    }
}

async function eliminarConcepto(conceptoId) {
    const res = await fetch(`/api/conceptos/${conceptoId}`, { method: 'DELETE' });
    const data = await res.json();
    if (data.ok) {
        notificar('Concepto quitado de la lista', '');
        await cargarCatalogoCaptura();
    }
}

document.addEventListener('DOMContentLoaded', () => {
    initThemeSwitcher();
    cargarCatalogoCaptura();
    cargarIngresosYPresupuesto();
});