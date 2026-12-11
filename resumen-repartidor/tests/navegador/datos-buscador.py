#!/usr/bin/env python3
"""Arma entregas INVENTADAS (nada real) con su card_html, para probar el buscador en Chrome.

Uso: python3 datos-buscador.py <salida.json>. Lo llama probar-buscador.mjs."""
import json
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import generar_listado as gl  # noqa: E402

hoy = date.today()
d = lambda n: (hoy + timedelta(days=n)).isoformat()  # noqa: E731

base = [
    # id, cliente, telefono, direccion, fecha, estado, factura
    ("t-901", "José Ñúñez Pérez", "+56 9 1234 5678", "Av. Los Aromos 1520, Peñalolén, Región Metropolitana", d(0), "pendiente",
     {"requiere": True, "razon_social": "Constructora Ejemplo SpA", "rut": "76.543.210-K", "direccion": "Calle Falsa 742, Ñuñoa"}),
    ("t-902", "María Prueba Soto", "+56 9 2222 3333", "Pasaje Uno 45, Maipú, Región Metropolitana", d(0), "pendiente", None),
    ("t-903", "Eventos Inventados Ltda", "+56 9 4444 5555", "Camino Largo 900, Colina, Región Metropolitana", d(1), "pendiente", None),
    ("t-904", "Pedro Demo Rojas", "+56 9 6666 7777", "Los Pinos 123, Puente Alto, Región Metropolitana", d(2), "entregado", None),
    ("t-905", "Ana Ficticia Díaz", "+56 9 8888 9999", "Av. Central 300, Peñalolén, Región Metropolitana", d(-3), "cobrado", None),
    ("t-906", "Obras Muestra SpA", "+56 9 1212 3434", "Calle Norte 77, Quilicura, Región Metropolitana", d(-5), "cobrado",
     {"requiere": True, "razon_social": "Obras Muestra SpA", "rut": "77.111.222-3", "direccion": "Calle Norte 77, Quilicura"}),
    ("t-907", "José Inventado Mora", "+56 9 5656 7878", "Av. Sur 10, San Bernardo, Región Metropolitana", d(-8), "cobrado", None),
]
rows, est, cards = [], [], {}
for i, (eid, cli, tel, dire, fecha, estado, fact) in enumerate(base):
    e = {
        "id": eid, "cliente": cli, "telefono": tel, "direccion": dire, "fecha": fecha,
        "servicio": "Arriendo de baño químico", "aseo": "semanal", "cantidad": 1 + (i % 2),
        "pago": {"monto": 100000 + 10000 * i, "metodo": "transferencia"}, "detalle": "", "notas": "",
        "estado": "pendiente", "hora": "", "factura": fact or {"requiere": False},
    }
    upd = f"{hoy.isoformat()}T10:{i:02d}:00+00:00"
    rows.append({"id": eid, "fecha": fecha, "informado_at": f"{fecha}T09:{i:02d}:00+00:00", "updated_at": upd, "data": e})
    est.append({"id": eid, "estado": estado, "fecha": None, "eliminado": False, "contactado": None})
    cards[eid] = {"id": eid, "updated_at": upd, "card_html": gl.tarjeta(e)}
out = Path(sys.argv[1])
out.write_text(json.dumps({"rows": rows, "estado": est, "cards": cards}, ensure_ascii=False), encoding="utf-8")
print("ok", len(rows), "entregas inventadas en", out)
