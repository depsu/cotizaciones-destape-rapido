// ¿El mapa del día (30-nov-2026) toma las MISMAS entregas que la lista y pone cada punto donde corresponde?
// Sin navegador: se sacan del JS de la página las funciones puras (mdItems, mdExacto y sus ayudantes) y se prueban
// con casos armados a mano. Lo visual (Leaflet, la ventana, el botón atrás) se prueba en Chrome aparte.
// Uso:
//   python3 resumen-repartidor/scripts/generar_listado.py <salida>/listado.html
//   node resumen-repartidor/tests/probar-mapa-dia.cjs <salida>/listado.html
const fs = require('fs'), vm = require('vm');
const ruta = process.argv[2];
if (!ruta) { console.error('Uso: node probar-mapa-dia.cjs <listado.html generado>'); process.exit(2); }
const html = fs.readFileSync(ruta, 'utf8');
const bloques = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map((m) => m[1]);
const js = bloques.find((b) => b.includes('function mdItems('));
if (!js) { console.error('✗ no encontré el mapa del día en el HTML'); process.exit(1); }

function sacar(nombre) {
  const i = js.indexOf(`function ${nombre}(`);
  if (i === -1) { throw new Error(`no encontré ${nombre}`); }
  let prof = 0;
  for (let k = js.indexOf('{', i); k < js.length; k++) {
    if (js[k] === '{') { prof++; } else if (js[k] === '}' && --prof === 0) { return js.slice(i, k + 1); }
  }
  throw new Error(`${nombre} sin cierre`);
}
const re = /var COORD_RE_JS = (\/.*\/);/.exec(js);
const piezas = ['soloDigitosJS', 'contactoCobroJS', 'banosDeJS', 'metaDeData', 'idDeFila', 'esDeEstaVista', 'mdEnRM', 'mdExacto', 'mdItems'].map(sacar);
const ctx = { Math, parseInt, parseFloat, String, Number, decodeURIComponent, SIN_VISTA: false, REPARTIDOR_VISTA: '' };
vm.createContext(ctx);
vm.runInContext(`var COORD_RE_JS = ${re[1]};\n` + piezas.join('\n'), ctx);

let malas = 0;
const ok = (c, que, det) => { console.log((c ? '✅ ' : '❌ ') + que + (!c && det !== undefined ? '\n    → ' + JSON.stringify(det) : '')); if (!c) { malas++; } };

// ── el punto exacto de la ficha ──
const ex = (d) => ctx.mdExacto(d);
ok(JSON.stringify(ex({ coordenadas: '-33.2268,-70.7980' })) === JSON.stringify({ lat: -33.2268, lng: -70.798, aprox: false }), 'coordenadas escritas: punto exacto');
ok(ex({ maps_url: 'https://maps.google.com/?q=-33.226863861084,-70.798042297363' }).lat === -33.226863861084, 'link de Maps con ?q=lat,lng: punto exacto');
ok(ex({ maps_url: 'https://www.google.com/maps/place/X/@-33.4,-70.6,15z/data=!3m1!4b1!4m6!3m5!1s0x0:0x0!8m2!3d-33.3694!4d-70.5117' }).lng === -70.5117,
  'link de un lugar (!3d…!4d…): manda el lugar, no el @ de la pantalla');
ok(ex({ maps_url: 'https://www.google.com/maps/@-33.45,-70.66,14z' }) === null, 'solo el @lat,lng de la pantalla NO es un punto');
ok(ex({ maps_url: 'https://www.google.com/maps/search/Cam.+Los+Refugios+del+Arrayan' }) === null, 'una búsqueda por texto no es un punto');
ok(ex({ coordenadas: '-36.8,-73.05' }) === null, 'un punto fuera de la Región Metropolitana (Concepción) no se usa');
ok(ex({ maps_url: 'https://maps.google.com/?q=%2D33.30%2C%2D70.70' }) !== null, 'link con las coordenadas codificadas (%2D, %2C)');
ok(ex({}) === null, 'ficha sin nada: sin punto exacto');

// ── qué entregas entran en el día ──
const fila = (id, fecha, extra) => ({ id, fecha, data: Object.assign({ id, fecha, cliente: id, direccion: 'Calle 1, Colina', cantidad: 1, pago: { monto: 100000 } }, extra || {}) });
const filas = [
  fila('a', '2026-12-01'),
  fila('b', '2026-12-01'),                                      // se reagendó para otro día
  fila('c', '2026-11-28'),                                      // se reagendó PARA este día
  fila('d', '2026-12-01'),                                      // eliminada (cancelada)
  fila('e', '2026-12-01', { repartidor_relevo: 'r-x7m2hd' }),   // es del relevo: no va en la lista de siempre
  fila('f', '2026-12-02'),
  fila('g', '2026-12-01', { cantidad: 3 }),
  fila('a', '2026-12-01'),                                      // repetida: una sola vez
];
const est = { b: { id: 'b', fecha: '2026-12-03' }, c: { id: 'c', fecha: '2026-12-01', estado: 'entregado', contactado: true }, d: { id: 'd', eliminado: true } };
const ids = (arr) => arr.map((x) => x.id).sort().join(',');
let it = ctx.mdItems('2026-12-01', filas, est);
ok(ids(it) === 'a,c,g', 'entran las del día con la fecha que manda (la reagendada), sin eliminadas, sin las del relevo, sin repetidas', ids(it));
const c = it.find((x) => x.id === 'c');
ok(c.est === 'entregado' && c.contactado === true, 'el estado y el «contactado» salen de entrega_estado');
ok(it.find((x) => x.id === 'g').m.banos === 3, 'los baños de cada entrega (para el número del punto)');
ok(it.find((x) => x.id === 'a').est === 'pendiente', 'sin fila de estado: pendiente');
ctx.REPARTIDOR_VISTA = 'r-x7m2hd';
it = ctx.mdItems('2026-12-01', filas, est);
ok(ids(it) === 'e', 'en la página del relevo, solo las suyas', ids(it));
ctx.REPARTIDOR_VISTA = ''; ctx.SIN_VISTA = true;
ok(ctx.mdItems('2026-12-01', filas, est).length === 0, 'sin clave en el enlace: nada');
ctx.SIN_VISTA = false;
ok(ctx.mdItems('2026-12-01', [null, {}, { data: {} }], {}).length === 0, 'filas rotas o vacías no rompen');

console.log(malas ? `\n❌ ${malas} mal` : '\n✅ todo verde');
process.exit(malas ? 1 : 0);
