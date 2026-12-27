let chartCat = null;
let chartPers = null;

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

    document.getElementById('kpi-ingresos').innerText = `$${Number(data.presupuesto.ingresos).toFixed(2)}`;
    document.getElementById('kpi-total').innerText = `$${Number(data.presupuesto.gastos).toFixed(2)}`;
    document.getElementById('kpi-disponible').innerText = `$${Number(data.presupuesto.disponible).toFixed(2)}`;

    const totalAlertas = data.gastos_hormiga.length + data.precios_subiendo.length;
    document.getElementById('kpi-alertas').innerText = totalAlertas;

    // Gráfica por categoría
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

    // Gráfica por persona
    const ctxPers = document.getElementById('chart-personas').getContext('2d');
    if (chartPers) chartPers.destroy();
    chartPers = new Chart(ctxPers, {
        type: 'bar',
        data: {
            labels: data.por_persona.map(x => x.persona.toUpperCase()),
            datasets: [
                {
                    label: 'Gastos ($)',
                    data: data.por_persona.map(x => x.total_gastos),
                    backgroundColor: '#dc2626'
                },
                {
                    label: 'Ingresos ($)',
                    data: data.por_persona.map(x => x.total_ingresos),
                    backgroundColor: '#16a34a'
                }
            ]
        }
    });

    // Tabla resumen de los 3 perfiles (para papá)
    const tbodyPerfiles = document.getElementById('tbody-perfiles');
    if (tbodyPerfiles) {
        tbodyPerfiles.innerHTML = data.por_persona.map(p => {
            const bal = Number(p.total_ingresos) - Number(p.total_gastos);
            return `
                <tr>
                    <td><strong>${p.persona.toUpperCase()}</strong></td>
                    <td>$${Number(p.total_ingresos).toFixed(2)}</td>
                    <td>$${Number(p.total_gastos).toFixed(2)}</td>
                    <td><strong>$${bal.toFixed(2)}</strong></td>
                </tr>
            `;
        }).join('');
    }

    // Análisis inteligente: subida de precios + gastos hormiga
    const boxAnalisis = document.getElementById('analisis-inteligente');
    let htmlAnalisis = '';

    data.precios_subiendo.forEach(p => {
        htmlAnalisis += `<div class="alerta-box">📈 <strong>Subida de precio:</strong> ${p.recomendacion}</div>`;
    });

    data.gastos_hormiga.forEach(h => {
        htmlAnalisis += `<div class="alerta-box">🐜 <strong>Gasto hormiga detectado (${h.categoria}):</strong> ${h.consejo}</div>`;
    });

    if (!htmlAnalisis) {
        htmlAnalisis = '<p style="color:var(--muted);">Sin alertas de subida de precios ni gastos hormiga repetitivos en este corte.</p>';
    }
    boxAnalisis.innerHTML = htmlAnalisis;

    // Tabla comparativa mes actual vs mes anterior
    const tbodyComp = document.getElementById('tbody-comparativa');
    tbodyComp.innerHTML = data.comparativa.map(c => `
        <tr>
            <td><strong>${c.categoria}</strong></td>
            <td>$${c.mes_anterior.toFixed(2)}</td>
            <td>$${c.mes_actual.toFixed(2)}</td>
            <td>${c.diferencia >= 0 ? '+' : ''}$${c.diferencia.toFixed(2)}</td>
            <td><span class="badge ${c.alerta ? 'badge-alerta' : 'badge-ok'}">${c.motivo_alerta}</span></td>
        </tr>
    `).join('');

    // Desglose detallado de movimientos (papá ve los 3 perfiles)
    const tbodyDetalle = document.getElementById('tbody-detalle');
    if (tbodyDetalle) {
        tbodyDetalle.innerHTML = data.ultimos_gastos.map(g => `
            <tr>
                <td>${g.fecha}</td>
                <td><strong>${g.persona.toUpperCase()}</strong></td>
                <td>${g.categoria}</td>
                <td>${g.concepto}</td>
                <td>$${Number(g.monto).toFixed(2)}</td>
                <td>${g.nota || '-'}</td>
            </tr>
        `).join('');
    }
}

document.addEventListener('DOMContentLoaded', () => {
    if (document.getElementById('filtro-periodo')) {
        cargarDashboard();
    }
});
