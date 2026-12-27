let huboActividad = false;

function formatoMXN(valor) {
    const num = Number(valor || 0);
    return '$' + num.toLocaleString('es-MX', {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2
    }) + ' MXN';
}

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
        notificar('Cargo cancelado', 'Se eliminó el registro y se actualizaron los marcadores.');
        cargarIngresosYPresupuesto();
        cargarEstadoCorte();
    }
}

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

async function cargarEstadoCorte() {
    const etq = document.getElementById('etiqueta-periodo-corte');
    const ley = document.getElementById('leyenda-cierre-corte');
    if (!etq && !ley) return;

    const res = await fetch('/api/corte_actual');
    const data = await res.json();
    if (!data.ok) return;

    if (etq) etq.innerText = data.periodo_texto;
    const esPareja = data.rol !== 'hijo' && data.balance && data.balance.mostrar_prestamo !== false;
    if (ley) {
        if (!esPareja) {
            ley.innerText = '';
            ley.style.display = 'none';
        } else {
            ley.style.display = 'block';
            ley.innerText = data.corte && data.corte.estado === 'cerrado'
                ? `CORTE CERRADO · ${data.balance.leyenda}`
                : `Marcador actual: ${data.balance.leyenda}`;
        }
    }
}

async function iniciarCorte() {
    const fechaInput = document.getElementById('fecha-gasto');
    const fechaInicio = fechaInput && fechaInput.value ? fechaInput.value : new Date().toISOString().split('T')[0];
    if (!confirm(`¿Iniciar nuevo corte a partir del ${fechaInicio}?`)) return;

    const res = await fetch('/api/corte/iniciar', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ fecha_inicio: fechaInicio })
    });
    const data = await res.json();
    if (data.ok) {
        notificar('Nuevo corte iniciado', data.periodo_texto);
        await cargarEstadoCorte();
        await cargarIngresosYPresupuesto();
        if (typeof cargarDashboard === 'function' && document.getElementById('filtro-periodo')) {
            cargarDashboard();
        }
    }
}

async function finalizarCorte() {
    const fechaInput = document.getElementById('fecha-gasto');
    const fechaFin = fechaInput && fechaInput.value ? fechaInput.value : new Date().toISOString().split('T')[0];
    if (!confirm(`¿Finalizar el corte actual con fecha ${fechaFin}?`)) return;

    const res = await fetch('/api/corte/finalizar', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ fecha_fin: fechaFin })
    });
    const data = await res.json();
    if (data.ok) {
        const esPareja = data.rol !== 'hijo' && data.balance && data.balance.mostrar_prestamo !== false;
        const ley = esPareja ? ` — ${data.balance.leyenda}` : '';
        notificar('Corte finalizado', `${data.periodo_texto}${ley}`);
        await cargarEstadoCorte();
        if (typeof cargarDashboard === 'function' && document.getElementById('filtro-periodo')) {
            cargarDashboard();
        }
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
        const bal = data.balance_corte || {};
        const esPareja = data.rol !== 'hijo' && bal.mostrar_prestamo !== false;
        const badgePrestamo = esPareja
            ? `<div style="background:var(--surface-2); padding:4px 10px; border-radius:8px; border:1px solid var(--accent); font-weight:800;">
                   💱 Préstamo / Reembolso: ${bal.leyenda || '$0.00 MXN'}
               </div>`
            : '';

        bannerPres.innerHTML = `
            <div style="display:flex; flex-wrap:wrap; justify-content:space-between; gap:10px;">
                <div>
                    <strong>Ingresos:</strong> ${formatoMXN(p.ingresos_mes)} &nbsp;|&nbsp;
                    <strong>Gastado:</strong> ${formatoMXN(p.gastos_mes)} (${p.pct_usado}%) &nbsp;|&nbsp;
                    <strong>Disponible:</strong> ${formatoMXN(p.disponible)}
                </div>
                ${badgePrestamo}
            </div>
            <div style="margin-top:6px; font-weight:700;">${p.alerta_presupuesto}</div>
        `;
    }

    if (tbodyIng) {
        if (!data.ingresos.length) {
            tbodyIng.innerHTML = '<tr><td colspan="4" style="color:var(--muted);">Aún no registras ingresos en este corte.</td></tr>';
        } else {
            tbodyIng.innerHTML = data.ingresos.map(i => `
                <tr>
                    <td>${i.fecha}</td>
                    <td>${i.persona.toUpperCase()}</td>
                    <td>${i.concepto}</td>
                    <td><strong>${formatoMXN(i.monto)}</strong></td>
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
        notificar('Ingreso registrado', `${concepto}: +${formatoMXN(monto)}`);
        cargarIngresosYPresupuesto();
    } else {
        notificar('Error', data.error || 'No se pudo guardar.', true);
    }
}

function cambiarAlcanceFila(selectEl) {
    const cpId = selectEl.dataset.conceptoId;
    const selBenef = document.querySelector(`.select-benef[data-concepto-id="${cpId}"]`);
    if (!selBenef) return;
    if (selectEl.value === 'personal') {
        selBenef.style.display = 'inline-block';
    } else {
        selBenef.style.display = 'none';
        selBenef.value = 'familiar';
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
        const catLow = cat.nombre.trim().toLowerCase();
        const esPrincesa = catLow === 'princesa';
        const esPrestamo = catLow === 'préstamo' || catLow === 'prestamo';

        let badgeRegla = '<span class="badge badge-ok">Familiar 50%/50% o Personal</span>';
        if (esPrincesa) {
            badgeRegla = '<span class="badge badge-alerta">Fija · Familiar entre 3 (1/3 Deuda Hijo)</span>';
        } else if (esPrestamo) {
            badgeRegla = '<span class="badge badge-alerta">Fija · Préstamo directo a reembolsar</span>';
        }

        const filas = cat.conceptos.map(cp => {
            let selectorDivision = '';
            if (esPrincesa) {
                selectorDivision = `<span style="font-size:0.82rem; font-weight:700; color:var(--accent);">Familiar (1/3 c/u)</span>`;
            } else if (esPrestamo) {
                selectorDivision = `<span style="font-size:0.82rem; font-weight:700; color:var(--accent);">Reembolso pareja</span>`;
            } else {
                const opcionesBenef = data.rol === 'hijo'
                    ? `<option value="hijo">Hijo</option>`
                    : `<option value="papa">Papá</option><option value="mama">Mamá</option><option value="hijo">Hijo</option>`;
                selectorDivision = `
                    <div style="display:flex; gap:4px; align-items:center;">
                        <select class="select-alcance" data-concepto-id="${cp.id}" onchange="cambiarAlcanceFila(this)" style="padding:6px; font-size:0.82rem;">
                            <option value="familiar" selected>Familiar (50/50)</option>
                            <option value="personal">Personal</option>
                        </select>
                        <select class="select-benef" data-concepto-id="${cp.id}" style="display:none; padding:6px; font-size:0.82rem;">
                            ${opcionesBenef}
                        </select>
                    </div>
                `;
            }

            return `
                <div class="concepto-row" style="grid-template-columns: 1.2fr 130px 180px 1fr auto;">
                    <strong>${cp.nombre}</strong>
                    <input type="number" min="0" step="0.01" placeholder="$ 0.00 MXN"
                           class="input-monto" data-concepto-id="${cp.id}"
                           onchange="autoguardarGastoFila(this)">
                    ${selectorDivision}
                    <input type="text" placeholder="Nota opcional" class="input-nota" data-concepto-id="${cp.id}">
                    <button type="button" class="btn-danger-sm" title="Quitar concepto" onclick="eliminarConcepto(${cp.id})">Quitar</button>
                </div>
            `;
        }).join('');

        const btnEliminarCat = (data.rol === 'papa' && !cat.es_fija)
            ? `<button type="button" class="btn-danger-sm" onclick="eliminarCategoria(${cat.id})">Quitar categoría</button>`
            : '';

        cont.innerHTML += `
            <div class="card">
                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:10px;">
                    <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
                        <h3 style="margin:0;">${cat.nombre}</h3>
                        ${badgeRegla}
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

async function autoguardarGastoFila(inputEl) {
    const monto = parseFloat(inputEl.value);
    if (!(monto > 0)) return;

    const conceptoId = parseInt(inputEl.dataset.conceptoId, 10);
    const notaEl = document.querySelector(`.input-nota[data-concepto-id="${conceptoId}"]`);
    const alcanceEl = document.querySelector(`.select-alcance[data-concepto-id="${conceptoId}"]`);
    const benefEl = document.querySelector(`.select-benef[data-concepto-id="${conceptoId}"]`);

    const nota = notaEl ? notaEl.value.trim() : '';
    const alcance = alcanceEl ? alcanceEl.value : 'familiar';
    const beneficiario = benefEl ? benefEl.value : 'familiar';
    const fecha = document.getElementById('fecha-gasto').value;
    const selPersona = document.getElementById('select-persona');
    const usuarioId = selPersona ? selPersona.value : null;

    inputEl.value = '';
    if (notaEl) notaEl.value = '';

    const res = await fetch('/api/gasto_unico', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ concepto_id: conceptoId, monto, fecha, nota, alcance, beneficiario, usuario_id: usuarioId })
    });
    const data = await res.json();
    if (data.ok) {
        let extra = data.presupuesto ? data.presupuesto.alerta_presupuesto : '';
        if (data.cargo_hijo_princesa > 0) {
            extra += ` | Se sumó ${formatoMXN(data.cargo_hijo_princesa)} (1/3) a la deuda del Hijo.`;
        }
        const esWarn = extra.includes('ALERTA') || extra.includes('Cuidado');
        notificar(
            `Registrado: ${data.concepto} (${formatoMXN(data.monto)})`,
            extra,
            esWarn,
            data.gasto_id
        );
        cargarIngresosYPresupuesto();
        cargarEstadoCorte();
        if (document.getElementById('bloque-lista-rapida')?.style.display === 'block') {
            cargarListaGastosRapida();
        }
    } else {
        notificar('Error al registrar', data.error || 'No se pudo guardar.', true);
    }
}

async function toggleListaGastosRapida() {
    const box = document.getElementById('bloque-lista-rapida');
    if (!box) return;
    if (box.style.display === 'none') {
        box.style.display = 'block';
        await cargarListaGastosRapida();
    } else {
        box.style.display = 'none';
    }
}

async function cargarListaGastosRapida() {
    const tbody = document.getElementById('tbody-lista-rapida');
    if (!tbody) return;
    const res = await fetch('/api/dashboard_datos?periodo=corte');
    const data = await res.json();
    if (!data.ultimos_gastos.length) {
        tbody.innerHTML = '<tr><td colspan="3" style="color:var(--muted);">No hay gastos en el corte actual.</td></tr>';
        return;
    }
    tbody.innerHTML = data.ultimos_gastos.map(g => {
        const queFue = `${g.categoria} · ${g.alcance === 'familiar' ? 'Familiar' : 'Personal (' + g.beneficiario.toUpperCase() + ')'} (Pagó: ${g.persona.toUpperCase()})`;
        return `
            <tr>
                <td><strong>${g.concepto}</strong></td>
                <td>${formatoMXN(g.monto)}</td>
                <td>${queFue}</td>
            </tr>
        `;
    }).join('');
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
    cargarEstadoCorte();
    cargarCatalogoCaptura();
    cargarIngresosYPresupuesto();
});
