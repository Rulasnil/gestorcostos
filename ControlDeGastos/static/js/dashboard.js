let chartCat = null;
let chartPers = null;

function toggleTablaDetalleDashboard() {
    const box = document.getElementById('contenedor-tabla-detalle');
    if (!box) return;
    box.style.display = box.style.display === 'none' ? 'block' : 'none';
}

async function cargarDashboard() {
    const periodo = document.getElementById('filtro-periodo').value;
    const selPersona = document.getElementById('filtro-persona');
    const persona = selPersona ? selPersona.value : 'todos';

    const res = await fetch(`/api/dashboard_datos?periodo=${periodo}&persona=${persona}`);
    const data = await res.json();

    if (selPersona && data.rol === 'papa' && selPersona.options.length <= 1) {
        selPersona.innerHTML = '<option value="todos">Todos (Papá, Esposa e Hijo)</option>' +
            data.usuarios.map(u => `<option value="${u.id}">${u.usuario.toUpperCase()}</option>`).join('');
        selPersona.value = persona;
    }

    document.getElementById('kpi-ingresos').innerText = formatoMXN(data.presupuesto.ingresos);
    document.getElementById('kpi-total').innerText = `${formatoMXN(data.presupuesto.gastos)} (${data.presupuesto.pct_usado}%)`;
    document.getElementById('kpi-disponible').innerText = formatoMXN(data.presupuesto.disponible);

    const esPareja = data.rol !== 'hijo' && data.balance_corte && data.balance_corte.mostrar_prestamo !== false;
    const kpiPrestamo = document.getElementById('kpi-prestamo');
    if (kpiPrestamo) {
        const cardPrestamo = kpiPrestamo.closest('.kpi');
        if (!esPareja) {
            if (cardPrestamo) cardPrestamo.style.display = 'none';
        } else {
            if (cardPrestamo) cardPrestamo.style.display = '';
            kpiPrestamo.innerText = data.balance_corte.leyenda || '$0.00 MXN';
        }
    }

    const ctxCat = document.getElementById('chart-categorias').getContext('2d');
    if (chartCat) chartCat.destroy();
    chartCat = new Chart(ctxCat, {
        type: 'doughnut',
        data: {
            labels: data.por_categoria.map(x => x.categoria),
            datasets: [{
                data: data.por_categoria.map(x => x.total),
                backgroundColor: ['#1d4ed8', '#ea580c', '#16a34a', '#9333ea', '#0891b2', '#eab308']
            }]
        }
    });

    const ctxPers = document.getElementById('chart-personas').getContext('2d');
    if (chartPers) chartPers.destroy();
    chartPers = new Chart(ctxPers, {
        type: 'bar',
        data: {
            labels: data.por_persona.map(x => x.persona.toUpperCase()),
            datasets: [
                {
                    label: 'Gastos (MXN)',
                    data: data.por_persona.map(x => x.total_gastos),
                    backgroundColor: '#dc2626'
                },
                {
                    label: 'Ingresos (MXN)',
                    data: data.por_persona.map(x => x.total_ingresos),
                    backgroundColor: '#16a34a'
                }
            ]
        }
    });

    const tbodyPerfiles = document.getElementById('tbody-perfiles');
    if (tbodyPerfiles) {
        tbodyPerfiles.innerHTML = data.por_persona.map(p => {
            const bal = Number(p.total_ingresos) - Number(p.total_gastos);
            return `
                <tr>
                    <td><strong>${p.persona.toUpperCase()}</strong></td>
                    <td>${formatoMXN(p.total_ingresos)}</td>
                    <td>${formatoMXN(p.total_gastos)}</td>
                    <td><strong>${formatoMXN(bal)}</strong></td>
                </tr>
            `;
        }).join('');
    }

    const boxAnalisis = document.getElementById('analisis-inteligente');
    let htmlAnalisis = '';

    if (esPareja && data.balance_corte && data.balance_corte.leyenda) {
        htmlAnalisis += `<div class="alerta-box" style="border-color:var(--accent); background:rgba(29,78,216,0.08);">
            💱 <strong>Balance de Reembolso / Préstamos del Corte:</strong> ${data.balance_corte.leyenda}
            (Princesa total: ${formatoMXN(data.balance_corte.total_princesa)} · 1/3 sumado a Deuda Hijo: ${formatoMXN(data.balance_corte.tercio_hijo_princesa)})
        </div>`;
    }

    data.precios_subiendo.forEach(p => {
        htmlAnalisis += `<div class="alerta-box">📈 <strong>Subida de precio:</strong> ${p.recomendacion}</div>`;
    });

    data.gastos_hormiga.forEach(h => {
        htmlAnalisis += `<div class="alerta-box">🐜 <strong>Gasto hormiga (${h.categoria}):</strong> ${h.consejo}</div>`;
    });

    if (!htmlAnalisis) {
        htmlAnalisis = '<p style="color:var(--muted);">Sin alertas ni novedades en este corte.</p>';
    }
    boxAnalisis.innerHTML = htmlAnalisis;

    const tbodyComp = document.getElementById('tbody-comparativa');
    tbodyComp.innerHTML = data.comparativa.map(c => `
        <tr>
            <td><strong>${c.categoria}</strong></td>
            <td>${formatoMXN(c.mes_anterior)}</td>
            <td>${formatoMXN(c.mes_actual)}</td>
            <td>${c.diferencia >= 0 ? '+' : ''}${formatoMXN(c.diferencia)}</td>
            <td><span class="badge ${c.alerta ? 'badge-alerta' : 'badge-ok'}">${c.motivo_alerta}</span></td>
        </tr>
    `).join('');

    const tbodyDetalle = document.getElementById('tbody-detalle');
    if (tbodyDetalle) {
        tbodyDetalle.innerHTML = data.ultimos_gastos.map(g => {
            const queFue = `${g.categoria} · ${g.alcance === 'familiar' ? 'Familiar' : 'Personal (' + g.beneficiario.toUpperCase() + ')'}`;
            return `
                <tr>
                    <td><strong>${g.concepto}</strong></td>
                    <td>${formatoMXN(g.monto)}</td>
                    <td>${queFue}</td>
                    <td>${g.fecha} · ${g.persona.toUpperCase()}</td>
                </tr>
            `;
        }).join('');
    }
}

document.addEventListener('DOMContentLoaded', () => {
    if (document.getElementById('filtro-periodo')) {
        cargarDashboard();
    }
});
