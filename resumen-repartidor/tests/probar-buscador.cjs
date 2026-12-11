// ¿El buscador de Entregas (11-dic-2026) encuentra al cliente como lo escribiría el repartidor?
// Sin navegador: se sacan del JS de la página las funciones puras (buscaNorm, buscaTel, buscaRut,
// buscaIndice, buscaTokens, buscaCalza) y se prueban con datos inventados (nada real).
// Lo visual (mostrar y ocultar tarjetas, completadas, la ✕) se prueba en Chrome aparte.
// Uso:
//   python3 resumen-repartidor/scripts/generar_listado.py <salida>/listado.html
//   node resumen-repartidor/tests/probar-buscador.cjs <salida>/listado.html
const fs = require('fs'), vm = require('vm');
const ruta = process.argv[2];
if (!ruta) { console.error('Uso: node probar-buscador.cjs <listado.html generado>'); process.exit(2); }
const html = fs.readFileSync(ruta, 'utf8');
const bloques = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map((m) => m[1]);
const js = bloques.find((b) => b.includes('function buscaCalza('));
if (!js) { console.error('✗ no encontré el buscador en el HTML'); process.exit(1); }
if (!html.includes('id="busca-input"')) { console.error('✗ falta el campo del buscador en la página'); process.exit(1); }

function sacar(nombre) {
  const i = js.indexOf(`function ${nombre}(`);
  if (i === -1) { throw new Error(`no encontré ${nombre}`); }
  let prof = 0;
  for (let k = js.indexOf('{', i); k < js.length; k++) {
    if (js[k] === '{') { prof++; } else if (js[k] === '}' && --prof === 0) { return js.slice(i, k + 1); }
  }
  throw new Error(`${nombre} sin cierre`);
}
const re = /var BUSCA_NUM = (\/.*\/);/.exec(js);
if (!re) { console.error('✗ no encontré BUSCA_NUM'); process.exit(1); }
const piezas = ['buscaNorm', 'buscaTel', 'buscaRut', 'buscaIndice', 'buscaTokens', 'buscaCalza'].map(sacar);
const ctx = { String };
vm.createContext(ctx);
vm.runInContext(`var BUSCA_NUM = ${re[1]};\n` + piezas.join('\n'), ctx);

let malas = 0;
const ok = (c, que, det) => { console.log((c ? '✅ ' : '❌ ') + que + (!c && det !== undefined ? '\n    → ' + JSON.stringify(det) : '')); if (!c) { malas++; } };

// entregas inventadas
const A = ctx.buscaIndice({
  cliente: 'José Ñúñez Pérez', telefono: '+56 9 1234 5678', direccion: 'Av. Los Aromos 1520, Peñalolén, Región Metropolitana',
  factura: { requiere: true, razon_social: 'Constructora Ejemplo SpA', rut: '76.543.210-K', direccion: 'Calle Falsa 742, Ñuñoa' },
}, 'Peñalolén');
const B = ctx.buscaIndice({ cliente: 'María O\'Higgins', telefono: '912345000', telefono_respaldo: '+56 2 2345 6789',
  direccion: 'Pasaje 5 #330, San Bernardo' }, 'San Bernardo');
const C = ctx.buscaIndice({ cliente: 'Eventos Prueba', telefono: '56987650000 / 9 1111 2222',
  contacto_respaldo: 'Ana Ruiz +56 9 3333 4444', direccion: 'Camino Sin Número, Colina' }, 'Sin comuna');
const D = ctx.buscaIndice({ cliente: 'Persona Natural', telefono: '', direccion: 'Los Pinos 123, Maipú', factura: { requiere: false } }, '');
const busca = (idx, q) => ctx.buscaCalza(idx, ctx.buscaTokens(q));

// ── normalización ──
ok(ctx.buscaNorm('ÑUÑOA, Peñalolén') === 'nunoa penalolen', 'sin tildes ni mayúsculas, la ñ como n', ctx.buscaNorm('ÑUÑOA, Peñalolén'));
ok(ctx.buscaTel('9 1234 5678') === '56912345678' && ctx.buscaTel('+56912345678') === '56912345678', 'celular con y sin +56 queda igual');
ok(ctx.buscaRut('76.543.210-K') === '76543210k', 'RUT sin puntos ni guion', ctx.buscaRut('76.543.210-K'));

// ── nombre, empresa, comuna, calle ──
ok(busca(A, 'jose'), 'nombre sin tilde');
ok(busca(A, 'NUÑEZ'), 'apellido en mayúsculas y con ñ');
ok(busca(A, 'josé pérez'), 'dos palabras, las dos están');
ok(!busca(A, 'jose gonzalez'), 'dos palabras, falta una: no calza');
ok(busca(A, 'constructora ejemplo'), 'razón social de la factura');
ok(busca(A, 'penalolen'), 'comuna sin tilde');
ok(busca(A, 'nunoa'), 'comuna de la dirección de la factura');
ok(busca(A, 'los aromos'), 'calle');
ok(busca(A, 'aromos 1520'), 'calle con número');
ok(!busca(A, 'aromos 1521'), 'calle con otro número: no calza');
ok(busca(B, 'ohiggins') && busca(B, "o'higgins"), 'apellido con apóstrofo, escrito con y sin él');
ok(busca(B, 'sanbernardo'), 'comuna escrita sin espacio');
ok(busca(B, 'pasaje 5'), 'número corto (pasaje 5) va como texto');
ok(busca(D, 'maipu') && busca(D, 'pinos 123'), 'sin factura ni teléfono, igual por comuna y calle');
ok(!busca(D, 'xyzw'), 'algo que no está: no calza');

// ── teléfono, escrito de cualquier forma ──
for (const q of ['+56 9 1234 5678', '+56912345678', '912345678', '9 1234 5678', '56912345678', '1234 5678', '5678', '9-1234-5678']) {
  ok(busca(A, q), `teléfono "${q}"`);
}
ok(!busca(A, '9 8765 4321'), 'otro teléfono: no calza');
ok(busca(B, '9 1234 5000'), 'celular guardado sin +56');
ok(busca(B, '+56 2 2345 6789') && busca(B, '2 2345 6789') && busca(B, '23456789'), 'teléfono fijo de respaldo');
ok(busca(C, '987650000') && busca(C, '9 1111 2222'), 'dos teléfonos en el mismo campo (separados por /)');
ok(busca(C, '933334444'), 'teléfono escrito en el contacto de respaldo');
ok(busca(A, 'jose 9 1234 5678'), 'nombre y teléfono juntos');
ok(!busca(A, 'jose 9 9999 9999'), 'nombre bien y teléfono mal: no calza');
ok(!busca(B, '1234 5678'), 'los dígitos no se juntan entre dos teléfonos distintos');

// ── RUT de la empresa ──
for (const q of ['76.543.210-K', '76543210-k', '76543210k', '76543210', '76.543.210', '76 543 210']) {
  ok(busca(A, q), `RUT "${q}"`);
}
ok(!busca(A, '76.543.211-K'), 'otro RUT: no calza');
ok(!busca(B, '76543210'), 'quien no tiene factura no calza por RUT');

// ── piezas de lo escrito ──
ok(ctx.buscaTokens('   ').length === 0, 'solo espacios: sin búsqueda');
ok(ctx.buscaTokens('9 1234 5678').length === 1 && ctx.buscaTokens('9 1234 5678')[0].d === '912345678', 'un teléfono con espacios es una sola pieza');
ok(ctx.buscaTokens('pasaje 5 1234').length === 3, 'pasaje 5 1234: tres piezas (no se junta en un número)');
ok(!ctx.buscaCalza(A, []) && !ctx.buscaCalza(null, ctx.buscaTokens('jose')), 'sin piezas o sin datos: no calza');
ok(ctx.buscaIndice({ cliente: { raro: 1 }, telefono: { x: 1 }, factura: 'no' }, null).n === '|||', 'datos con forma rara no rompen');

console.log(malas ? `\n❌ ${malas} mal` : '\n✅ todo verde');
process.exit(malas ? 1 : 0);
