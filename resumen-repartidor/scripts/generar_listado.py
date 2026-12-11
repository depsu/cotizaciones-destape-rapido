#!/usr/bin/env python3
"""Genera un listado web (HTML mobile-first) de entregas a partir de entregas.json.

El HTML es autocontenido (sin dependencias externas): se puede abrir directo en
el celular o subir al hosting. Cada entrega se muestra agrupada por fecha; al
tocarla se despliega toda la info, con botones de WhatsApp al cliente, mapa para
llegar y llamar.

Uso:
    python scripts/generar_listado.py            # genera ../listado.html
    python scripts/generar_listado.py salida.html
"""

from __future__ import annotations

import html
import json
import re
import sys
import unicodedata
from datetime import date
from pathlib import Path
from urllib.parse import quote

BASE = Path(__file__).resolve().parent.parent
DATA_PATH = BASE / "entregas.json"
DEFAULT_OUT = BASE / "listado.html"

# Logo oficial de WhatsApp (es.wikipedia.org/wiki/Archivo:WhatsApp.svg), a color, igual en todas las páginas
# del equipo y del repartidor (11-dic-2026, pedido de Alejandro: «botones de WhatsApp originales, estandarizado»).
WA_INNER = (
    '<path fill="#fff" d="m12.966 161.238 10.439-38.114a73.42 73.42 0 0 1-9.821-36.772c.017-40.556 33.021-73.55 73.578-73.55 19.681.01 38.154 7.669 52.047 21.572s21.537 32.383 21.53 52.037c-.018 40.553-33.027 73.553-73.578 73.553h-.032c-12.313-.005-24.412-3.094-35.159-8.954z"/><path fill="#25D366" d="M87.184 25.227c-33.733 0-61.166 27.423-61.178 61.13a60.98 60.98 0 0 0 9.349 32.535l1.455 2.313-6.179 22.558 23.146-6.069 2.235 1.324c9.387 5.571 20.15 8.517 31.126 8.523h.023c33.707 0 61.14-27.426 61.153-61.135a60.75 60.75 0 0 0-17.895-43.251 60.75 60.75 0 0 0-43.235-17.928z"/><path fill="#fff" fill-rule="evenodd" d="M68.772 55.603c-1.378-3.061-2.828-3.123-4.137-3.176l-3.524-.043c-1.226 0-3.218.46-4.902 2.3s-6.435 6.287-6.435 15.332 6.588 17.785 7.506 19.013 12.718 20.381 31.405 27.75c15.529 6.124 18.689 4.906 22.061 4.6s10.877-4.447 12.408-8.74 1.532-7.971 1.073-8.74-1.685-1.226-3.525-2.146-10.877-5.367-12.562-5.981-2.91-.919-4.137.921-4.746 5.979-5.819 7.206-2.144 1.381-3.984.462-7.76-2.861-14.784-9.124c-5.465-4.873-9.154-10.891-10.228-12.73s-.114-2.835.808-3.751c.825-.824 1.838-2.147 2.759-3.22s1.224-1.84 1.836-3.065.307-2.301-.153-3.22-4.032-10.011-5.666-13.647"/>'
)
WA_ICON = f'<svg class="ico-wa" viewBox="0 0 175.216 175.552" width="18" height="18" aria-hidden="true" focusable="false">{WA_INNER}</svg>'

# Supabase: estado mutable de las entregas (lo cambia el repartidor desde la
# página y lo ve Alejandro). La anon key es pública por diseño (ya viaja en el
# bundle de la app); el acceso está acotado por RLS a la tabla entrega_estado.
# Ver resumen-repartidor/supabase/entrega_estado.sql
SUPABASE_URL = "https://abmzkzraptmjgebwjzys.supabase.co"
SUPABASE_ANON_KEY = (
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
    "eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6ImFibXprenJhcHRtamdlYndqenlzIiwicm9sZSI6"
    "ImFub24iLCJpYXQiOjE3NzY5MDA1ODQsImV4cCI6MjA5MjQ3NjU4NH0."
    "9qN07nBI9HdfreiWdVFl1cYrT5tlke7WWr5wi_Cwbho"
)

# (15-nov-2026) Las lecturas de la página. `entrega` va SIN card_html: la tarjeta armada se pide
# aparte y solo para las que se ven (ver SCRIPT_ESTADO, «carga en dos pasos»).
CONSULTAS = {
    "estado": "/rest/v1/entrega_estado?select=*",
    "lite": "/rest/v1/entrega?select=id,fecha,informado_at,updated_at,data&eliminado=eq.false&order=informado_at.desc",
    "pub": "/rest/v1/cobro_publicidad?select=*&eliminado=eq.false&order=hasta.desc",
    # las tarjetas que cambiaron desde la última visita de ESTE teléfono (se le pega la fecha al final)
    "delta": "/rest/v1/entrega?select=id,updated_at,card_html&eliminado=eq.false&updated_at=gt.",
    # (19-nov-2026) las que el bot retiró porque el cliente canceló (entrega.eliminado): para la lista
    # de clientes perdidos. Se piden DESPUÉS de pintar, no atrasan la carga.
    "perdidas": "/rest/v1/entrega?select=id,fecha,informado_at,data&eliminado=eq.true&order=informado_at.desc",
}
# El dibujo del logo de WhatsApp, para el <symbol> único de la página (la pestaña Comisión lo usa
# con <use> en vez de repetir 1,4 KB por tarjeta).

# Comisión de Alejandro: 20% del valor NETO de cada cliente conseguido.
TASA_COMISION = 0.20
IVA = 1.19

# Pago de la comisión: el repartidor le transfiere a Alejandro y avisa por WhatsApp.
WHATSAPP_COMISION = "56930153632"
DATOS_BANCARIOS = {
    "titular": "Alejandro Rivera Carrasco",
    "banco": "BancoEstado",
    "cuenta": "000019955346",
    "email": "rivera.ale982@gmail.com",
}

MESES = [
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
]
DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]

# ── EL ASEO SEGÚN EL PLAZO (10-sep) ────────────────────────────────────────────────
# La tarjeta web caía a «Aseo semanal (cada 7 a 10 días)» SIEMPRE que la entrega no
# trajera aseo, incluso en un evento de un día donde el baño se retira antes de que
# toque la primera limpieza. El WhatsApp del repartidor ya no lo hacía; la tarjeta sí.
# Ahora las dos leen la MISMA función (`texto_aseo`), que vive acá porque este módulo
# es el único que no importa a nadie (sync y resumen sí lo importan a él).
ASEO_LARGO = "Incluido cada 7 a 10 días"
ASEO_SIN_DATO = "Pendiente de confirmar con la oficina"

# Datos que el conector del cliente manda DENTRO de `notas` como «CLAVE: valor»
# separados por « · » (EQUIPO, ACCESO, RECIBE…): no son plazo, y hay que sacarlos antes
# de buscar en las notas si el arriendo es largo.
# RESPALDO (10-oct-2026, A10): el respaldo PROPIO de la ficha cuando la segunda línea de la
# entrega la ocupa quien compra (ver `comprador_en_respaldo`).
CLAVES_NOTA = ("EQUIPO", "ACCESO", "RECIBE", "PAGA", "PAGO", "RETIRO", "RESPALDO")
RE_MARCA_NOTA = re.compile(r"^([A-ZÁÉÍÓÚÑ]{4,8})\s*:\s*.+$")
# Un arriendo LARGO (mensual o más): ahí el aseo periódico corre de verdad. «Medio mes» es
# una quincena, no un mes (5-oct-2026: caía acá y salía «mensual»).
RE_LARGO = re.compile(r"mensual|indefinid|permanente|(?<!medi[oa] )\bmes(?:es)?\b", re.IGNORECASE)

# LOS PLAZOS SE ESCRIBEN COMO SE HABLAN (5-oct-2026, vista previa real de p-339: «dos
# semanas» no se leía y el aseo salía mal). La MISMA lectura que el conector del bot
# (conexiones/avisar-repartidor.mjs · diasDePlazo): números en palabras, semanas,
# quincenas, «medio mes» y «… y media».
_PALABRAS_NUMERO = {"un": 1, "uno": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4,
                    "cinco": 5, "seis": 6, "siete": 7, "ocho": 8, "nueve": 9, "diez": 10,
                    "once": 11, "doce": 12, "quince": 15, "veinte": 20, "treinta": 30}
_RE_PALABRA_NUMERO = re.compile(
    r"\b(" + "|".join(sorted(_PALABRAS_NUMERO, key=len, reverse=True)) + r")\b")
_RE_PLAZO = re.compile(r"\b(\d{1,3})\s*(dias?|noches?|semanas?|quincenas?)\b(\s+y\s+medi[oa]\b)?")
# Regla del dueño (5-oct-2026, tarifario.aseo.limpieza_evento.regla del bot): «desde una
# semana corre el aseo incluido cada 7 a 10 días»; en menos de una semana no hay ciclo.
DIAS_DESDE_ASEO_INCLUIDO = 7


def dias_del_plazo(texto):
    """Cuántos días dice el texto («dos semanas» → 14, «medio mes» → 15, «3 días» → 3), o
    None si no dice un plazo en días/semanas/quincenas. Los meses los mira RE_LARGO."""
    t = unicodedata.normalize("NFD", str(texto or "").lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    t = re.sub(r"\bmedia\s+semana\b", "4 dias", re.sub(r"\bmedi[oa]\s+mes\b", "15 dias", t))
    t = _RE_PALABRA_NUMERO.sub(lambda m: str(_PALABRAS_NUMERO[m.group(1)]), t)
    m = _RE_PLAZO.search(t)
    if m is not None:
        n, unidad, media = int(m.group(1)), m.group(2), bool(m.group(3))
        if unidad.startswith(("dia", "noche")):
            return n
        if unidad.startswith("semana"):
            return n * 7 + (4 if media else 0)
        return n * 15 + (8 if media else 0)
    if "quincen" in t:
        return 15
    if re.search(r"\bfin de semana\b", t):
        return 2
    if re.search(r"\bsemana\b", t):
        return 7
    return None


_RE_MESES = re.compile(r"\b(\d{1,2}|un|uno|una|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|"
                       r"diez|once|doce)\s+mes(?:es)?\b", re.IGNORECASE)


def meses_del_plazo(e: dict) -> int:
    """Cuántos meses dura el arriendo según su plazo («al menos 2 meses» → 2); 1 si no lo
    dice. El monto de un arriendo de varios meses es el de CADA mes (F6, 4-oct)."""
    m = _RE_MESES.search(f"{e.get('periodo') or ''} {notas_sin_marcas(e.get('notas'))}")
    if m is None:
        return 1
    n = int(m.group(1)) if m.group(1).isdigit() else _PALABRAS_NUMERO.get(m.group(1).lower(), 1)
    return n if n > 0 else 1


def meses_del_cobro(e: dict) -> int:
    """De cuántos meses es el cobro (este es el del 1.er mes). UNA sola fuente (5-oct-2026,
    refutación): el despacho del bot lo cuenta y lo manda en `pago.meses`, el mismo número
    que dice la confirmación al cliente; un despacho nuevo sin `meses` es de un mes. Solo una
    entrega de antes (sin la marca `con_factura`) se lee de su plazo escrito."""
    pago = e.get("pago") or {}
    meses = pago.get("meses")
    if isinstance(meses, int) and not isinstance(meses, bool) and meses >= 1:
        return meses
    if isinstance(pago.get("con_factura"), bool):
        return 1
    return meses_del_plazo(e)


# Cómo se pinta cada marca en la tarjeta web (el WhatsApp ya las pinta en su sitio).
ETIQUETA_MARCA = {
    "EQUIPO": "🚽 Equipo acordado",
    "ACCESO": "🚪 Cómo se entra",
    "RECIBE": "🙋 Recibe en terreno",
    "PAGA": "💵 Le cobra a",
    "PAGO": "💳 Forma de pago",
    "RETIRO": "↩️ Retiro acordado",
    "RESPALDO": "☎️ Respaldo (de la ficha)",
}


def partir_notas(notas) -> tuple[dict, str]:
    """Parte las notas en {CLAVE: valor} conocidas y el resto en texto.

    Mismo criterio que `resumen_repartidor.separar_notas`: el conector manda acceso,
    quién recibe, quién paga y el retiro DENTRO de `notas` porque el objeto entrega no
    tiene campo para ellos.
    """
    marcas: dict[str, str] = {}
    resto: list[str] = []
    for parte in [p.strip() for p in str(notas or "").split("·")]:
        if not parte:
            continue
        clave = parte.split(":", 1)[0].strip()
        if RE_MARCA_NOTA.match(parte) and clave in CLAVES_NOTA:
            marcas.setdefault(clave, parte.split(":", 1)[1].strip())
        else:
            resto.append(parte)
    return marcas, " · ".join(resto)


def notas_sin_marcas(notas) -> str:
    """Las notas sin las marcas «CLAVE: valor» del conector."""
    return partir_notas(notas)[1]


def texto_aseo(e: dict) -> str:
    """Qué decir en «Aseo», con la misma regla en el WhatsApp y en la tarjeta web.

    1. Lo que diga la ficha, si lo dice.
    2. Arriendo LARGO (mensual+) o con una limpieza incluida ya agendada → el ciclo
       estándar de 7 a 10 días.
    3. Plazo CORTO conocido (menos de una semana; hasta el 5-oct-2026 era «hasta 7 días»)
       → no hay aseo periódico y se dice por qué: prometer un ciclo semanal en un evento
       de tres días es prometer una visita que nadie va a hacer, porque el baño ya no está.
       Desde una semana corre el aseo incluido (regla del dueño, tarifario del bot), y el
       plazo se lee como se habla: «dos semanas», «medio mes», «quince días».
    4. Sin saber cuánto dura → pendiente. Nunca se rellena con el estándar mensual.
    """
    dicho = str(e.get("aseo") or "").strip()
    if dicho:
        return dicho
    periodo = str(e.get("periodo") or "").strip()
    resto = notas_sin_marcas(e.get("notas"))
    # El SERVICIO también cuenta (mismo respaldo que usa `plazo_de`): las entregas
    # cargadas a mano no traen `periodo` y escriben el plazo ahí («1 baño químico —
    # arriendo mensual renovable»). Sin mirarlo, dos arriendos mensuales reales caían
    # en «pendiente» (metalcort-canoas y cristian-ulloa, entregas de julio).
    donde = f"{periodo} {resto} {e.get('servicio') or ''}"
    # Un aseo INCLUIDO ya agendado (limpiezas sin `tipo: extra`) prueba por sí solo que
    # el arriendo lleva ciclo periódico, aunque el plazo no venga escrito.
    aseo_agendado = any(isinstance(x, dict) and str(x.get("tipo") or "") != "extra"
                        for x in (e.get("limpiezas") or []))
    dias = dias_del_plazo(donde)
    # UN PLAZO EN DÍAS TAMBIÉN PUEDE SER LARGO (14-sep). Entre «7 días» y «1 mes» no había
    # ninguna regla: un arriendo de «51 días corridos» caía en «pendiente de confirmar con
    # la oficina» aunque el ciclo de 7 a 10 días alcanza a correr seis veces. Desde una
    # semana (5-oct-2026; antes desde 8 días) el aseo periódico corre igual que en un
    # mensual, y se dice. Las semanas cuentan («dos semanas» caía en «pendiente»).
    if dias is not None and dias >= DIAS_DESDE_ASEO_INCLUIDO:
        return ASEO_LARGO
    if RE_LARGO.search(donde) or aseo_agendado:
        return ASEO_LARGO
    if dias is not None and 1 <= dias < DIAS_DESDE_ASEO_INCLUIDO:
        return (f"Sin aseo periódico ({dias} día{'' if dias == 1 else 's'}): "
                "el baño se retira antes del primer ciclo")
    return ASEO_SIN_DATO

ESTADOS = {
    "pendiente": ("Pendiente", "#B45309", "#FEF3C7"),
    "en-camino": ("En camino", "#1E40AF", "#DBEAFE"),
    "entregado": ("Entregado", "#1E40AF", "#DBEAFE"),
    "cobrado": ("Cliente ya pagó", "#92600A", "#FEF3C7"),
}

# Clase de color de la card según estado (coincide con el JS).
CLASE_ESTADO = {"entregado": " is-entregado", "cobrado": " is-cobrado"}

# Barra de progreso de entregas del día (el JS la rellena). El 🚚 va en la punta.
PROG_MARKUP = (
    '<span class="prog"><span class="prog-bar">'
    '<span class="prog-fill"><span class="prog-truck">🚚</span></span></span>'
    '<span class="prog-num"></span></span>'
)
# Chevron para colapsar/expandir la sección del día.
CHEVRON = '<span class="sec-chevron">▾</span>'

# Tipo de limpieza: "incluida" (parte del arriendo) o "extra" (se cobra aparte).
TIPO_LIMPIEZA = {
    "incluida": ("Incluida", "#166534", "#DCFCE7"),
    "extra": ("Extra", "#B45309", "#FEF3C7"),
}
# Estado de cada limpieza: pendiente o hecha.
ESTADO_LIMPIEZA = {
    "pendiente": ("○", "#94A3B8"),
    "hecha": ("✓", "#166534"),
}


def clp(monto) -> str:
    """Formatea un número como pesos chilenos: 160000 -> $160.000."""
    try:
        n = int(round(float(monto)))
    except (TypeError, ValueError):
        return str(monto)
    return "$" + f"{n:,}".replace(",", ".")


def neto_de(e: dict):
    """Valor neto de la entrega: si lleva factura, monto/1,19; si es boleta, el monto."""
    monto = (e.get("pago") or {}).get("monto")
    if monto is None:
        return None
    lleva_factura = bool((e.get("factura") or {}).get("requiere"))
    return int(round(monto / IVA)) if lleva_factura else int(monto)


def cuenta_cobro(e: dict):
    """La cuenta de lo que el repartidor cobra (5-oct-2026, pedido de Alejandro: «que el
    valor final, si va el IVA, se vea el IVA»). Devuelve {total, neto, iva, con_factura,
    detalle} o None si la entrega no trae monto.

    `con_factura` es True/False SOLO cuando la entrega lo dice: el conector del bot manda
    `pago.con_factura` desde el 5-oct (antes, solo `factura.requiere`). None = entrega
    vieja que no lo dice (el bot antiguo cobraba con IVA sin marcar la factura): ahí no se
    afirma nada y se muestra como siempre. El neto y el IVA vienen calculados por el
    conector (mismo redondeo que el PDF de la cotización); si no vienen, se sacan del monto
    (con factura, monto / 1,19 vuelve al neto entero, igual que `neto_de`)."""
    pago = e.get("pago") or {}
    monto = pago.get("monto")
    if monto is None:
        return None
    try:
        total = int(round(float(monto)))
    except (TypeError, ValueError):
        return None
    cf = pago.get("con_factura")
    if isinstance(cf, bool):
        con = cf
    elif (e.get("factura") or {}).get("requiere"):
        con = True
    else:
        con = None
    neto, iva = pago.get("neto"), pago.get("iva")
    numeros = all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in (neto, iva))
    if not (numeros and int(round(neto)) + int(round(iva)) == total):
        neto = int(round(total / IVA)) if con else total
        iva = total - neto
    detalle = str(pago.get("detalle_neto") or "").strip()
    if not detalle:
        # las entregas de antes traen la composición dentro del desglose («2 baños $600.000
        # + flete $50.000 = $650.000 neto + IVA = $773.500»): se rescata la parte de la suma
        primera = str(pago.get("desglose") or "").split(" = ")[0].strip()
        detalle = primera if " = " in str(pago.get("desglose") or "") and " + " in primera else ""
    return {"total": total, "neto": int(round(neto)), "iva": int(round(iva)),
            "con_factura": con, "detalle": detalle}


def pidio_factura(e: dict) -> bool:
    """¿El cliente PIDIÓ factura? Con sus datos, sí; con `requiere` y sin la marca `pedida: false` (el conector del
    bot la pone cuando el IVA va porque es lo normal y nadie habló de factura, 5-oct-2026), también."""
    f = e.get("factura") or {}
    return bool(f.get("razon_social")) or (bool(f.get("requiere")) and f.get("pedida") is not False)


def lineas_cobro(e: dict) -> tuple[str, list]:
    """Cómo se DICE el cobro, igual en el WhatsApp del repartidor y en su tarjeta web (una
    sola fuente, como `texto_aseo`). Devuelve (la condición corta que va pegada al monto,
    las líneas de detalle):
      · con factura → («IVA incluido», [«Neto $650.000 + IVA $123.500 · con factura»,
        «Detalle del neto: 2 baños $600.000 + flete $50.000»])
      · sin factura → («neto, sin factura», [«Detalle: 2 baños … + flete …»])
      · entrega vieja que no lo dice → («», [el desglose de siempre])
    El detalle de la suma sale solo cuando el neto tiene dos o más partes."""
    c = cuenta_cobro(e)
    if c is None:
        return "", []
    if c["con_factura"] is True:
        # «· con factura» SOLO si la factura se pidió (22-oct-2026, caso real p-573): el cobro lleva IVA porque es
        # lo normal del negocio, y la clienta nunca habló de factura; «con factura» le decía al repartidor que
        # tenía que emitir una y, dos líneas abajo, «si el cliente necesita factura…». Se contradecía.
        lineas = [f"Neto {clp(c['neto'])} + IVA {clp(c['iva'])}" + (" · con factura" if pidio_factura(e) else "")]
        if c["detalle"]:
            lineas.append(f"Detalle del neto: {c['detalle']}")
        return "IVA incluido", lineas
    if c["con_factura"] is False:
        return "neto, sin factura", ([f"Detalle: {c['detalle']}"] if c["detalle"] else [])
    desglose = str((e.get("pago") or {}).get("desglose") or "").strip()
    return "", ([desglose] if desglose else [])


def comisiona(e: dict) -> bool:
    """¿Esta entrega genera comisión? (default sí, salvo comision:false o sin monto)."""
    if e.get("comision") is False:
        return False
    return (e.get("pago") or {}).get("monto") is not None


def comision_de(e: dict) -> int:
    """Comisión de Alejandro para la entrega.

    Por defecto el 20% del neto, pero `comision` acepta un MONTO FIJO cuando el trato se
    negoció así (16-sep): en pegas grandes la comisión se cierra en una cifra conversada,
    no en un porcentaje, y calcular el 20% igual daría un número que nadie acordó.
      · comision: false        → no comisiona
      · comision: 1060000      → esa cifra exacta
      · comision_pct: 10       → ese porcentaje del neto (19-nov-2026: Alejandro dejó un cliente
                                 de Peñaflor al 10%). Mismo campo que destapes.
      · sin campo              → 20% del neto, como siempre
    """
    if not comisiona(e):
        return 0
    fija = e.get("comision")
    if isinstance(fija, (int, float)) and not isinstance(fija, bool):
        return int(round(fija))
    pct = pct_comision(e)
    return int(round((neto_de(e) or 0) * (pct / 100 if pct else TASA_COMISION)))


def pct_comision(e: dict):
    """El porcentaje propio de la entrega (`comision_pct`, de 0 a 100) o None si va al de siempre."""
    pct = e.get("comision_pct")
    if isinstance(pct, bool) or not isinstance(pct, (int, float)) or not (0 < pct <= 100):
        return None
    return pct


def cantidad_banos(e: dict) -> int:
    """Cantidad de baños: usa 'cantidad' o la infiere del texto del servicio."""
    c = e.get("cantidad")
    if isinstance(c, int) and c > 0:
        return c
    m = re.search(r"(\d+)\s*ba[ñn]o", e.get("servicio", ""), re.IGNORECASE)
    return int(m.group(1)) if m else 1


def icono_banos(n: int) -> str:
    """1–4 baños => esa cantidad de 🚽; más de 4 => 🚽+."""
    if n <= 0:
        n = 1
    return "🚽+" if n > 4 else "🚽" * n


def plazo_de(e: dict) -> str:
    """Plazo corto del arriendo a partir del texto del servicio.

    'mensual'/cualquier cantidad de meses => 'mensual'; 'N semana(s)' => 'N semana(s)'.
    Devuelve '' si no aplica (p. ej. mantención).

    Si la entrega trae `periodo` (lo manda el bot desde la conversación: "2 días",
    "3 semanas"), ESE manda: es el plazo real acordado con el cliente. El regex sobre el
    texto del servicio queda como respaldo para las entregas cargadas a mano.
    """
    periodo = str(e.get("periodo") or "").strip()
    if periodo:
        return periodo
    s = (e.get("servicio") or "").lower()
    if "mensual" in s or "mes" in s:
        return "mensual"
    m = re.search(r"(\d+)\s*semana", s)
    if m:
        n = int(m.group(1))
        return f"{n} semana" + ("s" if n != 1 else "")
    if "semana" in s:
        return "1 semana"
    return ""


def solo_digitos(telefono: str) -> str:
    d = re.sub(r"\D", "", telefono or "")
    if d.startswith("56"):
        return d
    if d.startswith("9") and len(d) == 9:
        return "56" + d
    return d


# ── DOS TELÉFONOS, NUNCA EL MISMO DOS VECES (15-chats-enlazados A10, 10-oct-2026) ──────
# Caso real p-407: la tarjeta decía «👤 Cliente: Pablo Flores · 📱 +56992978972 · 🙋 Recibe en
# terreno: Pablo Flores, maestro +56992978972» y Carlos, que compró y paga, no aparecía. Regla
# de Alejandro: el número de TERRENO es el principal (📱 / 📞 Llamar) y el de quien compra
# (pagos y emergencia) sale también, en los detalles, sin repetir ninguno. El conector manda a
# quien compra en `contacto_respaldo` con su etiqueta entre paréntesis («Carlos Ruiz Moreno
# (compra · pagos · emergencia)») y el respaldo propio de la ficha, si lo había, en la marca
# RESPALDO de las notas. Acá se leen esas dos cosas y se quita todo número repetido.
RE_TELEFONO_EN_TEXTO = re.compile(r"\+?\d[\d\s]{6,}\d")


def sin_el_numero(texto, *telefonos) -> str:
    """Saca de un texto («Pablo Flores, maestro +56992978972») los teléfonos que ya salieron
    en otra línea (misma cola de 8 dígitos). Queda el nombre; si no queda nada, ''."""
    colas = {solo_digitos(t)[-8:] for t in telefonos if solo_digitos(t)}
    limpio = str(texto or "")
    if colas:
        def _quitar(m: re.Match) -> str:
            d = re.sub(r"\D", "", m.group(0))
            return "" if len(d) >= 8 and d[-8:] in colas else m.group(0)
        limpio = RE_TELEFONO_EN_TEXTO.sub(_quitar, limpio)
    return re.sub(r"\s+", " ", limpio).strip(" ·,")


def comprador_en_respaldo(e: dict) -> tuple[str, str, str] | None:
    """(nombre, etiqueta, teléfono) si el respaldo de la entrega es QUIEN COMPRA (el conector lo
    marca con la etiqueta entre paréntesis); None si es un respaldo de siempre (portería)."""
    nombre = str(e.get("contacto_respaldo") or "").strip()
    m = re.match(r"^(.*?)\s*\((compra[^)]*)\)\s*$", nombre, re.IGNORECASE)
    if m is None:
        return None
    etiqueta = m.group(2).strip()
    return (m.group(1).strip(), etiqueta[:1].upper() + etiqueta[1:],
            solo_digitos(e.get("telefono_respaldo") or ""))


def contacto_cobro(e: dict) -> tuple[str, str]:
    """(nombre, teléfono) a quien se le COBRA (refutación R1, 10-oct-2026): si el conector puso
    a quien compra en el respaldo («… (compra · pagos · emergencia)») con su número, el cobro va
    a esa persona; si no, ('', '') y el panel usa el principal de siempre. El número de terreno
    (quien recibe: maestro, conserje) nunca recibe precios ni datos de pago."""
    comprador = comprador_en_respaldo(e)
    if comprador is None or not comprador[2]:
        return ("", "")
    return (comprador[0], comprador[2])


def esc(texto: str) -> str:
    return html.escape(str(texto or ""))


def calle_negrita(direccion: str) -> str:
    """Resalta en negrita el nombre de la calle (lo anterior a la primera coma)."""
    direccion = direccion or ""
    if "," in direccion:
        calle, resto = direccion.split(",", 1)
        return f"<b>{esc(calle.strip())}</b>, {esc(resto.strip())}"
    return f"<b>{esc(direccion)}</b>"


def encabezado_fecha(iso: str) -> str:
    try:
        f = date.fromisoformat(iso)
        return f"{DIAS[f.weekday()].capitalize()} {f.day} de {MESES[f.month - 1]}"
    except (ValueError, IndexError):
        return iso or "Sin fecha"


def fecha_corta(iso: str) -> str:
    """Fecha compacta para la lista de limpiezas: '26 jun' o 'vie 26 jun'."""
    try:
        f = date.fromisoformat(iso)
        return f"{DIAS[f.weekday()][:3]} {f.day} {MESES[f.month - 1][:3]}"
    except (ValueError, IndexError):
        return iso or ""


def limpiezas_html(e: dict) -> str:
    """Bloque de limpiezas: lista las que corresponden (incluidas) y las extras.

    Cada limpieza en entregas.json: {fecha, etiqueta?, tipo: incluida|extra,
    valor? (CLP, solo extras), estado: pendiente|hecha, nota?}.
    Si la entrega no tiene 'limpiezas', el bloque no se muestra.
    """
    limpiezas = e.get("limpiezas") or []
    if not limpiezas:
        return ""

    filas = []
    total_extra = 0
    n_extra = 0
    for lp in limpiezas:
        tipo = lp.get("tipo", "incluida")
        etq_t, col_t, bg_t = TIPO_LIMPIEZA.get(tipo, TIPO_LIMPIEZA["incluida"])
        estado = lp.get("estado", "pendiente")
        marca, col_e = ESTADO_LIMPIEZA.get(estado, ESTADO_LIMPIEZA["pendiente"])
        valor = lp.get("valor")
        valor_html = ""
        if tipo == "extra" and valor:
            total_extra += valor
            n_extra += 1
            valor_html = f'<span class="lp-valor">{esc(clp(valor))}</span>'
        etiqueta = esc(lp.get("etiqueta") or "Limpieza")
        fecha_l = esc(fecha_corta(lp.get("fecha", "")))
        nota = f'<span class="lp-nota">{esc(lp.get("nota"))}</span>' if lp.get("nota") else ""
        clase_hecha = " lp-done" if estado == "hecha" else ""
        filas.append(
            f'<li class="lp-item{clase_hecha}">'
            f'<span class="lp-check" style="color:{col_e}">{marca}</span>'
            f'<span class="lp-fecha">{fecha_l}</span>'
            f'<span class="lp-etq">{etiqueta}{nota}</span>'
            f'<span class="lp-badge" style="color:{col_t};background:{bg_t}">{etq_t}</span>'
            f'{valor_html}</li>'
        )

    total_html = ""
    if n_extra:
        total_html = (
            f'<div class="lp-total">{n_extra} limpieza(s) extra · '
            f'<b>{esc(clp(total_extra))} neto</b></div>'
        )
    return (
        f'<div class="bloque"><span class="etq">🧽 Limpiezas</span>'
        f'<ul class="lp-lista">{"".join(filas)}</ul>{total_html}</div>'
    )


def boton(href: str, etiqueta: str, color: str, target_blank: bool = True) -> str:
    target = ' target="_blank" rel="noopener"' if target_blank else ""
    return (
        f'<a class="btn" href="{esc(href)}"{target} '
        f'style="background:{color}">{etiqueta}</a>'
    )


def maps_href(direccion: str, coordenadas: str = "") -> str:
    """URL de Google Maps para el botón 'Cómo llegar'. Si la entrega trae
    `coordenadas` ('lat,lng'), cae en el PUNTO EXACTO (clave en sectores rurales
    sin calle/número); si no, busca por el texto de la dirección."""
    q = (coordenadas or "").strip() or (direccion or "")
    return f"https://www.google.com/maps/search/?api=1&query={quote(q)}"


def tarjeta(e: dict) -> str:
    cliente = esc(e.get("cliente", "—"))
    direccion = e.get("direccion", "")
    telefono = e.get("telefono", "")
    servicio = esc(e.get("servicio", ""))
    n_banos = cantidad_banos(e)
    banos_icono = icono_banos(n_banos)
    # Etiqueta principal del resumen: baños+plazo, o "Limpieza extra"/"Retiro"
    # cuando es un servicio extra (comision:false), no un arriendo de baño.
    if e.get("comision") is False:
        sl = (e.get("servicio") or "").lower()
        if "recambio" in sl:
            res_icono, res_txt = "♻️", "Recambio"
        elif "retiro" in sl and "limpieza" not in sl and "mantenci" not in sl:
            res_icono, res_txt = "📦", "Retiro"
        else:
            res_icono, res_txt = "🧽", "Limpieza extra"
    else:
        res_icono = banos_icono
        res_txt = f"{n_banos} Baño" + ("s" if n_banos != 1 else "")
        # el extra del servicio también va en el resumen corto (31-ago, caso Carlos
        # Argomedo: «1 Baño · 1 mes» escondía la ducha — el repartidor carga el camión
        # mirando esta línea). CORTO y con su emoji («que solo diga ducha, más simple»).
        serv = str(e.get("servicio") or "")
        if " + " in serv:
            extra = serv.split(" + ", 1)[1].strip()
            el = extra.lower()
            if "ducha" in el:
                extra = "🚿 ducha"
            elif "limpieza" in el or "aseo" in el:
                extra = "🧽 limpieza"
            elif "lavamanos" in el:
                extra = "🧼 lavamanos"
            res_txt += f" + {extra}"
        plazo = plazo_de(e)
        if plazo:
            res_txt += f" · {plazo}"
    hora = esc(e.get("hora", ""))
    notas = e.get("notas", "")
    estado = e.get("estado", "pendiente")
    etiqueta, color_txt, color_bg = ESTADOS.get(estado, ESTADOS["pendiente"])
    ent_id = e.get("id", "")
    fecha_iso = e.get("fecha", "")

    # Barra de gestión ARRIBA de la card (fuera del despliegue). El JS la oculta
    # en las entregas futuras (solo aplica de hoy hacia atrás). Reagendar va primero.
    gestion_top = (
        '<div class="gestion-top">'
        '<label class="gt-fecha"><span class="gt-ico">📅</span>'
        '<span class="gt-rg-txt">Reagendar</span>'
        '<span class="gt-fecha-txt" aria-hidden="true"></span>'
        f'<input type="date" class="fecha-input" value="{esc(fecha_iso)}" aria-label="Cambiar la fecha de la entrega"></label>'
        '<div class="gt-estados" role="group" aria-label="Estado de la entrega">'
        '<button type="button" class="est-btn est-entregado" data-estado="entregado">Entregado</button>'
        '<button type="button" class="est-btn est-cobrado" data-estado="cobrado">Cobrado</button>'
        '</div>'
        '<span class="reagendada-chip" hidden></span>'
        '<span class="fecha-original-chip" hidden></span>'
        '</div>'
    )

    # Pago: lo que el repartidor (dueño) le cobra al cliente.
    pago = e.get("pago") or {}
    monto = pago.get("monto")
    # Si el monto trae el IVA se DICE (5-oct-2026), con la misma regla que el WhatsApp del
    # repartidor (`lineas_cobro`): «con IVA» / «neto» pegado al monto y, en el detalle,
    # «Neto $X + IVA $Y · con factura». Una entrega vieja que no lo dice queda como siempre.
    condicion_cobro, detalle_cobro = lineas_cobro(e) if monto is not None else ("", [])
    chip_cond = {"IVA incluido": "con IVA", "neto, sin factura": "neto"}.get(condicion_cobro, "")
    # En la card CERRADA el monto se reemplaza por "YA PAGÓ" cuando el cliente pagó
    # adelantado: si queda una cifra a la vista, el repartidor igual la cobra.
    monto_chip = (
        f'<span class="monto">💵 {esc(clp(monto))}{(" " + esc(chip_cond)) if chip_cond else ""}</span>'
        f'<span class="monto-pagado" hidden>✅ YA PAGÓ — no cobrar</span>'
    ) if monto is not None else ""
    cobro_html = ""
    if monto is not None:
        # Si lleva IVA (o no) y de qué se compone el monto: las MISMAS líneas del WhatsApp.
        # En una entrega vieja, el desglose de siempre (baño + extras + IVA). En varios
        # meses el monto es el de CADA mes, igual que «Corresponde a: 1.er mes (de N)» del
        # WhatsApp (F6): sin esa línea la tarjeta se leía como el total del plazo.
        meses = meses_del_cobro(e) if e.get("comision") is not False else 1
        desglose_pago = "".join(
            f'<span class="cobro-nota">{esc(x)}</span>'
            for x in ([condicion_cobro[:1].upper() + condicion_cobro[1:]] if condicion_cobro else [])
            + ([f"1.er mes (de {meses}) · se cobra mes a mes"] if meses >= 2 else [])
            + detalle_cobro)
        # La nota del pago es, en el flujo del bot, LA MISMA cadena que las Notas de más
        # abajo (integracion.js escribe las dos con `notas.join(" · ")`): la tarjeta la
        # imprimía dos veces, palabra por palabra. Se muestra solo si dice algo distinto,
        # igual que el resumen de WhatsApp (resumen_repartidor).
        misma_nota = str(pago.get("nota") or "").strip() == str(e.get("notas") or "").strip()
        nota_pago = (f'<span class="cobro-nota">{esc(pago.get("nota"))}</span>'
                     if pago.get("nota") and not misma_nota else "")
        # Botón de pago adelantado: va DENTRO del detalle (hay que abrir "Ver toda la
        # información") para que no se apriete sin querer. Delega en el botón "Cobrado"
        # de la barra de arriba, así el estado sigue un solo camino.
        cobro_html = (
            f'<div class="cobro"><span class="cobro-etq">💵 Cobrar al cliente</span>'
            f'<span class="cobro-monto">{esc(clp(monto))}</span>{desglose_pago}{nota_pago}'
            f'<button type="button" class="btn-pago-adelantado">💳 El cliente pagó por adelantado</button>'
            f'</div>'
        )

    # Aseo: lo indicado o lo que corresponda al plazo (misma regla que el WhatsApp).
    aseo = esc(texto_aseo(e))

    # Limpiezas (incluidas + extras), si la entrega las define.
    limpiezas_bloque = limpiezas_html(e)

    # Factura (si el cliente la requiere).
    factura = e.get("factura") or {}
    factura_html = ""
    if factura.get("requiere") or factura.get("razon_social"):
        filas = []
        for etq, clave in (("Razón social", "razon_social"), ("RUT", "rut"),
                           ("Giro", "giro"), ("Dirección", "direccion"), ("Email", "email")):
            if factura.get(clave):
                filas.append(f"<li><b>{etq}:</b> {esc(factura[clave])}</li>")
        # `pedida: false` (5-oct-2026): el cobro lleva IVA porque es lo normal, pero el cliente
        # nunca pidió factura; sus datos se piden solo si la necesita
        sin_pedir = factura.get("pedida") is False
        cuerpo = (f"<ul>{''.join(filas)}</ul>" if filas
                  else ("<p>No la pidió (el cobro ya lleva IVA). Si la necesita, pedirle razón social, RUT, giro "
                        "y dirección.</p>" if sin_pedir else "<p>Requiere factura.</p>"))
        factura_html = f'<div class="bloque"><span class="etq">🧾 Factura</span>{cuerpo}</div>'

    # CUÁNTO TIEMPO queda el baño puesto y cuándo hay que ir a buscarlo. Antes esto solo
    # se adivinaba leyendo las Notas ("1 noche (1 al 2 de agosto)"); ahora tiene su propio
    # bloque, porque el repartidor necesita saber si vuelve mañana o en un mes.
    periodo_html = ""
    periodo_txt = str(e.get("periodo") or "").strip()
    retiro = e.get("retiro") or {}
    retiro_fecha = str(retiro.get("fecha") or "").strip()
    if periodo_txt or retiro_fecha:
        partes = []
        if periodo_txt:
            partes.append(esc(periodo_txt))
        if retiro_fecha:
            partes.append(f"retiro el {esc(encabezado_fecha(retiro_fecha))}")
        elif not RE_LARGO.search(periodo_txt) and not partir_notas(e.get("notas"))[0].get("RETIRO"):
            # (22-oct-2026, p-573) sin fecha de retiro se dice, para que no se lea como olvido; «no dijo cuántos días»
            # solo si de verdad el plazo no trae un número (la misma regla del WhatsApp del repartidor)
            sin_numero = not re.search(r"\d|\b(?:un[oa]?|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|once|doce|"
                                       r"quince|veinte|treinta|medi[oa])\b", periodo_txt, re.IGNORECASE)
            partes.append("retiro por coordinar con el cliente" + (" (no dijo cuántos días)" if sin_numero else ""))
        periodo_html = (
            f'<div class="bloque"><span class="etq">⏳ Tiempo de uso</span>'
            f'<p>{" · ".join(partes)}</p></div>'
        )

    # LAS MARCAS DE LA FICHA, EN SU LUGAR (10-sep): el conector manda «EQUIPO: … ·
    # ACCESO: … · RECIBE: … · PAGA: … · PAGO: … · RETIRO: …» dentro de las notas porque
    # la entrega no tiene campo para ellas. El WhatsApp del repartidor ya las pintaba
    # separadas; la tarjeta web le mostraba el bloque crudo, con los nombres en mayúscula
    # y todo en una línea. Ahora cada una tiene su fila, y en «Notas» queda lo que de
    # verdad es una nota.
    marcas_ficha, notas_limpias = partir_notas(notas)
    # A10: un número que ya es el principal (o el de quien compra) no se repite en una marca
    tel_principal = solo_digitos(telefono)
    comprador = comprador_en_respaldo(e)
    rtel = solo_digitos(e.get("telefono_respaldo", ""))
    if rtel and rtel[-8:] == tel_principal[-8:]:
        rtel = ""  # nunca el mismo número dos veces
    for clave in ("RECIBE", "PAGA", "RESPALDO"):
        if clave in marcas_ficha:
            limpio = sin_el_numero(marcas_ficha[clave], tel_principal, rtel)
            if limpio:
                marcas_ficha[clave] = limpio
            else:
                del marcas_ficha[clave]
    marcas_html = ""
    if marcas_ficha:
        filas_marcas = [f"<li><b>{ETIQUETA_MARCA.get(k, k)}:</b> {esc(v)}</li>"
                        for k, v in marcas_ficha.items() if k in ETIQUETA_MARCA]
        if filas_marcas:
            marcas_html = ('<div class="bloque"><span class="etq">Acordado con el cliente</span>'
                           f'<ul>{"".join(filas_marcas)}</ul></div>')

    notas_html = ""
    if notas_limpias:
        notas_html = (f'<div class="bloque"><span class="etq">Notas</span>'
                      f'<p>{esc(notas_limpias)}</p></div>')

    # Contacto de respaldo opcional (jefe, portería): a quién llamar si no contesta el cliente.
    # Desde A10 puede ser QUIEN COMPRA (pagos y emergencia), con su etiqueta.
    respaldo_html = ""
    if e.get("telefono_respaldo") or e.get("contacto_respaldo"):
        if comprador is not None:
            rnom, etq_respaldo = esc(comprador[0]), f"💳 {esc(comprador[1])}"
        else:
            rnom, etq_respaldo = esc(e.get("contacto_respaldo", "")), "☎️ Respaldo"
        rlink = f'<a href="tel:+{rtel}">+{rtel}</a>' if rtel else ""
        cuerpo = " · ".join(p for p in [rnom, rlink] if p)
        if cuerpo:
            respaldo_html = f'<div class="bloque"><span class="etq">{etq_respaldo}</span><p>{cuerpo}</p></div>'
    # el 📱 de la tarjeta es el de TERRENO cuando quien compra va aparte (A10)
    etq_telefono = "Teléfono en terreno" if comprador is not None else "Teléfono"

    # Botones de acción.
    num = solo_digitos(telefono)
    botones = []
    if num:
        botones.append(boton(f"whatsapp://send?phone={num}", f"{WA_ICON}&nbsp;WhatsApp", "#25D366", target_blank=False))
        botones.append(boton(f"tel:{esc(telefono)}", "📞 Llamar", "#475569", target_blank=False))
    coordenadas = e.get("coordenadas", "")
    # El pin exacto que mandó el cliente (maps_url) manda sobre la búsqueda por texto.
    maps_url = (e.get("maps_url") or "").strip()
    if direccion or coordenadas or maps_url:
        maps = maps_url or maps_href(direccion, coordenadas)
        botones.append(boton(maps, "🗺️ Cómo llegar", "#1F5AA8"))
    botones_html = f'<div class="acciones">{"".join(botones)}</div>'

    # Accesos rápidos (se muestran en la card cuando el cliente ya fue contactado).
    accesos = []
    if num:
        accesos.append(f'<a class="acc-link acc-wa" href="whatsapp://send?phone={num}">{WA_ICON}WhatsApp</a>')
        accesos.append(f'<a class="acc-link acc-call" href="tel:{esc(telefono)}">📞 Llamar</a>')
    if direccion or coordenadas or maps_url:
        maps_q = maps_url or maps_href(direccion, coordenadas)
        accesos.append(f'<a class="acc-link acc-map" href="{esc(maps_q)}">🗺️ Llegar 🧭</a>')
    accesos.append('<button type="button" class="btn-ver-info">Ver toda la información del cliente ▾</button>')
    accesos_html = f'<div class="contacto-accesos" hidden>{"".join(accesos)}</div>'

    # El horario va dentro del detalle (después de Factura), no en el resumen.
    horario_html = f'<div class="bloque"><span class="etq">🕐 Horario</span><p>{hora}</p></div>' if hora else ""

    return f"""
    <div class="card-wrap{CLASE_ESTADO.get(estado, "")}" data-id="{esc(ent_id)}" data-fecha="{esc(fecha_iso)}" data-estado-orig="{esc(estado)}">
      {gestion_top}
      <details class="card">
        <summary>
          <div class="resumen-top">
            <span class="cliente">{cliente}</span>
            <span class="badge" style="color:{color_txt};background:{color_bg}">{etiqueta}</span>
          </div>
          <div class="resumen-sub">
            <span class="banos">{res_icono} {res_txt}</span>
            <span class="dir">📍 {calle_negrita(direccion)}</span>
            {monto_chip}
          </div>
          <div class="estado-hint" hidden></div>
          <div class="pago-adelantado-txt" hidden>⚠️ Cliente pagó adelantado, falta entregar</div>
          <div class="contacto-row" hidden>
            <button type="button" class="btn-contacto"></button>
          </div>
          {accesos_html}
        </summary>
        <div class="detalle">
          {cobro_html}
          {f'<div class="bloque"><span class="etq">Servicio</span><p>{banos_icono} {servicio}</p></div>' if servicio else ""}
          {periodo_html}
          <div class="bloque"><span class="etq">Aseo</span><p>{aseo}</p></div>
          {limpiezas_bloque}
          {f'<div class="bloque"><span class="etq">{etq_telefono}</span><p>{esc("+" + num if num else telefono)}</p></div>' if telefono else ""}
          {respaldo_html}
          {factura_html}
          {horario_html}
          {marcas_html}
          {notas_html}
          {botones_html}
          <div class="detalle-danger">
            <button type="button" class="btn-eliminar" data-id="{esc(ent_id)}">✕ Sacar de la lista</button>
          </div>
        </div>
      </details>
    </div>"""


# CSS extra (gestión por tarjeta + panel de comisión). Se inyecta como variable
# para evitar duplicar llaves dentro del f-string del <style>.
ESTILOS_EXTRA = """
  /* El atributo hidden siempre oculta (varios contenedores usan display:flex/block
     que de otro modo le ganarían al hidden). */
  [hidden] { display: none !important; }
  /* (15-nov-2026) botones y enlaces sin la espera del doble toque (zoom): responden al tiro */
  button, a, summary, label, .fecha-titulo { touch-action: manipulation; }
  /* Velo de carga (2026-09-02): el HTML trae un respaldo horneado que puede estar
     VIEJO (clientes de hace semanas). Antes se revelaba a los 1.5-2.2 s aunque
     Supabase no hubiera respondido, y por unos instantes se veían entregas antiguas
     y un contador de pendientes falso. Ahora: esqueleto mientras carga, y se revela
     recién cuando llegan los datos vivos (o el caché de la última visita). El
     fallback CSS a los 10 s existe solo por si el JS muere. */
  main { opacity:0; transition:opacity .3s ease; animation:velo-fallback 0s linear 10s forwards; }
  main.listo { opacity:1; }
  @keyframes velo-fallback { to { opacity:1; } }
  body.listo #skel { display:none; }
  #skel { max-width:560px; margin:0 auto; padding:14px 12px 0; }
  .skel-tabs { display:flex; gap:8px; margin-bottom:14px; }
  .skel-tab { flex:1 1 0; height:46px; border-radius:11px; }
  .skel-tit { height:14px; width:42%; margin:16px 4px 10px; border-radius:7px; }
  .skel-card { height:118px; border-radius:14px; margin-bottom:10px; }
  .skel, .skel-tab, .skel-tit, .skel-card { background:linear-gradient(90deg,#E2E8F0 25%,#EDF2F7 45%,#E2E8F0 65%);
    background-size:400% 100%; animation:skel-shimmer 1.3s ease-in-out infinite; }
  header .skel { display:inline-block; vertical-align:middle; height:11px; width:64px; border-radius:6px;
    background:linear-gradient(90deg,rgba(255,255,255,.28) 25%,rgba(255,255,255,.5) 45%,rgba(255,255,255,.28) 65%);
    background-size:400% 100%; }
  header .skel.skel-n { width:16px; }
  header .skel.skel-w { width:150px; height:13px; }
  @keyframes skel-shimmer { 0% { background-position:100% 0; } 100% { background-position:0 0; } }
  @media (prefers-reduced-motion: reduce) { .skel, .skel-tab, .skel-tit, .skel-card { animation:none; } }
  /* Cabecera: texto a la izquierda, publicidad (miniatura del desglose) a la derecha. */
  .hdr-row { display:flex; align-items:center; gap:12px; }
  .hdr-txt { flex:1 1 auto; min-width:0; }
  .hdr-pub { flex:none; display:flex; flex-direction:column; align-items:center; gap:3px; padding:0;
    border:none; background:none; color:#fff; font-family:inherit; cursor:pointer; -webkit-tap-highlight-color:transparent; }
  .hdr-pub:active { opacity:.85; }
  .hdr-row:has(.hdr-pub:not([hidden])) h1 { font-size:17px; }
  .hdr-row:has(.hdr-pub:not([hidden])) .ganado { white-space:normal; overflow:visible; text-overflow:clip; line-height:1.3; }
  .hdr-pub-img { width:40px; height:52px; object-fit:cover; object-position:top; border-radius:7px;
    border:2px solid rgba(255,255,255,.85); background:#fff; box-shadow:0 2px 6px rgba(15,23,42,.25); }
  .hdr-pub-lbl { font-size:9.5px; font-weight:700; letter-spacing:.3px; text-transform:uppercase; opacity:.9; }
  .hdr-pub-monto { font-size:11.5px; font-weight:800; font-variant-numeric:tabular-nums; white-space:nowrap;
    background:#FCD34D; color:#78350F; border-radius:8px; padding:1px 7px; }
  .hdr-pub-monto.al-dia { background:#BBF7D0; color:#14532D; }
  /* Publicidad dentro de la vista 💰 Comisión y en su modal */
  .com-card.pub-card { background:#EFF6FF; border-color:#93C5FD; }
  .pub-card .com-monto { color:#1E40AF; }
  .pub-card.com-pagada { background:#F0FDF4; border-color:#BBF7D0; }
  .ver-anteriores-pub { display:block; width:100%; margin:10px 0; padding:12px; border:1px solid var(--linea); border-radius:12px; background:#fff; color:var(--azul); font:inherit; font-weight:700; }
  .pub-mini { width:38px; height:50px; object-fit:cover; object-position:top; border-radius:6px; border:1px solid #BFDBFE; flex:none; background:#fff; }
  .pub-bloque { border:1px solid var(--linea); border-radius:14px; padding:12px; margin-top:12px; background:#F8FAFC; }
  .pub-bloque-head { display:flex; justify-content:space-between; align-items:flex-start; gap:10px; }
  .pub-bloque-tit { font-weight:800; font-size:15px; }
  .pub-bloque-per { color:var(--gris); font-size:13px; margin-top:2px; }
  .pub-chip { font-size:10px; font-weight:700; padding:3px 8px; border-radius:20px; white-space:nowrap; text-transform:uppercase; letter-spacing:.4px; flex:none; }
  .pub-chip.pend { color:#92400E; background:#FEF3C7; }
  .pub-chip.pag { color:#166534; background:#DCFCE7; }
  .pub-img { display:block; width:100%; margin-top:10px; border-radius:10px; border:1px solid var(--linea); background:#fff; }
  /* Día por día en texto (2026-10-02): la imagen sola no siempre carga en el celular y Alejandro quiere
     que el repartidor vea con transparencia cuánto se gastó cada día. */
  .pub-dias-tit { font-weight:800; font-size:13px; color:var(--gris); text-transform:uppercase; letter-spacing:.4px; margin:12px 0 4px; }
  .pub-dias { width:100%; border-collapse:collapse; font-size:13px; background:#fff; border:1px solid var(--linea); border-radius:10px; overflow:hidden; }
  .pub-dias th, .pub-dias td { padding:5px 8px; text-align:right; font-variant-numeric:tabular-nums; border-top:1px solid var(--linea); }
  .pub-dias th { font-size:11px; color:var(--gris); text-transform:uppercase; letter-spacing:.3px; border-top:0; background:#F8FAFC; }
  .pub-dias th:first-child, .pub-dias td:first-child { text-align:left; }
  .pub-dias td.cero { color:#94A3B8; }
  .pub-dias td:first-child { white-space:nowrap; }
  .pub-dias th small { display:block; font-size:9.5px; font-weight:600; letter-spacing:0; text-transform:none; }
  /* (2-dic-2026) qué es cada número, en simple, para que el repartidor entienda lo que paga. */
  .pub-explica { margin:12px 0 6px; padding:10px 12px; background:#F1F5F9; border-radius:10px; font-size:13px; line-height:1.45; color:var(--tinta); }
  .pub-explica p { margin:0 0 6px; }
  .pub-explica p:last-child { margin:0; }
  .pub-gen { margin:10px 0 0; padding:10px 12px; background:#ECFDF5; border:1px solid #BBF7D0; border-radius:10px; font-size:14px; color:#166534; }
  .pub-gen b { font-size:16px; }
  .pub-dias tr.sum td { font-weight:800; border-top:2px solid #CBD5E1; }
  .pub-img-link { display:block; margin-top:8px; font-size:13px; color:#1F5AA8; text-align:center; }
  .pub-ir { width:100%; margin-top:10px; padding:11px; border-radius:9px; font-family:inherit; font-weight:700;
    font-size:14px; cursor:pointer; background:#16A34A; color:#fff; border:none; min-height:44px; }
  .pub-ir:active { filter:brightness(.96); }
  /* Barra de progreso de entregas del día (🚚 en la punta). */
  .prog { flex:1 1 auto; min-width:0; display:flex; align-items:center; gap:8px; }
  .prog-bar { position:relative; flex:1 1 auto; min-width:48px; height:16px;
    background:#E2E8F0; border-radius:8px; }
  .prog-fill { position:absolute; left:0; top:0; bottom:0; width:0; background:#16A34A;
    border-radius:8px; transition:width .45s ease; display:flex; align-items:center; justify-content:flex-end; }
  .prog-truck { font-size:13px; line-height:1; transform:translateX(42%); filter:drop-shadow(0 1px 1px rgba(0,0,0,.25)); }
  .prog-num { flex:none; font-size:12px; font-weight:800; color:var(--gris); font-variant-numeric:tabular-nums; }
  /* Colapsar el día al pinchar su encabezado */
  .fecha-titulo { cursor:pointer; -webkit-user-select:none; user-select:none; }
  .sec-chevron { flex:none; font-size:12px; color:var(--azul); transition:transform .2s; transform:rotate(180deg); }
  section.colapsada-dia .sec-chevron { transform:rotate(0deg); }
  section.colapsada-dia > .card-wrap { display:none !important; }
  /* Al colapsar un día, un aviso "abajito" para que no parezca vacío */
  section.colapsada-dia .fecha-titulo { flex-wrap:wrap; }
  section.colapsada-dia .fecha-titulo::after {
    content:"👆 toca para ver las entregas de este día";
    flex-basis:100%; margin-top:2px; font-size:11px; font-weight:600;
    text-transform:none; letter-spacing:0; color:var(--azul); opacity:.9;
  }
  /* Recomendación de reparto de hoy. (30-nov-2026, más simple a pedido de Alejandro) una lista de la ruta, una fila
     por parada (número, comuna y quién, baños), sin franja de color al costado ni una caja por parada. */
  .reco { background:#fff; border:1px solid var(--linea); border-radius:14px; padding:12px 14px; margin:4px 0 14px; }
  /* En "Ver completadas" el reparto de hoy NO va: ahí se mira el historial, y una ruta
     con paradas pendientes en medio confunde (parece que quedan entregas por hacer). */
  body.modo-completadas .reco { display:none !important; }
  .reco-head { display:flex; align-items:baseline; justify-content:space-between; gap:8px; flex-wrap:wrap; margin-bottom:4px; }
  .reco-head b { font-size:16px; color:var(--tinta); }
  .reco-head .reco-sub { font-size:14px; font-weight:600; color:#475569; }
  .reco-lista { display:flex; flex-direction:column; }
  .reco-stop { display:flex; align-items:center; gap:12px; min-height:52px; padding:6px 2px; border-top:1px solid var(--linea);
    color:var(--tinta); text-decoration:none; }
  .reco-lista > .reco-stop:first-child { border-top:0; }
  a.reco-stop:active { background:#F8FAFC; }
  .reco-num { flex:none; width:28px; height:28px; border-radius:50%; background:var(--azul); color:#fff; display:flex;
    align-items:center; justify-content:center; font-size:14px; font-weight:800; font-variant-numeric:tabular-nums; }
  .reco-txt { flex:1 1 auto; min-width:0; display:flex; flex-direction:column; }
  .reco-txt b { font-size:15px; line-height:1.25; }
  .reco-cli { font-size:13px; color:#475569; line-height:1.3; overflow-wrap:anywhere; }
  .reco-n { flex:none; font-size:14px; font-weight:700; color:#475569; font-variant-numeric:tabular-nums; }
  a.reco-stop .reco-n::after { content:" ›"; color:var(--azul); font-weight:800; }
  /* Entregada: se tacha EN SU LUGAR (no se manda abajo), para mantener el orden */
  .reco-stop.hecho { color:#94A3B8; }
  .reco-stop.hecho .reco-num { background:#DCFCE7; color:#15803D; }
  .reco-stop.hecho b, .reco-stop.hecho .reco-cli { text-decoration:line-through; text-decoration-color:#16A34A; text-decoration-thickness:2px; }
  .reco-stop.hecho b { font-weight:600; }
  .reco-stop.hecho .reco-cli, .reco-stop.hecho .reco-n { color:#94A3B8; }
  .reco-grupo.juntos { margin:6px -8px; padding:8px 8px 10px; border-radius:12px; background:#F0FDF4; }
  .reco-junta + .reco-stop { border-top:0; }
  .reco-grupo.juntos .reco-stop { border-top-color:#DCFCE7; }
  .reco-lista > .reco-grupo.juntos + .reco-stop { border-top:0; }
  .reco-junta { font-size:13px; font-weight:800; color:#166534; }
  .reco-maps-grupo { display:inline-block; margin-top:4px; padding:6px 0; color:#166534; font-weight:700; font-size:14px;
    text-decoration:underline; text-underline-offset:3px; }
  .reco-maps { display:flex; align-items:center; justify-content:center; gap:6px; margin-top:10px; min-height:48px; padding:10px 16px;
    background:var(--azul); color:#fff; font-weight:800; font-size:15px; border-radius:12px; text-decoration:none; }
  .reco-maps:active { filter:brightness(.95); }
  .reco-listo { margin-top:8px; font-size:15px; font-weight:800; color:#166534; }
  .reco-plata { margin:6px 0 8px; }
  .reco-barra { height:10px; border-radius:5px; background:#E2E8F0; overflow:hidden; }
  .reco-barra i { display:block; height:100%; background:#16A34A; border-radius:5px; transition:width .4s ease; }
  .reco-plata-t { display:flex; flex-wrap:wrap; justify-content:space-between; gap:2px 12px; margin-top:6px; font-size:14px; font-weight:700;
    color:#475569; font-variant-numeric:tabular-nums; }
  .reco-plata-t .ok { color:#15803D; }
  .reco-botones { display:grid; grid-template-columns:1fr 1fr; gap:8px; margin-top:10px; }
  .reco-botones > :only-child { grid-column:1 / -1; }
  .reco-botones .reco-maps { margin-top:0; padding:10px 8px; }
  .reco-maps.sec { background:#EFF6FF; color:var(--azul); border:1.5px solid #93C5FD; font-family:inherit; font-size:15px; font-weight:800; cursor:pointer; }
  /* Botón "Ver completadas / Volver": al estar en modo, queda fijo abajo y te sigue */
  .ver-anteriores.modo-activo { position:fixed; bottom:16px; left:50%; transform:translateX(-50%);
    width:calc(100% - 24px); max-width:536px; z-index:30; background:var(--azul); color:#fff;
    border-style:solid; border-color:var(--azul); box-shadow:0 6px 18px rgba(15,23,42,.30); }
  body.modo-completadas main { padding-bottom:140px; }
  /* Gestión ARRIBA de la card */
  .card-wrap { margin-bottom:10px; }
  /* Llegar con ancla (#8582 o el id entero): la tarjeta pedida PULSA unos segundos
     para que el ojo la encuentre sola — el link llega por WhatsApp desde el panel. */
  @keyframes pulso-ancla {
    0%, 100% { box-shadow: 0 0 0 0 rgba(217,164,65,0); }
    35% { box-shadow: 0 0 0 6px rgba(217,164,65,.55); }
  }
  .card-wrap.resalta { animation: pulso-ancla 1.3s ease-in-out 3; border-radius:14px; }
  .gestion-top { display:flex; flex-wrap:wrap; align-items:center; gap:8px; padding:9px 12px;
    background:#fff; border:1px solid var(--linea); border-bottom:none; border-radius:14px 14px 0 0; }
  .card-wrap > .card { margin-bottom:0; border-top:none; border-radius:0 0 14px 14px; }
  .gt-fecha { display:flex; align-items:center; gap:5px; font-size:13px; color:var(--gris); font-weight:600; }
  /* (11-dic-2026, Alejandro) la fecha se ve como botón: «📅 vie 11 dic ▾». El input de fecha queda encima,
     invisible, así el toque abre el calendario del teléfono igual que antes. */
  .gt-fecha { position:relative; min-height:40px; padding:0 12px; border:1.5px solid #1F5AA8; border-radius:10px;
    background:#EFF6FF; color:#1F5AA8; font-size:14px; font-weight:700; cursor:pointer; white-space:nowrap; }
  .gt-fecha:active { filter:brightness(.95); }
  .gt-fecha .fecha-input { position:absolute; inset:0; width:100%; height:100%; opacity:0; border:none; padding:0;
    min-height:0; cursor:pointer; }
  .gt-rg-txt { display:none; }
  /* Sin ícono 📅 y con el input más angosto: así "Entregado" y "Cobrado" caben en la
     MISMA línea en el celular (antes se bajaban). El date input sigue siendo tocable. */
  .gt-ico { display:none; }
  .fecha-input { font-family:inherit; font-size:13px; padding:6px 5px; border:1px solid var(--linea);
    border-radius:8px; background:#fff; color:var(--tinta); min-height:36px; width:114px; box-sizing:border-box; }
  .gt-estados { display:flex; gap:6px; margin-left:auto; }
  .est-btn { padding:8px 12px; border:1px solid var(--linea); background:#fff; color:var(--gris);
    font-size:13px; font-weight:700; border-radius:9px; cursor:pointer; font-family:inherit; min-height:38px; }
  .est-btn:active { filter:brightness(.96); }
  .est-btn.est-entregado.activo { background:#1E40AF; color:#fff; border-color:#1E40AF; }
  .est-btn.est-cobrado.activo { background:#B8860B; color:#fff; border-color:#B8860B; }
  .reagendada-chip { width:100%; font-size:12px; font-weight:800; color:#B91C1C; background:#FEE2E2;
    padding:4px 9px; border-radius:8px; box-sizing:border-box; }
  .fecha-original-chip { width:100%; font-size:11px; color:var(--gris); padding:0 2px; box-sizing:border-box; }
  /* Botón "avisar al cliente" dentro de la card */
  .contacto-row { margin-top:10px; }
  .btn-contacto { width:100%; background:#22A45D; color:#fff; border:none; font-family:inherit;
    font-weight:700; font-size:14px; padding:11px; border-radius:10px; cursor:pointer; min-height:44px; }
  .btn-contacto:active { filter:brightness(.95); }
  .btn-contacto.contactado, .btn-contacto:disabled { background:#DCFCE7; color:#166534; cursor:default; }
  .contacto-accesos { display:flex; flex-wrap:wrap; gap:6px; margin-top:8px; }
  .acc-link { flex:1 1 0; min-width:0; display:flex; align-items:center; justify-content:center; gap:4px;
    text-decoration:none; font-family:inherit; font-size:12.5px; font-weight:700; white-space:nowrap;
    padding:9px 4px; border-radius:9px; min-height:44px; border:none; color:#fff; }
  .acc-link:active { filter:brightness(.92); }
  .ico-wa { vertical-align:-4px; flex:none; }
  .acc-link .ico-wa { flex:0 0 auto; display:block; vertical-align:0; }
  .acc-link.acc-wa { background:#25D366; }
  .acc-link.acc-call { background:#fff; color:#0F172A; border:1px solid #CBD5E1; }
  .acc-link.acc-map { background:#1F5AA8; }
  .btn-ver-info { flex:1 1 100%; margin-top:2px; padding:12px; border-radius:9px;
    background:#EFF6FF; border:1px solid #BFDBFE; color:#1F5AA8; font-family:inherit;
    font-size:14px; font-weight:700; cursor:pointer; min-height:46px; }
  .btn-ver-info:active { filter:brightness(.97); }
  /* Colores de la card según estado */
  .card-wrap.is-entregado > .card, .card-wrap.is-entregado > .gestion-top { border-color:#93C5FD; background:#EFF6FF; }
  .card-wrap.is-cobrado > .card, .card-wrap.is-cobrado > .gestion-top { border-color:#FCD34D; background:#FFFBEB; }
  .card-wrap.is-pago-adelantado > .card, .card-wrap.is-pago-adelantado > .gestion-top { border-color:#F59E0B; background:#FFFBEB; }
  .estado-hint { margin-top:6px; font-size:12px; font-weight:600; color:var(--gris); }
  header .ganado { margin-top:3px; font-weight:800; font-variant-numeric:tabular-nums;
    white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  header .ganado:empty { display:none; }
  header .ganado .proy { font-weight:600; opacity:.75; font-size:12px; }
  .pago-adelantado-txt { margin-top:8px; font-size:13px; font-weight:800; color:#B45309;
    background:#FEF3C7; border:1px solid #FCD34D; border-radius:9px; padding:8px 10px; text-align:center; }
  /* Pago por adelantado: en la card CERRADA el chip del monto se reemplaza por
     "YA PAGÓ" (el JS oculta .monto y muestra .monto-pagado). Dejar la cifra a la
     vista invita a cobrar de nuevo, que es justo lo que hay que evitar. */
  .monto-pagado { font-weight:800; color:#166534; white-space:nowrap;
    background:#DCFCE7; border:1px solid #BBF7D0; border-radius:8px; padding:2px 8px; }
  /* El botón vive dentro del detalle ("Ver toda la información"), no en la card
     cerrada: marcar un pago no debe estar a un toque de distancia por accidente. */
  .btn-pago-adelantado { flex:1 1 100%; margin-top:10px; padding:11px; border-radius:9px;
    border:1px dashed #86EFAC; background:#fff; color:#166534; font-family:inherit;
    font-size:13.5px; font-weight:700; cursor:pointer; min-height:44px; }
  .btn-pago-adelantado:active { filter:brightness(.97); }
  .btn-pago-adelantado.activo { background:#166534; border:1px solid #166534; color:#fff; }
  .cobro-monto.pagado { text-decoration:line-through; opacity:.55; }
  .card-wrap.is-reagendado > .card, .card-wrap.is-reagendado > .gestion-top { border-color:#F87171; background:#FEF2F2; }
  .card-wrap.is-reagendado > .gestion-top { border-bottom:2px solid #FECACA; }
  .card-wrap.is-contactado > .card, .card-wrap.is-contactado > .gestion-top { border-color:#86EFAC; background:#F0FDF4; }
  .card-wrap.is-pendiente-reagendar > .card, .card-wrap.is-pendiente-reagendar > .gestion-top { border-color:#CBD5E1; background:#F1F5F9; }
  .card-wrap.oculto-anterior { display:none; }
  /* Card compacta "entregado · falta cobrar": la franja de gestión de arriba queda
     IGUAL (mismo flujo); solo el cuerpo se pliega. "Ver más" lo expande. */
  .card-wrap.cobro-pendiente:not(.cobro-abierta) > .card { display:none; }
  .card-wrap:not(.cobro-pendiente) > .cobro-mini { display:none; }
  /* Compacta: los chips de reagendada sobran (abajo ya dice "Entregado el ...");
     al expandir con "Ver más" vuelven a verse. */
  .card-wrap.cobro-pendiente:not(.cobro-abierta) .reagendada-chip,
  .card-wrap.cobro-pendiente:not(.cobro-abierta) .fecha-original-chip { display:none !important; }
  .cobro-mini { border:1px solid #93C5FD; border-top:none; background:#EFF6FF;
    border-radius:0 0 14px 14px; padding:10px 12px; }
  .card-wrap.cobro-abierta > .cobro-mini { border-radius:0; border-bottom:1px dashed #BFDBFE; }
  .cobro-mini-row { display:flex; align-items:center; gap:10px; }
  .cobro-mini-info { flex:1 1 auto; min-width:0; font-size:14px; }
  .cobro-chip { background:#DBEAFE; color:#1D4ED8; font-weight:800; font-size:11.5px;
    border-radius:999px; padding:2px 9px; white-space:nowrap; }
  /* Chip centrado ARRIBA, montado sobre el borde. La card gana margen superior para
     que el chip no se encime con la card anterior (aire entre cards). */
  .card-wrap.cobro-pendiente { position:relative; margin-top:18px; }
  /* Aire arriba en la franja de gestión: que el chip centrado no choque con la
     fecha ni los botones Entregado/Cobrado. */
  .card-wrap.cobro-pendiente > .gestion-top { padding-top:17px; }
  .cobro-chip-top { position:absolute; top:-10px; left:50%; transform:translateX(-50%);
    z-index:2; border:1.5px solid #93C5FD; box-shadow:0 1px 4px rgba(30,64,175,.18); }
  .cobro-monto { color:#166534; }
  .cobro-cond { font-size:12px; font-weight:700; color:var(--gris); white-space:nowrap; }
  .cobro-sub { margin-top:3px; font-size:12.5px; color:var(--gris); font-weight:600; }
  /* Botones a la DERECHA, apilados y del MISMO tamaño. */
  .cobro-mini-btns { display:flex; flex-direction:column; gap:6px; flex:0 0 126px; }
  .btn-cobrar, .btn-cobro-mas { display:inline-flex; align-items:center; justify-content:center;
    width:100%; box-sizing:border-box; padding:9px 10px; border-radius:11px; }
  .btn-cobrar { gap:7px; background:#25D366; color:#fff; font-weight:800;
    text-decoration:none; font-size:14px; }
  .btn-cobrar:active { filter:brightness(.95); }
  .btn-cobro-mas { background:#fff; border:1px solid var(--linea); font-weight:700;
    color:var(--azul); font-size:13px; }
  /* Entrega NUEVA (este dispositivo no la había visto): destaque suave azulado.
     El chip "✨ Nuevo" flota sobre la esquina; la memoria vive en localStorage. */
  .card-wrap.card-nueva { position:relative; margin-top:18px; border-radius:14px;
    box-shadow:0 0 0 2px #93C5FD, 0 4px 16px rgba(59,130,246,.28); }
  .card-wrap.card-nueva::before { content:"✨ Nuevo"; position:absolute; top:-9px; right:12px;
    background:#3B82F6; color:#fff; font-size:11px; font-weight:800; letter-spacing:.2px;
    padding:2px 10px; border-radius:999px; box-shadow:0 1px 4px rgba(30,64,175,.35); z-index:2; }
  /* "Falta actualizar la fecha" (tras avisar, mientras no se mueve la fecha) */
  .btn-contacto.falta-fecha, .btn-contacto.falta-fecha:disabled { background:#FEF3C7; color:#92600A; border:1px solid #FCD34D; }
  /* Brillo del reagendar cuando hay que reposicionar (la primera vez) */
  .gt-fecha.glow { animation: glow-pulse 1.1s ease 3; }
  @keyframes glow-pulse { 0%,100% { box-shadow:0 0 0 0 rgba(217,119,6,0); } 50% { box-shadow:0 0 0 5px rgba(217,119,6,.5); } }
  /* Animación de "completada con éxito" (genérica: cards y tareas) */
  .celebrando { position:relative; }
  .celebra-overlay { position:absolute; inset:0; z-index:7; display:flex; align-items:center;
    justify-content:center; text-align:center; padding:18px; border-radius:14px;
    background:#FCD34D; color:#7C2D12; font-weight:800; font-size:17px; line-height:1.3;
    box-shadow:0 0 0 2px #F59E0B inset; animation:celebra-in .35s ease both; }
  @keyframes celebra-in { from { opacity:0; transform:scale(.94); } to { opacity:1; transform:scale(1); } }
  .colapsando { overflow:hidden; opacity:0;
    transition:height .5s ease, opacity .5s ease, margin .5s ease; }
  /* Salir por la izquierda (al des-marcar en "Ver completadas") */
  .saliendo-anim { overflow:hidden;
    transition:transform .32s ease, opacity .32s ease, height .35s ease, margin .35s ease; }
  /* Confirmación dentro de la card */
  .card-wrap.con-confirm, .tarea-card.con-confirm { position:relative; }
  .confirm-overlay { position:absolute; inset:0; z-index:9; display:flex; flex-direction:column;
    align-items:center; justify-content:center; gap:12px; text-align:center; padding:14px; border-radius:14px;
    background:rgba(254,242,242,.98); border:2px solid #F87171; animation:celebra-in .25s ease both; }
  .conf-msg { font-weight:800; color:#991B1B; font-size:14px; line-height:1.3; }
  .conf-acc { display:flex; gap:10px; }
  .conf-no, .conf-si { font-family:inherit; font-weight:700; font-size:13px; padding:10px 16px; border-radius:9px; cursor:pointer; min-height:42px; }
  .conf-no { background:#fff; border:1px solid var(--linea); color:var(--tinta); }
  .conf-si { background:#DC2626; border:none; color:#fff; }
  /* Título del modo "Ver completadas": flota justo encima del botón */
  .modo-titulo { position:fixed; bottom:72px; left:50%; transform:translateX(-50%);
    width:calc(100% - 24px); max-width:536px; z-index:30; margin:0;
    font-weight:800; color:#166534; background:#DCFCE7; border:1px solid #BBF7D0;
    border-radius:10px; padding:9px 12px; text-align:center; font-size:13px;
    box-shadow:0 4px 14px rgba(15,23,42,.18); }
  /* Tareas (limpiezas / retiros) interactivas */
  .tarea-lista { margin:8px 0 0; }
  /* Agrupación por día: encabezado de fecha por bloque */
  .tarea-dia { margin-top:6px; }
  .tarea-dia.oculto { display:none; }
  .dia-cab { font-size:12.5px; font-weight:800; color:var(--gris); text-transform:capitalize;
    letter-spacing:.3px; margin:10px 2px 6px; padding-bottom:4px; border-bottom:1px solid var(--linea); }
  .tarea-card { background:#fff; border:1px solid var(--linea); border-radius:12px; padding:11px 13px; margin-bottom:8px; }
  .tarea-info { display:flex; align-items:flex-start; gap:10px; }
  .tarea-card .btn-contacto, .tarea-card .contacto-accesos { margin-top:8px; }
  /* "Coordinar con el cliente" abre WhatsApp -> verde WhatsApp + su logo. */
  .btn-coordinar { background:#25D366; display:flex; align-items:center; justify-content:center; gap:6px; }
  .btn-coordinar .ico-wa { vertical-align:0; }
  /* "Realizada" es VERDE pero distinto del de WhatsApp (verde bosque, más oscuro). */
  .btn-realizada { width:100%; margin-top:8px; background:#15803D; color:#fff; border:none;
    font-family:inherit; font-weight:800; font-size:14px; padding:12px; border-radius:10px; cursor:pointer; min-height:46px; }
  .btn-realizada:active { filter:brightness(.95); }
  .tarea-card.oculto-anterior, .tarea-card.oculto-futuro, .tarea-card.oculto-no-entregado { display:none; }
  .card-wrap.oculto-eliminado { display:none; }
  /* Botón eliminar (dentro del detalle, al final): X roja discreta con confirmación */
  .detalle-danger { margin-top:12px; padding-top:10px; border-top:1px solid var(--linea); text-align:right; }
  .btn-eliminar { font-family:inherit; font-weight:700; font-size:13px; padding:8px 14px; border-radius:9px;
    background:#fff; color:#DC2626; border:1px solid #FCA5A5; cursor:pointer; min-height:40px; }
  .btn-eliminar:active { background:#FEF2F2; }
  .sacar-ops { display:grid; grid-template-columns:1fr 1fr; gap:8px; margin-top:10px; }
  .sacar-op { min-height:52px; border:1.5px solid var(--linea); border-radius:11px; background:#fff; font:inherit;
    font-size:15px; font-weight:700; color:var(--tinta); cursor:pointer; }
  .sacar-op.on { border-color:#1F5AA8; background:#EFF6FF; color:#1F5AA8; }
  .sacar-modal input[type=date], .sacar-modal textarea { width:100%; box-sizing:border-box; font:inherit; font-size:16px;
    padding:10px; border:1.5px solid #CBD5E1; border-radius:10px; margin-top:4px; }
  .sacar-fecha, .sacar-com { margin-top:12px; }
  .btn-modal.peligro { background:#DC2626; color:#fff; border-color:#DC2626; }
  .btn-modal:disabled { opacity:.5; }
  .deshacer-toast { position:fixed; left:12px; right:12px; bottom:calc(84px + env(safe-area-inset-bottom)); z-index:60;
    display:flex; align-items:center; gap:10px; background:#0F172A; color:#fff; border-radius:12px; padding:12px 14px;
    font-weight:600; font-size:15px; box-shadow:0 8px 24px rgba(0,0,0,.25); }
  .deshacer-toast span { flex:1 1 auto; }
  .deshacer-toast button { flex:none; background:none; border:none; color:#93C5FD; font:inherit; font-weight:800; font-size:15px; padding:6px; cursor:pointer; }
  .perd-volver { margin-top:6px; min-height:36px; padding:0 12px; border-radius:9px; border:1.5px solid #1F5AA8; background:#fff;
    color:#1F5AA8; font:inherit; font-size:13px; font-weight:700; cursor:pointer; }
  .comision-mini { margin-top:2px; font-size:14px; color:#92600A; display:flex; flex-wrap:wrap; align-items:baseline; gap:4px 8px; }
  .comision-mini b { font-size:16px; }
  .comision-mini .cm-base { color:var(--gris); font-size:12px; }
  .comision-mini.comision-no { color:var(--gris); }
  /* Panel de comisión */
  .comision-panel { background:#fff; border:1px solid var(--linea); border-radius:16px; padding:16px;
    margin:6px 0 16px; box-shadow:0 2px 10px rgba(124,58,237,.08); border-top:4px solid #7C3AED; }
  .cp-head { display:flex; align-items:center; justify-content:space-between; }
  .cp-titulo { font-size:15px; font-weight:800; color:#5B21B6; text-transform:uppercase; letter-spacing:.5px; }
  .cp-total { display:flex; align-items:baseline; justify-content:space-between; margin-top:10px; gap:10px; }
  .cp-total-lbl { font-size:13px; color:var(--gris); font-weight:600; }
  .cp-total-val { font-size:30px; font-weight:800; color:#5B21B6; font-variant-numeric:tabular-nums; }
  .cp-sub { margin-top:4px; font-size:13px; color:var(--gris); }
  .cp-lista { list-style:none; margin:14px 0 0; padding:0; }
  .cp-row { display:flex; align-items:center; gap:8px; padding:9px 0; border-top:1px solid var(--linea); font-size:14px; }
  .cp-cli { flex:1 1 auto; min-width:0; font-weight:600; overflow-wrap:anywhere; }
  .cp-chip { font-size:10px; font-weight:700; padding:2px 8px; border-radius:20px; white-space:nowrap; text-transform:uppercase; letter-spacing:.4px; }
  .cp-chip.cp-pagada { color:#166534; background:#DCFCE7; }
  .cp-monto { font-weight:800; color:#5B21B6; font-variant-numeric:tabular-nums; white-space:nowrap; }
  .cp-row-pagada .cp-monto, .cp-row-pagada .cp-cli { opacity:.5; text-decoration:line-through; }
  .cp-toggle { font-family:inherit; font-size:12px; font-weight:600; padding:6px 9px; border-radius:8px;
    border:1px solid var(--linea); background:#fff; color:var(--azul); cursor:pointer; white-space:nowrap; }
  .cp-toggle.on { background:#DCFCE7; border-color:#BBF7D0; color:#166534; }
  .cp-vacio { color:var(--gris); font-size:13px; margin-top:10px; }
  .estado-online { margin:0 0 12px; padding:10px 14px; border-radius:10px; font-size:13px; font-weight:600;
    background:#FEF2F2; color:#B91C1C; border:1px solid #FECACA; }
  .estado-online[hidden] { display:none; }
  /* (11-dic-2026) Buscador debajo de «Ver completadas»: letra y botones grandes (lo usan personas
     mayores en el celular). La ✕ borra y vuelve a la lista de antes. */
  .buscador { margin:4px 0 14px; }
  .busca-caja { position:relative; }
  .busca-input { display:block; box-sizing:border-box; width:100%; min-height:54px; margin:0;
    padding:12px 58px 12px 42px; border:2px solid #94A3B8; border-radius:14px; background:#fff;
    color:var(--tinta); font:inherit; font-size:18px; line-height:1.3; -webkit-appearance:none; appearance:none; }
  /* El texto de ayuda no cabe en una línea en un celular (≈400px a 18px): el placeholder queda
     transparente y se muestra .busca-ayuda encima, que sí se parte en dos líneas. Se esconde
     apenas hay texto (:placeholder-shown). */
  .busca-input::placeholder { color:transparent; opacity:0; }
  .busca-ayuda { position:absolute; left:42px; right:12px; top:50%; transform:translateY(-50%);
    font-size:17px; line-height:1.2; color:#64748B; pointer-events:none; }
  .busca-input:not(:placeholder-shown) ~ .busca-ayuda { display:none; }
  .busca-input:focus { outline:none; border-color:var(--azul); box-shadow:0 0 0 3px rgba(31,90,168,.18); }
  .busca-lupa { position:absolute; left:12px; top:50%; transform:translateY(-50%); font-size:18px;
    line-height:1; pointer-events:none; opacity:.75; }
  .busca-borrar { position:absolute; right:3px; top:50%; transform:translateY(-50%); width:48px; height:48px;
    border:0; border-radius:12px; background:#E2E8F0; color:var(--tinta); font-size:22px; font-weight:700;
    line-height:1; cursor:pointer; -webkit-tap-highlight-color:transparent; }
  .busca-borrar:active { background:#CBD5E1; }
  .busca-borrar[hidden] { display:none; }
  .busca-res { margin:8px 2px 0; font-size:17px; font-weight:700; color:var(--tinta); }
  .busca-res.nada { color:#B45309; }
  .busca-res[hidden] { display:none; }
  /* buscando: solo las tarjetas que calzan (también las de un día plegado), sin limpiezas/retiros,
     sin el pie de perdidos ni el letrero del modo completadas */
  body.buscando .vista[data-vista="entregas"] section.agregado,
  body.buscando #perdidos-pie, body.buscando .pie-perdidos, body.buscando .modo-titulo { display:none !important; }
  body.buscando section.colapsada-dia > .card-wrap:not(.oculto-anterior):not(.oculto-eliminado) { display:block !important; }
  /* Pestañas de vista (Entregas / Comisión) */
  .vistas { display:flex; gap:8px; margin:0 0 14px; }
  .vista-btn { flex:1 1 0; padding:11px; border:1px solid var(--linea); background:#fff; color:var(--gris);
    font-family:inherit; font-size:14px; font-weight:700; border-radius:11px; cursor:pointer; min-height:46px; }
  .vista-btn:active { filter:brightness(.96); }
  .vista-btn.activo { background:var(--azul); color:#fff; border-color:var(--azul); }
  .vista[hidden] { display:none; }
  /* Vista MES: el resumen del mes, al que se llega tocando la ganancia de la cabecera */
  header .ganado { cursor:pointer; }
  header .ganado::after { content:' ›'; opacity:.6; font-weight:600; }
  .mes-sel { display:flex; gap:8px; align-items:center; margin:0 0 12px; }
  .mes-sel select { flex:1 1 auto; padding:10px 12px; border:1px solid var(--linea); border-radius:10px;
    background:#fff; color:var(--tinta); font-family:inherit; font-size:15px; font-weight:700;
    min-height:44px; }
  .mes-cifras { display:grid; grid-template-columns:1fr 1fr; gap:8px; margin:0 0 14px; }
  .mes-c { background:#fff; border:1px solid var(--linea); border-radius:12px; padding:12px 14px; }
  .mes-c .r { font-size:11px; font-weight:700; letter-spacing:.4px; text-transform:uppercase; color:var(--gris); }
  .mes-c .v { font-size:21px; font-weight:800; font-variant-numeric:tabular-nums; margin-top:2px;
    line-height:1.15; }
  .mes-c.total { grid-column:1 / -1; background:var(--azul); border-color:var(--azul); }
  .mes-c.total .r, .mes-c.total .v { color:#fff; }
  .mes-c.total .v { font-size:26px; }
  .mes-c.ok .v { color:#15803D; }
  .mes-c.falta { background:#FFFBEB; border-color:#FCD34D; }
  .mes-c.falta .v { color:#92600A; }
  .mes-lista { background:#fff; border:1px solid var(--linea); border-radius:12px; overflow:hidden; }
  .mes-f { display:flex; align-items:center; gap:10px; padding:11px 14px; border-bottom:1px solid var(--linea);
    font-size:14px; }
  .mes-f:last-child { border-bottom:none; }
  .mes-f .d { flex:none; width:22px; color:var(--gris); font-variant-numeric:tabular-nums; font-size:13px; }
  .mes-f .cli { flex:1 1 auto; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .mes-f .mto { flex:none; font-variant-numeric:tabular-nums; font-weight:700; }
  .mes-f .mto-c { margin-left:4px; font-size:11px; font-weight:600; color:var(--gris); white-space:nowrap; }
  .mes-f.pend { background:#FFFBEB; }
  .mes-f.pend .mto { color:#92600A; }
  .mes-f .et { flex:none; font-size:11px; font-weight:700; color:var(--gris); width:74px; text-align:right; }
  .mes-f.pend .et { color:#92600A; }
  .mes-tit { font-size:13px; font-weight:800; color:var(--gris); text-transform:uppercase;
    letter-spacing:.4px; margin:18px 0 8px; display:flex; justify-content:space-between;
    align-items:center; gap:10px; }
  .mes-filtro { display:flex; gap:6px; margin:0 0 10px; }
  .mes-filtro button { flex:1 1 0; padding:9px 8px; border:1px solid var(--linea); background:#fff;
    color:var(--gris); font-family:inherit; font-size:13px; font-weight:700; border-radius:9px;
    cursor:pointer; min-height:40px; }
  .mes-filtro button.on { background:var(--azul); color:#fff; border-color:var(--azul); }
  .mes-filtro button.on.falta { background:#B45309; border-color:#B45309; }
  .mes-vacio { color:var(--gris); font-size:14px; padding:18px 14px; text-align:center; }
  /* (19-nov-2026) Comisión distinta del 20% de siempre: etiqueta morada (ver pctTxt) */
  .com-pct-chip { display:inline-block; margin-left:6px; padding:1px 8px; border-radius:999px; background:#F3E8FF;
    color:#6B21A8; border:1px solid #D8B4FE; font-size:12px; font-weight:800; white-space:nowrap; vertical-align:middle; }
  .com-dir .com-pct-chip { margin-left:0; margin-top:3px; }
  .com-pct-chip.com-nota { white-space:normal; border-radius:10px; line-height:1.35; padding:3px 9px; }
  .com-monto .com-pct { display:block; font-size:11px; font-weight:800; color:#6B21A8; text-align:right; }
  /* (19-nov-2026) Clientes perdidos: al final del mes y al pie de Entregas. En rojo suave: se
     distinguen de un vistazo de lo cobrado y lo por cobrar. */
  .mes-tit.perd { color:#B91C1C; margin-top:22px; }
  .mes-lista.perd { border-color:#FECACA; }
  .mes-f.perd { background:#FEF2F2; border-bottom-color:#FECACA; }
  .mes-f.perd .mto { color:#B91C1C; }
  .mes-f .cli .mot { display:block; font-size:12px; color:#991B1B; white-space:normal; overflow-wrap:anywhere; line-height:1.3; margin-top:1px; }
  .pie-perdidos { margin:22px 0 6px; }
  .pie-perdidos[hidden] { display:none; }
  body.modo-completadas .pie-perdidos { display:none !important; }
  .ver-perdidos { display:block; width:100%; padding:12px; border:1px dashed #FCA5A5; background:#fff;
    color:#B91C1C; font-size:14px; font-weight:700; border-radius:12px; cursor:pointer; font-family:inherit; min-height:46px; }
  .ver-perdidos.abierto { background:#FEF2F2; }
  .perd-hero { background:#FEF2F2; border:1px solid #FECACA; border-radius:14px; padding:14px; margin:12px 0 4px; }
  .perd-hero .r { font-size:12px; font-weight:800; text-transform:uppercase; letter-spacing:.5px; color:#B91C1C; }
  .perd-hero .v { font-size:28px; font-weight:800; color:#B91C1C; font-variant-numeric:tabular-nums; line-height:1.15; margin-top:2px; }
  .perd-hero .s { font-size:13.5px; color:#475569; margin-top:4px; }
  .perd-mes { display:flex; justify-content:space-between; gap:10px; font-size:13px; font-weight:800; color:var(--gris);
    text-transform:uppercase; letter-spacing:.4px; margin:16px 2px 8px; }
  .perd-item { background:#fff; border:1px solid var(--linea); border-radius:12px; padding:11px 13px; margin-bottom:8px;
    display:flex; gap:10px; align-items:flex-start; }
  .perd-main { flex:1 1 auto; min-width:0; }
  .perd-cli { font-weight:800; font-size:15px; overflow-wrap:anywhere; }
  .perd-dir { color:var(--gris); font-size:13px; overflow-wrap:anywhere; margin-top:1px; }
  .perd-dir a { color:#15803D; font-weight:700; text-decoration:none; }
  .perd-motivo { margin-top:4px; font-size:13.5px; font-weight:700; color:#B91C1C; overflow-wrap:anywhere; }
  .perd-monto { flex:none; font-weight:800; color:#B91C1C; font-variant-numeric:tabular-nums; white-space:nowrap; font-size:16px; text-align:right; }
  .perd-monto small { display:block; font-size:11px; font-weight:600; color:var(--gris); }
  /* Secciones agregadas (limpiezas / retiros) */
  .agregado { margin-top:22px; }
  .ag-lista { list-style:none; margin:8px 0 0; padding:0; }
  .ag-item { display:flex; align-items:flex-start; gap:10px; padding:11px 12px; margin-top:8px;
    background:#fff; border:1px solid var(--linea); border-radius:12px; font-size:14px; }
  .ag-fecha { font-variant-numeric:tabular-nums; white-space:nowrap; color:var(--gris); flex:none; min-width:64px; font-weight:600; }
  .ag-main { flex:1 1 auto; min-width:0; display:flex; flex-direction:column; gap:2px; }
  .ag-dir { color:var(--gris); font-size:13px; overflow-wrap:anywhere; }
  .ag-sub { color:var(--gris); font-size:13px; }
  .agregado .lp-badge { align-self:center; }
  .agregado .lp-valor { align-self:center; }
  /* Vista comisión: flujo de pago */
  .comision-panel { border-top-color:#B8860B; box-shadow:0 2px 10px rgba(184,134,11,.10); }
  .cp-titulo { color:#92600A; }
  .com-deuda { display:flex; justify-content:space-between; align-items:baseline; gap:10px;
    background:#FFFBEB; border:1px solid #FCD34D; border-radius:12px; padding:12px 14px; margin-top:12px; }
  .com-deuda b { font-size:24px; font-weight:800; color:#92600A; font-variant-numeric:tabular-nums; }
  .com-sec-tit { font-size:12px; text-transform:uppercase; letter-spacing:.6px; color:var(--gris);
    font-weight:700; margin:18px 2px 8px; }
  .com-card { padding:11px 13px; margin-bottom:8px; background:#FFFBEB; border:1px solid #FCD34D; border-radius:12px; }
  .com-top { display:flex; align-items:center; gap:10px; }
  .com-acciones { display:flex; flex-wrap:wrap; gap:8px; margin-top:10px; }
  .com-wa, .com-info { flex:1 1 0; min-width:0; padding:9px 6px; border-radius:9px; font-family:inherit;
    font-size:12.5px; font-weight:700; cursor:pointer; min-height:42px; }
  .com-wa { background:#16A34A; color:#fff; border:none; }
  .com-info { background:#fff; color:#1F5AA8; border:1px solid #BFDBFE; }
  .com-wa:active, .com-info:active { filter:brightness(.96); }
  .info-reag { margin-top:8px; font-weight:800; color:#B91C1C; background:#FEE2E2; border:1px solid #FCA5A5; padding:7px 10px; border-radius:8px; }
  .info-clon { margin-top:10px; }
  /* Grupos de pago (Pago 1, Pago 2…) en "Mis pagos recibidos" */
  .pago-grupo { background:#F8FAFC; border:1px solid var(--linea); border-radius:14px; padding:12px; margin-bottom:12px; }
  .pago-head { display:flex; align-items:baseline; justify-content:space-between; gap:10px; }
  .pago-tit { font-weight:800; color:#166534; }
  .pago-tot { font-weight:800; color:#166534; font-variant-numeric:tabular-nums; }
  .com-ver-transf { width:100%; margin:8px 0 10px; padding:10px; border-radius:9px; font-family:inherit;
    font-weight:700; font-size:13px; cursor:pointer; background:#fff; color:#1F5AA8; border:1px solid #BFDBFE; }
  .com-ver-transf:active { filter:brightness(.96); }
  .transf-img { max-width:100%; border-radius:10px; display:block; }
  .transf-falta { color:var(--gris); font-size:14px; padding:12px; text-align:center; }
  .com-card.com-pagada { background:#F0FDF4; border-color:#BBF7D0; opacity:.85; }
  .com-check { width:22px; height:22px; flex:none; accent-color:#16A34A; }
  .com-main { flex:1 1 auto; min-width:0; }
  .com-cli { font-weight:700; }
  .com-dir { color:var(--gris); font-size:13px; overflow-wrap:anywhere; }
  .com-monto { font-weight:800; color:#92600A; font-variant-numeric:tabular-nums; white-space:nowrap; }
  .com-pagada .com-monto { color:#166534; }
  .com-pagada-tag { font-size:10px; font-weight:700; color:#166534; background:#DCFCE7; padding:3px 8px;
    border-radius:20px; flex:none; text-transform:uppercase; letter-spacing:.4px; }
  .com-revocar { font-size:12px; font-weight:600; padding:6px 9px; border:1px solid var(--linea);
    background:#fff; border-radius:8px; color:#B91C1C; cursor:pointer; flex:none; }
  /* Barra y botón pagar: fijo al fondo del viewport (sticky no es confiable en
     iOS por la barra de Safari dinámica; con fixed queda siempre a la vista). */
  .barra-pagar { position:fixed; left:0; right:0; bottom:0; z-index:30;
    padding:10px 12px calc(10px + env(safe-area-inset-bottom));
    background:rgba(255,255,255,.97); border-top:1px solid var(--linea);
    box-shadow:0 -4px 14px rgba(15,23,42,.10); }
  .btn-pagar { width:100%; max-width:536px; margin:0 auto; display:block;
    background:#16A34A; color:#fff; border:none; font-family:inherit;
    font-size:16px; font-weight:800; padding:15px; border-radius:13px; cursor:pointer; min-height:54px; }
  .btn-pagar:disabled { background:#CBD5E1; cursor:default; }
  body.vista-comision main { padding-bottom:96px; }
  /* Modal de pago */
  .modal-bg { position:fixed; inset:0; background:rgba(15,23,42,.55); display:flex;
    align-items:flex-end; justify-content:center; z-index:50; }
  .modal { background:#fff; width:100%; max-width:520px; border-radius:18px 18px 0 0; padding:20px 18px;
    max-height:92vh; overflow:auto; box-shadow:0 -4px 24px rgba(15,23,42,.25);
    overscroll-behavior:contain; -webkit-overflow-scrolling:touch; }
  .modal h3 { margin:0 0 4px; font-size:19px; }
  /* (2-dic-2026) la ✕ queda pegada arriba: con la tabla día por día el «Cerrar» quedaba muy abajo
     y en el celular no había cómo salir. */
  .modal-x { position:sticky; top:-20px; float:right; margin:-8px -6px 0 8px; width:44px; height:44px;
    border-radius:50%; border:1px solid var(--linea); background:#fff; color:var(--tinta); font-size:20px;
    line-height:1; cursor:pointer; z-index:2; box-shadow:0 2px 8px rgba(15,23,42,.12); }
  .modal-sub { margin:0 0 8px; font-size:13px; color:var(--gris); }
  .bank { background:#F8FAFC; border:1px solid var(--linea); border-radius:12px; padding:10px 14px; margin:10px 0; font-size:14px; }
  .bank-row { display:flex; justify-content:space-between; gap:12px; padding:4px 0; }
  .bank-row span { color:var(--gris); }
  .bank-row b { font-variant-numeric:tabular-nums; text-align:right; overflow-wrap:anywhere; }
  .bank-total { border-top:1px solid var(--linea); margin-top:4px; padding-top:8px; font-size:16px; }
  .file-comp { display:block; margin-top:10px; font-size:14px; font-weight:600; color:var(--azul); }
  .file-comp input { display:block; margin-top:6px; font-weight:400; }
  .comp-preview { display:none; margin-top:10px; max-width:100%; border-radius:10px; }
  .modal-acciones { display:flex; gap:10px; margin-top:16px; }
  .btn-modal { flex:1 1 0; padding:13px; border-radius:11px; font-family:inherit; font-weight:700;
    font-size:15px; cursor:pointer; border:1px solid var(--linea); background:#fff; color:var(--tinta); }
  .btn-modal.primary { background:#16A34A; color:#fff; border-color:#16A34A; }
  /* ===== MAPA DEL DÍA (30-nov-2026, pedido de Alejandro). Por ahora solo mañana: ver MD_DIAS en el JS ===== */
  .md-abrir { display:flex; align-items:center; justify-content:center; gap:8px; width:100%; min-height:50px;
    margin:0 0 14px; padding:10px 14px; border-radius:12px; border:1.5px solid #93C5FD; background:#EFF6FF;
    color:var(--azul); font:inherit; font-size:16px; font-weight:800; cursor:pointer; }
  .md-abrir small { font-size:14px; font-weight:700; color:#475569; }
  .md-abrir:active { filter:brightness(.95); }
  body.modo-completadas .md-abrir { display:none; }
  #mapa-dia { position:fixed; inset:0; z-index:1000; background:#fff; display:none; flex-direction:column; color:var(--tinta); }
  #mapa-dia.abierto { display:flex; }
  html.md-fijo, html.md-fijo body { overflow:hidden; }
  .md-cab { flex:none; display:flex; align-items:center; gap:10px; background:var(--azul); color:#fff;
    padding:10px 12px 10px 16px; padding-top:max(10px, env(safe-area-inset-top)); }
  .md-cab-t { flex:1 1 auto; min-width:0; }
  .md-cab h2 { margin:0; font-size:18px; line-height:1.2; }
  .md-cab p { margin:2px 0 0; font-size:14px; opacity:.92; }
  .md-cerrar { flex:none; min-width:48px; min-height:48px; padding:0 14px; border:0; border-radius:12px;
    background:rgba(255,255,255,.2); color:#fff; font:inherit; font-size:16px; font-weight:800; cursor:pointer; }
  .md-cuerpo { flex:1 1 auto; min-height:0; display:flex; flex-direction:column; }
  .md-mapa { flex:1 1 auto; min-height:180px; position:relative; background:#E2E8F0; }
  .md-mapa.leaflet-container { font:inherit; }
  .md-ubicando { position:absolute; z-index:500; left:50%; top:50%; transform:translate(-50%, -50%); padding:10px 18px; border-radius:999px;
    background:rgba(255,255,255,.95); box-shadow:0 2px 10px rgba(15,23,42,.2); font-weight:800; color:var(--tinta); pointer-events:none; }
  .md-sin-mapa { position:absolute; inset:0; display:flex; flex-direction:column; align-items:center; justify-content:center;
    gap:10px; padding:20px; text-align:center; color:#475569; font-weight:700; }
  .md-panel { flex:none; max-height:46%; overflow-y:auto; -webkit-overflow-scrolling:touch; background:#fff;
    border-top:1px solid var(--linea); box-shadow:0 -4px 14px rgba(15,23,42,.08);
    padding:12px 14px calc(14px + env(safe-area-inset-bottom)); }
  .md-panel.det { max-height:62%; padding-top:4px; }
  @media (min-width:900px) {
    .md-cuerpo { flex-direction:row; }
    .md-panel, .md-panel.det { width:390px; max-height:none; border-top:0; border-left:1px solid var(--linea); box-shadow:none; }
  }
  /* teléfono acostado: el mapa a la izquierda y la lista a la derecha, si no la lista no cabe */
  @media (orientation:landscape) and (max-height:500px) {
    .md-cab { padding-top:6px; padding-bottom:6px; }
    .md-cab p { display:none; }
    .md-cuerpo { flex-direction:row; }
    .md-panel, .md-panel.det { width:min(46%, 360px); max-height:none; border-top:0; border-left:1px solid var(--linea); box-shadow:none; }
  }
  .md-acciones { display:flex; flex-wrap:wrap; gap:8px; margin:0 0 10px; }
  .md-btn { flex:1 1 130px; display:flex; align-items:center; justify-content:center; gap:6px; min-height:48px;
    padding:8px 12px; border-radius:12px; border:1px solid #CBD5E1; background:#fff; color:var(--tinta);
    font:inherit; font-size:15px; font-weight:800; text-decoration:none; cursor:pointer; text-align:center; }
  .md-btn.azul { background:var(--azul); border-color:var(--azul); color:#fff; }
  .md-btn:active { filter:brightness(.95); }
  .md-act { margin:0 0 6px; font-size:13px; color:var(--gris); }
  .md-act.ojo { color:#B45309; font-weight:700; }
  .md-fila { display:flex; align-items:center; gap:12px; width:100%; min-height:56px; padding:8px 4px; border:0;
    border-top:1px solid var(--linea); background:none; color:inherit; font:inherit; text-align:left; cursor:pointer; }
  .md-fila:active { background:#F8FAFC; }
  .md-fila-t { flex:1 1 auto; min-width:0; }
  .md-fila-t b { display:block; font-size:16px; line-height:1.25; }
  .md-fila-t span { display:block; font-size:14px; color:#475569; line-height:1.3; }
  .md-fila-e { flex:none; font-size:13px; font-weight:800; border-radius:999px; padding:2px 9px; }
  .md-det { display:flex; flex-direction:column; gap:6px; }
  .md-volver { align-self:flex-start; min-height:44px; padding:0 12px 0 4px; border:0; background:none; color:var(--azul);
    font:inherit; font-size:15px; font-weight:800; cursor:pointer; }
  .md-det-cab { display:flex; align-items:center; flex-wrap:wrap; gap:6px 10px; }
  .md-det-cab b { font-size:20px; line-height:1.2; }
  .md-det-cab span { font-size:13px; font-weight:800; border-radius:999px; padding:2px 10px; }
  .md-det p { margin:0; font-size:16px; color:#334155; line-height:1.35; }
  .md-det p.md-plata { color:#15803D; font-weight:800; }
  .md-det p.md-aprox { font-size:14px; color:#92400E; background:#FEF3C7; border-radius:10px; padding:8px 10px; }
  .md-det .md-acciones { margin:6px 0 0; }
  .md-det > .md-btn { flex:none; }
  /* los puntos del mapa: el número es cuántos baños van ahí */
  .md-ico { background:none; border:0; }
  .md-pin { width:44px; height:44px; box-sizing:border-box; border-radius:50%; background:var(--c, #1F5AA8); color:#fff;
    border:3px solid #fff; box-shadow:0 2px 7px rgba(15,23,42,.4); display:flex; align-items:center; justify-content:center;
    font-size:19px; font-weight:800; line-height:1; transition:transform .15s; }
  .md-pin.aprox { background:#DBEAFE; color:var(--c, #1F5AA8); border:3px dashed var(--c, #1F5AA8); }
  .md-pin.sel { transform:scale(1.2); box-shadow:0 0 0 4px #FACC15, 0 3px 9px rgba(15,23,42,.45); }
  .md-pin.mini { width:38px; height:38px; flex:none; font-size:16px; box-shadow:none; border-width:2px; transition:none; }
  .md-pin.hecho:not(.sel) { opacity:.75; }
  .md-pin.sin { background:#E2E8F0; border-color:#CBD5E1; }
  .md-fila.hecha .md-fila-t b, .md-fila.hecha .md-fila-t span { text-decoration:line-through; text-decoration-color:#16A34A; text-decoration-thickness:2px; color:#64748B; }
  .md-pin { position:relative; }
  .md-x { position:absolute; top:-8px; right:-9px; min-width:22px; height:22px; padding:0 5px; box-sizing:border-box;
    border-radius:999px; background:#0F172A; color:#fff; border:2px solid #fff; font-size:12px; font-weight:800; line-height:18px; text-align:center; }
  .md-yo { width:22px; height:22px; border-radius:50%; background:#2563EB; border:4px solid #fff; box-sizing:border-box;
    box-shadow:0 0 0 2px rgba(37,99,235,.35), 0 1px 4px rgba(15,23,42,.4); }
"""

# JS que carga el estado desde Supabase, cablea los controles de cada tarjeta y
# calcula/pinta el panel de comisión. No es f-string: las llaves van literales.
SCRIPT_ESTADO = r"""<script>
(function () {
  var APP = window.__APP__ || {};
  var SUPA = { url: APP.url, key: APP.key };
  var WA = APP.whatsapp || '';
  // Logo oficial de WhatsApp a color (para botones cuyo texto se fija por JS)
  var WA_SVG = '<svg class="ico-wa" width="18" height="18" viewBox="0 0 175.216 175.552" aria-hidden="true" focusable="false"><path fill="#fff" d="m12.966 161.238 10.439-38.114a73.42 73.42 0 0 1-9.821-36.772c.017-40.556 33.021-73.55 73.578-73.55 19.681.01 38.154 7.669 52.047 21.572s21.537 32.383 21.53 52.037c-.018 40.553-33.027 73.553-73.578 73.553h-.032c-12.313-.005-24.412-3.094-35.159-8.954z"/><path fill="#25D366" d="M87.184 25.227c-33.733 0-61.166 27.423-61.178 61.13a60.98 60.98 0 0 0 9.349 32.535l1.455 2.313-6.179 22.558 23.146-6.069 2.235 1.324c9.387 5.571 20.15 8.517 31.126 8.523h.023c33.707 0 61.14-27.426 61.153-61.135a60.75 60.75 0 0 0-17.895-43.251 60.75 60.75 0 0 0-43.235-17.928z"/><path fill="#fff" fill-rule="evenodd" d="M68.772 55.603c-1.378-3.061-2.828-3.123-4.137-3.176l-3.524-.043c-1.226 0-3.218.46-4.902 2.3s-6.435 6.287-6.435 15.332 6.588 17.785 7.506 19.013 12.718 20.381 31.405 27.75c15.529 6.124 18.689 4.906 22.061 4.6s10.877-4.447 12.408-8.74 1.532-7.971 1.073-8.74-1.685-1.226-3.525-2.146-10.877-5.367-12.562-5.981-2.91-.919-4.137.921-4.746 5.979-5.819 7.206-2.144 1.381-3.984.462-7.76-2.861-14.784-9.124c-5.465-4.873-9.154-10.891-10.228-12.73s-.114-2.835.808-3.751c.825-.824 1.838-2.147 2.759-3.22s1.224-1.84 1.836-3.065.307-2.301-.153-3.22-4.032-10.011-5.666-13.647"/></svg>';
  var BANCO = APP.banco || {};
  var COMPROB = APP.comprobantes || {}; // fecha de pago -> ruta de la foto del comprobante
  var META = {};
  (APP.entregas || []).forEach(function (e) { META[e.id] = e; });
  var estado = {}; // id -> {id, estado, fecha, comision_pagada, pagada_at}
  var TAREAS = {};
  (APP.tareas || []).forEach(function (t) { TAREAS[t.id] = t; });
  var GEO = APP.geo || {};     // id -> {comuna, zona, lat, lng, aprox}
  var ZONAS = APP.zonas || {}; // zona -> {label, emoji, orden}
  var tEstado = {}; // id -> {contactado, realizada, realizada_at}
  var modoCompletadas = false; // false = ver pendientes; true = ver solo completadas
  // Guardamos las DESELECCIONADAS (no las seleccionadas): así toda comisión por
  // pagar entra marcada por defecto, incluso las que llegan luego desde Supabase.
  var comDesel = null; // Set de ids que el usuario destildó
  var comPorPagar = []; // ids cobrados sin pagar (se recalcula en renderComision)
  // Publicidad (tabla cobro_publicidad): Alejandro paga los avisos y al repartidor
  // le toca una parte. Se cobra por el MISMO flujo que las comisiones; en la
  // selección viajan como 'pub:<id>' para no chocar con los ids de entregas.
  var PUB = {};          // id -> fila de cobro_publicidad
  var pubPorPagar = [];  // 'pub:<id>' pendientes (se recalcula en renderComision)
  var CARGADO = false;   // true cuando llegaron los datos vivos (o el caché): recién ahí se pintan cifras en la cabecera
  /* CARGA EN DOS PASOS (15-nov-2026). Antes se bajaban TODAS las tarjetas ya armadas (233, ~570 KB
     comprimidos) y se metían todas a la página aunque solo se ven las pendientes (18 de 217): en un
     celular eran 5 a 6 segundos de carga y casi medio segundo de espera en cada toque. Ahora:
     (1) el estado + los DATOS de cada entrega, sin la tarjeta armada (~60 KB), que alcanzan para la
     cabecera, la comisión, el mes y el reparto de hoy; (2) solo las tarjetas que se ven, y de esas
     solo las que cambiaron desde la última visita (caché local por `updated_at`). Las completadas se
     traen al tocar «Ver completadas». */
  var ROWS = [];         // filas livianas de ESTA vista (sin card_html), en el orden del servidor
  var FILA = {};         // id -> fila liviana
  var TARJ = {};         // id -> {u: updated_at, h: card_html} (memoria + caché local)
  var EN_DOM = {};       // id -> .card-wrap ya puesta en la página
  var NUEVAS = {};       // ids que este teléfono no había visto (✨ Nuevo)
  var COL_A_ID = {};     // id de la columna de Supabase -> id de la entrega (casi siempre el mismo)
  var VISTA_ACTUAL = 'entregas';
  var comisionSucia = true; // la pestaña Comisión se arma recién cuando se mira (ver refrescarComision)
  var Q = APP.q || {};   // las consultas de lectura (las mismas que salen desde el <head>)
  var raf = (typeof requestAnimationFrame === 'function') ? requestAnimationFrame : function (f) { return setTimeout(f, 16); };
  /* UNA PÁGINA POR REPARTIDOR (16-oct-2026, relevo del dixdybot). Sin `?repartidor=` esta es la lista
     de siempre y muestra SOLO las tarjetas sin marca de relevo. Con `?repartidor=<id>` muestra SOLO las
     que el despacho marcó para ese relevo (`data.repartidor_relevo`). Nunca se mezclan: una vez
     llegaron dos personas al mismo punto. El caché local va por vista, para que un teléfono que abrió
     las dos no muestre la lista equivocada sin señal. */
  /* (7-nov-2026) CADA PÁGINA SE ABRE CON SU CLAVE: la lista de siempre ya no es la página sin parámetro,
     es `?repartidor=CLAVE_PRINCIPAL` (destaperapido.cl/entregas la agrega sola). Sin clave no se muestra
     NADA, ni siquiera las horneadas: así un relevo que le borra la clave al enlace no ve la lista del otro. */
  var CLAVE_PRINCIPAL = 'p-9t4kqv';
  var VISTA_PARAM = (function () {
    try { return String(new URLSearchParams(location.search).get('repartidor') || '').trim().toLowerCase(); }
    catch (e) { return ''; }
  })();
  var SIN_VISTA = VISTA_PARAM === '';
  var REPARTIDOR_VISTA = (VISTA_PARAM === CLAVE_PRINCIPAL) ? '' : VISTA_PARAM;
  function esDeEstaVista(row) {
    if (SIN_VISTA) { return false; }
    var rel = String(((row && row.data) || {}).repartidor_relevo || '').trim().toLowerCase();
    return REPARTIDOR_VISTA ? rel === REPARTIDOR_VISTA : rel === '';
  }
  var SUFIJO_VISTA = REPARTIDOR_VISTA ? ':' + REPARTIDOR_VISTA : '';
  var CACHE_ENT = 'entregas_cache_v1' + SUFIJO_VISTA, CACHE_EST = 'estado_cache_v1', CACHE_PUB = 'publicidad_cache_v1';
  /* (15-nov-2026) caché v2, más chica: los datos de las entregas sin la tarjeta armada, y aparte solo
     las tarjetas de la lista (pendientes). La v1 guardaba TODO (~1,7 MB) y ya rozaba el límite del
     navegador; se lee solo como respaldo sin red y se borra tras la primera carga viva. */
  var CACHE_LITE = 'entregas_lite_v2' + SUFIJO_VISTA, CACHE_TARJ = 'tarjetas_v2' + SUFIJO_VISTA;
  // hasta cuándo están al día las tarjetas de este teléfono (el <head> pide de una vez las que cambiaron después)
  var CACHE_DESDE = 'tarjetas_v2_desde:' + VISTA_PARAM;
  function cacheGet(k) { try { return JSON.parse(localStorage.getItem(k) || 'null'); } catch (e) { return null; } }
  function cacheSet(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* sin espacio o modo privado */ } }
  function cacheDel(k) { try { localStorage.removeItem(k); } catch (e) { /* modo privado */ } }
  /* Lecturas SIN cabeceras propias: la llave va en la URL (Supabase la acepta así), y entonces el
     navegador no hace la consulta previa de CORS (OPTIONS) antes de cada lectura: un viaje de ida y
     vuelta menos. Las escrituras siguen con cabeceras (esas sí la necesitan). Si la red se cuelga,
     a los 30 s se corta y la página sigue con lo guardado en el teléfono. */
  function leer(ruta, ms) {
    var ctl = (typeof AbortController === 'function') ? new AbortController() : null;
    var t = ctl ? setTimeout(function () { ctl.abort(); }, ms || 30000) : null;
    var url = SUPA.url + ruta + (ruta.indexOf('?') === -1 ? '?' : '&') + 'apikey=' + encodeURIComponent(SUPA.key);
    return fetch(url, ctl ? { signal: ctl.signal } : undefined)
      .then(function (r) { return r.ok ? r.json() : null; })
      .catch(function (e) { console.warn(e); return null; })
      .then(function (x) { if (t) { clearTimeout(t); } return x; });
  }
  function esPub(id) { return String(id).indexOf('pub:') === 0; }
  function pubIdDe(id) { return String(id).slice(4); }
  function pubActivos() {
    return Object.keys(PUB).filter(function (id) { return !PUB[id].eliminado; })
      .sort(function (a, b) { return String(PUB[b].hasta || '').localeCompare(String(PUB[a].hasta || '')); });
  }
  function pubPendientes() { return pubActivos().filter(function (id) { return !PUB[id].pagado; }); }
  function pubPeriodo(pb) {
    var d = String(pb.desde || ''), h = String(pb.hasta || '');
    return (d && h) ? (fechaLarga(d) + ' al ' + fechaLarga(h)) : (h || d);
  }
  function pubPeriodoCorto(pb) {
    var d = String(pb.desde || ''), h = String(pb.hasta || '');
    if (!d || !h) { return h || d; }
    var fd = fechaLarga(d), fh = fechaLarga(h);
    if (d.slice(0, 4) === h.slice(0, 4)) { fd = fd.replace(/\s*\d{4}$/, ''); }
    return fd + ' al ' + fh;
  }
  function pubPorc(pb) { var f = Number(pb.fraccion); return isFinite(f) && f > 0 ? Math.round(f * 100) + '%' : 'tu parte'; }
  // Monto y etiqueta de un ítem seleccionable (comisión de entrega o publicidad).
  function montoSel(id) {
    if (esPub(id)) { var pb = PUB[pubIdDe(id)]; return pb ? (Number(pb.monto) || 0) : 0; }
    return META[id] ? META[id].comision : 0;
  }
  function labelSel(id) {
    if (esPub(id)) { var pb = PUB[pubIdDe(id)] || {}; return 'Publicidad ' + (pb.campana || '') + ' (' + pubPorc(pb) + ')'; }
    // (19-nov) si la comisión no es la de siempre, el detalle del pago y el WhatsApp lo dicen
    return ((META[id] || {}).cliente || id) + (pctTxt(id) ? ' (' + pctTxt(id) + ')' : '');
  }
  var SEL_KEY = 'comision_desel_v1';

  // Etiqueta + colores del badge según estado.
  var ESTADOS = {
    'pendiente': ['Pendiente', '#B45309', '#FEF3C7'],
    'en-camino': ['En camino', '#1E40AF', '#DBEAFE'],
    'entregado': ['Entregado', '#1E40AF', '#DBEAFE'],
    'cobrado':   ['Cliente ya pagó', '#92600A', '#FEF3C7'],
    'pagado-pendiente': ['Pagó · falta entregar', '#B45309', '#FEF3C7']
  };
  // entregado y cobrado son dimensiones independientes (un cliente puede pagar
  // adelantado: cobrado sin estar entregado => estado 'pagado-pendiente').
  function entregadoDe(id) { var e = estadoDe(id); return e === 'entregado' || e === 'cobrado'; }
  function cobradoDe(id) { var e = estadoDe(id); return e === 'cobrado' || e === 'pagado-pendiente'; }
  function eliminadoDe(id) { var st = estado[id]; return !!(st && st.eliminado); }
  // Fecha ISO (AAAA-MM-DD) de hoy y de hoy+N (medianoche local). Comparables como texto.
  function isoDesplazado(dias) {
    var d = new Date(); d.setHours(0, 0, 0, 0); d.setDate(d.getDate() + (dias || 0));
    return d.getFullYear() + '-' + ('0' + (d.getMonth() + 1)).slice(-2) + '-' + ('0' + d.getDate()).slice(-2);
  }
  function parentEntId(tid) { return String(tid).split('::')[0]; }
  var MESES = ['ene','feb','mar','abr','may','jun','jul','ago','sep','oct','nov','dic'];
  var MESESL = ['enero','febrero','marzo','abril','mayo','junio','julio','agosto','septiembre','octubre','noviembre','diciembre'];
  var DIAS = ['lunes','martes','miércoles','jueves','viernes','sábado','domingo'];
  var PROG = '<span class="prog"><span class="prog-bar"><span class="prog-fill"><span class="prog-truck">🚚</span></span></span><span class="prog-num"></span></span>';

  function clp(n) { return '$' + (Math.round(Number(n) || 0)).toLocaleString('es-CL'); }
  function escapeHtml(s) {
    return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) {
      return { '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;' }[c];
    });
  }
  function fechaLarga(iso) {
    var p = (iso || '').split('-');
    if (p.length !== 3) return iso;
    return parseInt(p[2], 10) + ' ' + (MESES[parseInt(p[1], 10) - 1] || '') + ' ' + p[0];
  }
  var DIAS_CORTOS = ['dom', 'lun', 'mar', 'mié', 'jue', 'vie', 'sáb'];
  // «vie 11 dic» para el botón de la fecha de la tarjeta
  function fechaBoton(iso) {
    var p = (iso || '').split('-');
    if (p.length !== 3) { return 'Poner fecha'; }
    var d = new Date(+p[0], +p[1] - 1, +p[2]);
    return DIAS_CORTOS[d.getDay()] + ' ' + (+p[2]) + ' ' + String(MESES[+p[1] - 1] || '').slice(0, 3);
  }
  function isoOf(d) {
    return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
  }
  function todayISO() { return isoOf(new Date()); }
  function diaRelativo(effISO) {
    var now = new Date();
    var hoy = isoOf(now);
    var man = isoOf(new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1));
    if (effISO && effISO < hoy) return 'a la brevedad';
    if (effISO === hoy) return 'hoy';
    if (effISO === man) return 'mañana';
    var p = (effISO || '').split('-');
    if (p.length === 3) return 'el ' + parseInt(p[2], 10) + ' de ' + (MESESL[parseInt(p[1], 10) - 1] || '');
    return 'pronto';
  }
  function headers(extra) {
    var h = { 'apikey': SUPA.key, 'Authorization': 'Bearer ' + SUPA.key };
    if (extra) { for (var k in extra) h[k] = extra[k]; }
    return h;
  }
  function qCard(id) { return document.querySelector('.card-wrap[data-id="' + String(id).replace(/"/g, '\\"') + '"]'); }

  function estadoDe(id) {
    var st = estado[id];
    if (st && st.estado) return st.estado;
    return (META[id] && META[id].estado) || 'pendiente';
  }
  function fechaDe(id) {
    var st = estado[id];
    if (st && st.fecha) return st.fecha;
    return (META[id] && META[id].fecha) || '';
  }
  function pagadaDe(id) {
    var st = estado[id];
    if (st && typeof st.comision_pagada === 'boolean') return st.comision_pagada;
    return !!(META[id] && META[id].comision_pagada);
  }
  function contactadoDe(id) { var st = estado[id]; return !!(st && st.contactado); }
  function reagendarAvisadoDe(id) { var st = estado[id]; return !!(st && st.reagendar_avisado); }
  // Entrega contactada pero vencida sin entregar: hay que reagendar con el cliente.
  function requiereReagendar(id) {
    return estadoDe(id) === 'pendiente' && contactadoDe(id) && !!fechaDe(id) && fechaDe(id) < todayISO();
  }
  function pendienteReagendar(id) { return requiereReagendar(id) && !reagendarAvisadoDe(id); }
  function faltaActualizarFecha(id) { return requiereReagendar(id) && reagendarAvisadoDe(id); }
  function pagadaAtDe(id) {
    var st = estado[id];
    if (st && st.pagada_at) return st.pagada_at;
    return (META[id] && META[id].pagada_at) || '';
  }

  function pintarCard(card) {
    var id = card.getAttribute('data-id');
    var est = estadoDe(id);
    var fOrig = card.getAttribute('data-fecha');
    var fAct = fechaDe(id);
    var reagendado = !!(fAct && fOrig && fAct !== fOrig);
    var info = ESTADOS[est] || ESTADOS['pendiente'];

    // Dimensiones independientes.
    var entregado = entregadoDe(id);
    var cobrado = cobradoDe(id);
    var pagoAdelantado = (est === 'pagado-pendiente'); // cobrado sin entregar
    var listo = (est === 'cobrado');                   // entregado + cobrado
    var esPendiente = (est === 'pendiente');
    var contactado = contactadoDe(id);
    var esServ = !!(META[id] && META[id].es_servicio); // recambio/limpieza/retiro
    var rr = requiereReagendar(id); // contactada pero vencida sin entregar
    var pr = pendienteReagendar(id);
    var ff = faltaActualizarFecha(id);

    var badge = card.querySelector('.badge');
    if (badge) {
      var blbl = (est === 'entregado' && esServ) ? 'Realizado' : info[0];
      badge.textContent = blbl; badge.style.color = info[1]; badge.style.background = info[2];
    }

    // Color de la card. Prioridad: listo(dorado) > pago adelantado(ámbar) > entregado(azul) > reagendado(rojo) > pendiente-reagendar(gris) > contactado(verde).
    card.classList.toggle('is-cobrado', listo);
    card.classList.toggle('is-pago-adelantado', pagoAdelantado);
    card.classList.toggle('is-entregado', entregado && !cobrado);
    card.classList.toggle('is-reagendado', esPendiente && reagendado);
    card.classList.toggle('is-pendiente-reagendar', rr);
    card.classList.toggle('is-contactado', esPendiente && !reagendado && contactado && !rr);

    // Botones de estado (entregado y cobrado independientes).
    card.querySelectorAll('.est-btn').forEach(function (b) {
      var e = b.getAttribute('data-estado');
      var activo = (e === 'entregado' && entregado) || (e === 'cobrado' && cobrado);
      b.classList.toggle('activo', activo);
      if (e === 'cobrado') { b.textContent = cobrado ? 'Cliente ya pagó' : 'Cobrado'; }
      else if (e === 'entregado') { b.textContent = esServ ? 'Realizado' : 'Entregado'; }
    });

    // Aviso "pagó adelantado, falta entregar".
    var pa = card.querySelector('.pago-adelantado-txt');
    if (pa) { pa.hidden = !pagoAdelantado; }

    // Pago adelantado en la card CERRADA: el chip del monto se reemplaza por "YA PAGÓ"
    // (si queda la cifra a la vista, el repartidor la cobra igual). En el detalle el
    // monto queda tachado —ahí sí sirve saber cuánto era— y el botón queda activo.
    var mchip = card.querySelector('.monto');
    var mpag = card.querySelector('.monto-pagado');
    // (19-nov) comisión distinta del 20%: su etiqueta al lado del monto
    var pctEl = card.querySelector('.com-pct-chip');
    var pctT = pctTxt(id);
    if (pctT && !pctEl && mchip && mchip.insertAdjacentHTML) { mchip.insertAdjacentHTML('afterend', chipPct(id)); }
    else if (pctEl && !pctT && pctEl.parentNode) { pctEl.parentNode.removeChild(pctEl); }
    if (mchip) { mchip.hidden = pagoAdelantado; }
    if (mpag) { mpag.hidden = !pagoAdelantado; }
    var cmonto = card.querySelector('.cobro-monto');
    if (cmonto) { cmonto.classList.toggle('pagado', pagoAdelantado); }
    var bpa = card.querySelector('.btn-pago-adelantado');
    if (bpa) {
      bpa.classList.toggle('activo', pagoAdelantado);
      bpa.textContent = pagoAdelantado
        ? '✅ Pagó por adelantado — no cobrar'
        : '💳 El cliente pagó por adelantado';
    }

    // Texto sutil que explica el color/estado de la card.
    var hint = card.querySelector('.estado-hint');
    if (hint) {
      var ht = '';
      if (est === 'entregado') { ht = esServ ? '🔵 Realizado · falta cobrar' : '🔵 Entregado · falta cobrar'; }
      else if (esPendiente && reagendado) { ht = '🔴 Reagendada · no se entregó a tiempo'; }
      else if (ff) { ht = '⚫ Falta actualizar la fecha'; }
      else if (pr) { ht = '⚫ Pendiente reagendar · no se entregó a tiempo'; }
      else if (esPendiente && contactado) { ht = '🟢 Cliente contactado · listo para entregar'; }
      else if (esPendiente) { ht = '⚪ Pendiente · aún sin contactar'; }
      hint.textContent = ht;
      hint.hidden = !ht;
    }

    // Reagendar: input + chip + fecha original; oculta la gestión en entregas FUTURAS (gate por fecha original).
    var input = card.querySelector('.fecha-input');
    if (input && fAct) { input.value = fAct; }
    // las tarjetas guardadas en Supabase (card_html) vienen del molde anterior: se completan aquí
    var ftxt = card.querySelector('.gt-fecha-txt');
    if (!ftxt && input) { ftxt = document.createElement('span'); ftxt.className = 'gt-fecha-txt'; ftxt.setAttribute('aria-hidden', 'true'); input.parentNode.insertBefore(ftxt, input); }
    if (ftxt) { ftxt.textContent = '📅 ' + fechaBoton(fAct || fOrig) + ' ▾'; }
    var bdel = card.querySelector('.btn-eliminar');
    if (bdel && bdel.textContent !== '✕ Sacar de la lista') { bdel.textContent = '✕ Sacar de la lista'; bdel.removeAttribute('title'); }
    var chip = card.querySelector('.reagendada-chip');
    if (chip) {
      if (reagendado) { chip.hidden = false; chip.textContent = '⚠ Reagendada para ' + fechaLarga(fAct); }
      else { chip.hidden = true; }
    }
    var fo = card.querySelector('.fecha-original-chip');
    if (fo) {
      if (reagendado) { fo.hidden = false; fo.textContent = 'Fecha original: ' + fechaLarga(fOrig); }
      else { fo.hidden = true; }
    }
    // Botones Entregado/Cobrado: ocultos solo si la fecha EFECTIVA aún es futura y
    // no hay actividad. Si se reagenda a una fecha que ya llegó, o si el cliente
    // pagó adelantado / ya se entregó, los botones aparecen.
    var esFutura = !!(fAct && fAct > todayISO());
    var estados = card.querySelector('.gt-estados');
    if (estados) { estados.hidden = esFutura && !entregado && !cobrado; }

    // Botón "Avisar al cliente": solo en pendientes NO reagendadas y con teléfono.
    var tel = (META[id] && META[id].tel) || '';
    var crow = card.querySelector('.contacto-row');
    var cbtn = card.querySelector('.btn-contacto');
    var mostrar = esPendiente && !reagendado && !!tel;
    if (crow) { crow.hidden = !mostrar; }
    if (cbtn) {
      cbtn.classList.remove('contactado', 'reagendar-prompt', 'falta-fecha');
      if (pr) {
        cbtn.innerHTML = WA_SVG + ' Pendiente reagendar, escribir al cliente'; cbtn.disabled = false;
      } else if (ff) {
        cbtn.textContent = '📅 Falta actualizar la fecha'; cbtn.disabled = true; cbtn.classList.add('falta-fecha');
      } else if (contactado) {
        cbtn.textContent = '✓ Cliente contactado'; cbtn.disabled = true; cbtn.classList.add('contactado');
      } else {
        cbtn.innerHTML = WA_SVG + ' Avisar al cliente que voy a entregar'; cbtn.disabled = false;
      }
    }
    // Accesos rápidos (Llamar / Llegar / WhatsApp): SIEMPRE visibles. En reagendar
    // se oculta el WhatsApp (el botón de arriba ya va a WhatsApp), quedan Llamar y Llegar.
    var accesos = card.querySelector('.contacto-accesos');
    if (accesos) { accesos.hidden = false; }
    // Oculta el WhatsApp de accesos solo cuando el botón de arriba ya va a WhatsApp
    // (avisar o pendiente-reagendar), para no duplicar. Quedan Llamar y Llegar.
    var awa = card.querySelector('.acc-wa');
    if (awa) { awa.hidden = pr || (mostrar && !contactado); }
    // Brillo en el reagendar mientras esté vencida sin reagendar.
    var gtf = card.querySelector('.gt-fecha');
    if (gtf) { gtf.classList.toggle('glow', rr); }

    // Card compacta cuando está entregada y falta cobrar (menos scroll).
    aplicarCobroCompacto(card, id, entregado, cobrado, esServ);
    /*@NUEVO:conf@*/
  }

  // ── Card COMPACTA "entregado · falta cobrar" ────────────────────────────────
  // Solo se reduce el CUERPO de la card: la franja de gestión de arriba (fecha +
  // Entregado/Cobrado) queda IDÉNTICA y con el mismo flujo. "Ver más" expande a la
  // card completa; el botón verde abre WhatsApp con el mensaje de cobro ya escrito
  // con el contexto del cliente (qué se entregó, cuándo, cuánto).
  var DIAS_JS = ['domingo', 'lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado'];
  var DIAS_JS_AB = ['dom', 'lun', 'mar', 'mié', 'jue', 'vie', 'sáb'];
  function dateDe(iso) {
    var p = String(iso || '').split('-');
    return p.length === 3 ? new Date(+p[0], +p[1] - 1, +p[2], 12) : null;
  }
  // (19-nov-2026) comisión distinta del 20% de siempre: una etiqueta morada que se ve en la tarjeta,
  // en la compacta de «falta cobrar», en la pestaña Comisión y al pagar (Alejandro: «que se vea
  // cuando vaya a pagar, ya que sale de lo común»)
  function pctTxt(id) {
    var m = META[id];
    if (m && m.nota_com) { return m.nota_com; }
    return (m && m.pct) ? ('comisión ' + String(m.pct).replace('.', ',') + '%') : '';
  }
  function chipPct(id) {
    var t = pctTxt(id), larga = !!(META[id] && META[id].nota_com);
    return t ? ' <span class="com-pct-chip' + (larga ? ' com-nota' : '') + '">🔖 ' + escapeHtml(t) + '</span>' : '';
  }
  // (5-oct) «con IVA» / «neto» junto al monto, como el chip de la tarjeta; '' si no se sabe
  function condCobro(m) {
    return m.con_iva === true ? 'con IVA' : (m.con_iva === false ? 'neto' : '');
  }
  function msgCobro(id) {
    var m = META[id] || {};
    var d = dateDe(fechaDe(id) || '');
    var cuando = d ? (DIAS_JS[d.getDay()] + ' ' + d.getDate() + ' de ' + MESESL[d.getMonth()]) : '';
    var que = (m.banos > 1) ? ('los ' + m.banos + ' baños químicos') : 'el baño químico';
    // el monto lleva IVA: lo dice la entrega (con_iva) o, en una de antes, monto > neto
    var conIva = m.con_iva === true || (m.con_iva == null && (m.monto || 0) > (m.neto || 0));
    // Saludo: a quien compra si viene aparte (R1); si no, si el nombre trae "(contacto: X)",
    // saluda a X; si no, al nombre sin paréntesis.
    var cli = String(m.cliente || '');
    var mc = /\(\s*contacto:?\s*([^)]+)\)/i.exec(cli);
    var nombre = (m.tel_cobro && m.nombre_cobro) ? String(m.nombre_cobro).trim()
      : (mc ? mc[1] : cli.replace(/\s*\([^)]*\)/g, '')).trim();
    return 'Hola ' + nombre + ', le saluda Destape Rápido 🙌. Le dejamos instalado ' + que +
      (cuando ? ' el ' + cuando : '') + '. Quedó pendiente el pago de ' + clp(m.monto || 0) +
      (conIva ? ' (IVA incluido)' : '') + '. ¿Me confirma si lo hace por transferencia o efectivo? ¡Gracias!';
  }
  // R1 (10-oct): el cobro va a QUIEN COMPRA (compra · pagos · emergencia) si viene aparte;
  // si no, al principal. Al de terreno (maestro, conserje) no se le habla de plata.
  function telCobro(id) {
    var m = META[id] || {};
    return m.tel_cobro || m.tel || '';
  }
  function aplicarCobroCompacto(card, id, entregado, cobrado, esServ) {
    var aplica = entregado && !cobrado && !esServ;
    card.classList.toggle('cobro-pendiente', aplica);
    // Chip "💰 Falta cobrar" centrado ARRIBA, montado sobre el borde de la card
    // (pedido de Alejandro): se ve el estado de un vistazo sin leer el cuerpo.
    var chipTop = card.querySelector('.cobro-chip-top');
    if (!aplica) {
      card.classList.remove('cobro-abierta');
      if (chipTop) { chipTop.remove(); }
      var viejo = card.querySelector('.cobro-mini');
      if (viejo) { viejo.remove(); }
      return;
    }
    if (!chipTop) {
      chipTop = document.createElement('span');
      chipTop.className = 'cobro-chip cobro-chip-top';
      chipTop.textContent = '💰 Falta cobrar';
      card.prepend(chipTop);
    }
    var mini = card.querySelector('.cobro-mini');
    if (!mini) {
      mini = document.createElement('div');
      mini.className = 'cobro-mini';
      var gt = card.querySelector('.gestion-top');
      if (gt) { gt.insertAdjacentElement('afterend', mini); } else { card.prepend(mini); }
    }
    var m = META[id] || {};
    var f = fechaDe(id) || card.getAttribute('data-fecha') || '';
    var d = dateDe(f), hoyD = dateDe(todayISO());
    var dias = (d && hoyD) ? Math.round((hoyD - d) / 86400000) : null;
    var hace = dias == null ? '' : (dias <= 0 ? 'hoy' : (dias === 1 ? 'hace 1 día' : 'hace ' + dias + ' días'));
    var cuando = d ? (DIAS_JS_AB[d.getDay()] + ' ' + d.getDate() + ' ' + MESES[d.getMonth()]) : f;
    var tel = telCobro(id);
    var wa = tel ? ('whatsapp://send?phone=' + tel + '&text=' + encodeURIComponent(msgCobro(id))) : '';
    var abierta = card.classList.contains('cobro-abierta');
    // La comuna ayuda al repartidor a UBICAR la entrega de un vistazo (geo en vivo).
    var comuna = (GEO[id] || {}).comuna || '';
    if (comuna === 'Sin comuna') { comuna = ''; }
    mini.innerHTML =
      '<div class="cobro-mini-row">' +
        '<div class="cobro-mini-info">' +
          '<b>' + escapeHtml(m.cliente || '—') + '</b> · <b class="cobro-monto">' + clp(m.monto || 0) + '</b>' +
            (condCobro(m) ? ' <span class="cobro-cond">' + condCobro(m) + '</span>' : '') + chipPct(id) +
          '<div class="cobro-sub">' + (comuna ? '📍 <b>' + escapeHtml(comuna) + '</b> · ' : '') +
            'Entregado el ' + escapeHtml(cuando) + (hace ? ' · ' + hace : '') + '</div>' +
        '</div>' +
        '<div class="cobro-mini-btns">' +
          (wa ? '<a class="btn-cobrar" href="' + wa + '">' + WA_SVG + 'Cobrar</a>' : '') +
          '<button type="button" class="btn-cobro-mas">' + (abierta ? 'Ver menos ▴' : 'Ver más ▾') + '</button>' +
        '</div>' +
      '</div>';
  }
  // El mini se re-renderiza en cada pintado: el botón "Ver más" va por delegación
  // (un solo listener global) para no perder el click al refrescar el innerHTML.
  document.addEventListener('click', function (ev) {
    var b = ev.target && ev.target.closest ? ev.target.closest('.btn-cobro-mas') : null;
    if (!b) { return; }
    var cw = b.closest('.card-wrap');
    if (!cw) { return; }
    var abre = !cw.classList.contains('cobro-abierta');
    cw.classList.toggle('cobro-abierta', abre);
    b.textContent = abre ? 'Ver menos ▴' : 'Ver más ▾';
  });

  function pintarTodo() { document.querySelectorAll('.card-wrap[data-id]').forEach(pintarCard); }

  // FLIP: ejecuta fn (que reordena las cards) y anima suavemente el reposicionamiento.
  function flipReubicar(fn) {
    var cards = Array.prototype.slice.call(document.querySelectorAll('.card-wrap[data-id]'))
      .filter(function (c) { return c.offsetParent !== null; });
    var firsts = cards.map(function (c) { return c.getBoundingClientRect().top; });
    fn();
    // (15-nov) primero TODAS las lecturas y después las escrituras: leer la posición de una tarjeta
    // justo después de mover otra obliga al navegador a recalcular la página una vez por tarjeta
    var lasts = cards.map(function (c) { return c.offsetParent === null ? null : c.getBoundingClientRect().top; });
    var movidas = [];
    cards.forEach(function (c, i) {
      if (lasts[i] == null) return;
      var delta = firsts[i] - lasts[i];
      if (Math.abs(delta) > 1) { c.style.transition = 'none'; c.style.transform = 'translateY(' + delta + 'px)'; movidas.push(c); }
    });
    if (!movidas.length) return;
    requestAnimationFrame(function () {
      movidas.forEach(function (c) { c.style.transition = 'transform .4s ease'; c.style.transform = ''; });
      setTimeout(function () { movidas.forEach(function (c) { c.style.transition = ''; c.style.transform = ''; }); }, 460);
    });
  }

  // ---- Reagendar: mueve la card a la sección del día que ahora le toca ----
  function encabezadoFecha(iso) {
    var p = (iso || '').split('-');
    if (p.length !== 3) return iso || 'Sin fecha';
    var d = new Date(parseInt(p[0], 10), parseInt(p[1], 10) - 1, parseInt(p[2], 10));
    if (isNaN(d.getTime())) return iso;
    var wd = (d.getDay() + 6) % 7; // lunes = 0
    var s = DIAS[wd] + ' ' + parseInt(p[2], 10) + ' de ' + (MESESL[parseInt(p[1], 10) - 1] || '');
    return s.charAt(0).toUpperCase() + s.slice(1);
  }
  // (15-nov) los días que el repartidor colapsó: si su sección se rehace (las completadas salen de la
  // página al volver y entran de nuevo), vuelve colapsada como estaba
  var COLAPSADAS = {};
  function getOrCreateSection(cont, fecha) {
    var sec = cont.querySelector('section[data-fecha="' + String(fecha).replace(/"/g, '\\"') + '"]');
    if (sec) return sec;
    sec = document.createElement('section');
    sec.setAttribute('data-fecha', fecha);
    if (COLAPSADAS[fecha]) { sec.classList.add('colapsada-dia'); }
    var h = document.createElement('h2');
    h.className = 'fecha-titulo';
    h.innerHTML = escapeHtml(encabezadoFecha(fecha)) + PROG + '<span class="sec-chevron">▾</span>';
    sec.appendChild(h);
    cont.appendChild(sec);
    return sec;
  }
  function reubicarCards() {
    var cont = document.querySelector('.vista[data-vista="entregas"]');
    if (!cont) return;
    document.querySelectorAll('.card-wrap[data-id]').forEach(function (cw) {
      var id = cw.getAttribute('data-id');
      var eff = fechaDe(id) || cw.getAttribute('data-fecha') || '';
      var cur = cw.closest('section[data-fecha]');
      if (cur && cur.getAttribute('data-fecha') === eff) return;
      getOrCreateSection(cont, eff).appendChild(cw);
    });
    // Orden general. UNA sección por día (getOrCreateSection reutiliza la sección de
    // esa fecha, así que cada data-fecha aparece una sola vez, con sus cards juntas).
    // Días en orden CRONOLÓGICO (atrasado → hoy → futuro): es el orden en que el
    // repartidor trabaja. EXCEPCIÓN: en "Ver completadas" es un historial, no una
    // ruta — ahí manda lo más RECIENTE arriba, para no scrollear meses hasta lo de hoy.
    // Dentro de cada día, lo más recién informado primero (data-informado DESC, si
    // viene de Supabase): lo nuevo se ve altiro.
    var usaInformado = !!cont.querySelector('.card-wrap[data-informado]');
    var secs = Array.prototype.slice.call(cont.querySelectorAll('section[data-fecha]'));
    var dir = modoCompletadas ? -1 : 1;
    secs.sort(function (a, b) { return dir * a.getAttribute('data-fecha').localeCompare(b.getAttribute('data-fecha')); });
    var vivas = [];
    secs.forEach(function (s) {
      var cards = Array.prototype.slice.call(s.querySelectorAll('.card-wrap[data-id]'));
      var n = cards.length;
      if (!n) { s.remove(); return; }
      var c = s.querySelector('.conteo'); if (c) { c.textContent = n; }
      var h2 = s.querySelector('h2');
      if (h2) {
        // Dentro del día, las cards por informado DESC (la más reciente informada arriba).
        var orden = !usaInformado ? cards : cards.slice().sort(function (a, b) {
          var ia = a.getAttribute('data-informado') || '', ib = b.getAttribute('data-informado') || '';
          return ia < ib ? 1 : (ia > ib ? -1 : 0);
        });
        // Las reagendadas (urgentes) van primero dentro del día.
        var reag = orden.filter(function (cw) { return cw.classList.contains('is-reagendado'); });
        if (reag.length) { orden = reag.concat(orden.filter(function (cw) { return !cw.classList.contains('is-reagendado'); })); }
        ponerEnOrden(s, cards, orden);
      }
      vivas.push(s);
    });
    // las secciones van después de lo fijo de arriba (reparto de hoy y el botón de completadas)
    ponerEnOrden(cont, Array.prototype.filter.call(cont.children, function (x) { return x.matches && x.matches('section[data-fecha]'); }), vivas);
    // Las secciones agregadas (limpiezas / retiros) siempre al final.
    cont.querySelectorAll('section.agregado').forEach(function (s) { cont.appendChild(s); });
    // (19-nov) y los clientes perdidos, al pie de todo (solo se mueve si algo quedó debajo)
    var pie = document.getElementById('perdidos-pie');
    if (pie && pie.parentNode === cont && cont.lastElementChild !== pie) { cont.appendChild(pie); }
  }
  /* (15-nov) mover un nodo, aunque quede en el mismo lugar, obliga al navegador a rehacer la página
     (y le quita el foco al que se está tocando): solo se mueve si el orden de verdad cambió. Mismo
     resultado que antes, que los volvía a poner todos en cada toque. */
  function ponerEnOrden(padre, actuales, orden) {
    var igual = actuales.length === orden.length;
    for (var i = 0; igual && i < orden.length; i++) { if (actuales[i] !== orden[i]) { igual = false; } }
    if (!igual) { orden.forEach(function (x) { padre.appendChild(x); }); }
  }

  // Barra de progreso por día: avanza según los baños ya entregados/cobrados.
  function actualizarProgreso() {
    /* (15-nov) los baños del día se cuentan desde los DATOS (META), no desde las tarjetas de la
       página: las completadas ya no están todas puestas, y la barra tiene que seguir diciendo
       «2/3» aunque la cobrada no esté a la vista. Mismo día que usa reubicarCards (el efectivo). */
    var porDia = {};
    Object.keys(META).forEach(function (id) {
      var m = META[id];
      if (!m || m.tipo !== 'bano') return; // limpiezas/retiros no cuentan baños
      if (eliminadoDe(id)) return; // eliminada no cuenta en el progreso
      var f = fechaDe(id) || '';
      var d = porDia[f] || (porDia[f] = { total: 0, done: 0 });
      var b = m.banos || 1;
      d.total += b;
      var e = estadoDe(id);
      if (e === 'entregado' || e === 'cobrado') { d.done += b; }
    });
    document.querySelectorAll('.vista[data-vista="entregas"] section[data-fecha]').forEach(function (sec) {
      var d = porDia[sec.getAttribute('data-fecha') || ''] || { total: 0, done: 0 };
      var total = d.total, done = d.done;
      var pct = total ? Math.round(done / total * 100) : 0;
      var fill = sec.querySelector('.prog-fill'); if (fill) { fill.style.width = pct + '%'; }
      var num = sec.querySelector('.prog-num'); if (num) { num.textContent = done + '/' + total; }
    });
    renderRecomendacion(); // el plan de hoy se recalcula con cada cambio de estado
    // (30-nov-2026) el botón del mapa de mañana, y el mapa mismo si está abierto
    try { ponerBotonesMapa(); if (MD.abierto) { mdArmar(); } } catch (e) { console.warn('Mapa del día:', e); }
  }

  // ── Recomendación de reparto de HOY ──────────────────────────────────────
  // Arma la ruta del día, conecta las paradas cercanas (≤ JUNTOS_KM) como "cárgalos
  // juntos" y estima km/min "~" entre paradas. Todo con datos horneados (GEO) +
  // estado vivo (Supabase). Se recalcula al marcar entregas (via actualizarProgreso).
  var JUNTOS_KM = 12;     // umbral "van juntos" en km de MANEJO (ajustable: tu rango 10-15)
  var ROAD_FACTOR = 1.4;  // línea recta -> manejo aprox (las calles no van derechas)
  function haversineKm(a, b) {
    if (!a || !b || a.lat == null || b.lat == null) return null;
    var R = 6371, rad = Math.PI / 180;
    var dLat = (b.lat - a.lat) * rad, dLng = (b.lng - a.lng) * rad;
    var la1 = a.lat * rad, la2 = b.lat * rad;
    var h = Math.sin(dLat / 2) * Math.sin(dLat / 2) +
            Math.cos(la1) * Math.cos(la2) * Math.sin(dLng / 2) * Math.sin(dLng / 2);
    return 2 * R * Math.asin(Math.min(1, Math.sqrt(h)));
  }
  function roadKm(a, b) { var k = haversineKm(a, b); return k == null ? null : k * ROAD_FACTOR; }
  function kmMin(km) { return km == null ? null : Math.max(5, Math.round(km * 2.2 / 5) * 5); } // ~urbano
  function haversineMin(a, b) { return kmMin(roadKm(a, b)); }
  function recorta(s, n) { s = String(s || ''); return s.length > (n || 24) ? s.slice(0, (n || 24) - 1) + '…' : s; }

  // URL de Google Maps con la ruta completa. SIN origen fijo: Maps arranca desde la
  // ubicación actual del repartidor (su celular). Usa la DIRECCIÓN REAL de cada pedido
  // (mapsq), no el centro de la comuna, para que navegue al cliente.
  function buildMapsUrl(orderedStops) {
    var qs = [];
    orderedStops.forEach(function (c) {
      (c.mapsqsPend || []).forEach(function (q) { if (q) { qs.push(q); } });
    });
    if (!qs.length) return '';
    var url = 'https://www.google.com/maps/dir/?api=1&travelmode=driving' +
              '&destination=' + encodeURIComponent(qs[qs.length - 1]);
    var mids = qs.slice(0, -1);
    if (mids.length) { url += '&waypoints=' + mids.map(encodeURIComponent).join('%7C'); }
    return url;
  }

  function renderRecomendacion() {
    var box = document.getElementById('recomendacion-hoy');
    if (!box) return;
    var hoy = todayISO();

    // TODAS las entregas de hoy (fecha efectiva), baños, no eliminadas, entregadas o no.
    // Guardamos entregadas Y pendientes juntas: el ORDEN del día se calcula una sola
    // vez sobre todas, así no se reordena cuando el repartidor va marcando en ruta.
    var comunas = {}; // comuna -> {geo, banos, banosDone, clientes[], mapsqsPend[], done}
    var banosTot = 0, banosDone = 0;
    // (1-dic-2026, Alejandro) la plata del día: lo entregado ya suma, lo que falta entregar es el resto
    var plataTot = 0, plataLista = 0;
    Object.keys(META).forEach(function (id) {
      var m = META[id];
      if (!m || m.tipo !== 'bano') return;
      if (eliminadoDe(id)) return;
      if (fechaDe(id) !== hoy) return;
      var g = GEO[id] || { comuna: 'Sin comuna', zona: 'otra', lat: null, lng: null, cliente: '', mapsq: '' };
      var b = m.banos || 1;
      // (4-dic-2026) sin comuna, cada entrega va sola y se titula con su dirección: antes salía «Sin comuna» y dos
      // direcciones sin comuna quedaban juntas como si fueran una sola parada
      var sinC = g.comuna === 'Sin comuna', dirC = String(g.mapsq || '');
      var clave = sinC ? 'Sin comuna|' + id : g.comuna;
      var c = comunas[clave] || (comunas[clave] = { geo: g, banos: 0, banosDone: 0, clientes: [], mapsqsPend: [],
        titulo: sinC ? ((dirC && !/^-?\d{1,2}\.\d+,\s*-?\d{1,3}\.\d+$/.test(dirC))
          ? recorta(dirC.charAt(0).toUpperCase() + dirC.slice(1), 40) : 'Sin comuna') : g.comuna });
      c.banos += b; banosTot += b;
      plataTot += m.monto || 0;
      if (g.cliente) { c.clientes.push(g.cliente); }
      if (entregadoDe(id)) { c.banosDone += b; banosDone += b; plataLista += m.monto || 0; }
      else if (g.mapsq) { c.mapsqsPend.push(g.mapsq); }
    });

    var stops = Object.keys(comunas).map(function (k) { return comunas[k]; });
    if (stops.length === 0) { box.hidden = true; box.innerHTML = ''; return; }
    box.hidden = false;
    stops.forEach(function (c) { c.done = c.banos > 0 && c.banosDone >= c.banos; });

    // Orden FIJO del día: por cercanía (norte→sur, sin base fija), sobre TODAS las
    // paradas (entregadas incluidas). Como el conjunto del día no cambia al entregar,
    // el orden se mantiene estable y el repartidor sigue su ruta sin saltos.
    stops = ordenarPorCercania(stops);
    // Paradas que faltan, en el MISMO orden: para los minutos restantes y la ruta a Maps.
    var pendientes = stops.filter(function (c) { return !c.done; });
    var banosPend = banosTot - banosDone;

    // Grupos "cárgalos juntos" sobre el orden fijo (mientras el salto sea ≤ JUNTOS_KM).
    var grupos = [];
    stops.forEach(function (c, i) {
      var km = i > 0 ? roadKm(stops[i - 1].geo, c.geo) : null;
      if (i === 0 || km == null || km > JUNTOS_KM) {
        grupos.push({ paradas: [{ stop: c, km: null }], saltoKm: km });
      } else {
        grupos[grupos.length - 1].paradas.push({ stop: c, km: km });
      }
    });
    // Link de Maps para UNA parada: validar/navegar esa dirección desde donde estés.
    function pinUrl(c) {
      var q = (c.mapsqsPend && c.mapsqsPend[0]) || '';
      return q ? 'https://www.google.com/maps/dir/?api=1&travelmode=driving&destination=' + encodeURIComponent(q) : '';
    }

    // (30-nov-2026, más simple a pedido de Alejandro) Cada parada es UNA fila de la ruta: su número en el orden del
    // día, la comuna, quién y cuántos baños. Toda la fila lleva a Maps (antes era un 📍 suelto que se iba de línea).
    // Sin los dibujos de zona (🧭 parecía un botón) ni una caja gris por parada.
    var num = 0;
    function fila(c, km) {
      num += 1;
      var quien = '';
      if (c.clientes && c.clientes.length === 1 && c.clientes[0]) { quien = recorta(c.clientes[0], 28); }
      else if (c.clientes && c.clientes.length > 1) { quien = c.clientes.length + ' clientes'; }
      if (km != null) { quien += (quien ? ' · ' : '') + 'a ' + Math.round(km) + ' km de la anterior'; }
      var cuerpo = '<span class="reco-num" aria-hidden="true">' + (c.done ? '✓' : num) + '</span>' +
        '<span class="reco-txt"><b>' + escapeHtml(c.titulo) + '</b>' + (quien ? '<span class="reco-cli">' + escapeHtml(quien) + '</span>' : '') + '</span>' +
        '<span class="reco-n">' + c.banos + (c.banos === 1 ? ' baño' : ' baños') + '</span>';
      // varios clientes en la misma comuna: la ruta con todas sus direcciones, no solo la primera
      var url = c.done ? '' : ((c.mapsqsPend || []).length > 1 ? buildMapsUrl([c]) : pinUrl(c));
      var etq = 'Cómo llegar a ' + c.titulo + (quien ? ', ' + quien : '') + ', ' + c.banos + (c.banos === 1 ? ' baño' : ' baños');
      return url
        ? '<a class="reco-stop" href="' + url + '" target="_blank" rel="noopener" aria-label="' + escapeHtml(etq) + '">' + cuerpo + '</a>'
        : '<div class="reco-stop' + (c.done ? ' hecho' : '') + '">' + cuerpo + '</div>';
    }

    // (30-nov-2026, Alejandro: «me gustaba más cuando salía tachada la entrega») lo entregado queda tachado en su lugar,
    // también cuando ya está todo: la lista se ve entera, tachada, con «¡Todo lo de hoy entregado!» abajo
    var bn = function (n) { return n + (n === 1 ? ' baño' : ' baños'); };
    var html = '<div class="reco-head"><b>Reparto de hoy</b><span class="reco-sub">' + (banosPend > 0 ? 'Faltan ' + banosPend + ' de ' + bn(banosTot)
      : '✅ ' + bn(banosTot) + (banosTot === 1 ? ' entregado' : ' entregados')) + '</span></div>';
    if (plataTot > 0) {
      var pct = Math.round(100 * plataLista / plataTot);
      html += '<div class="reco-plata" role="img" aria-label="' + clp(plataLista) + ' entregado de ' + clp(plataTot) + ' del día">' +
        '<div class="reco-barra"><i style="width:' + pct + '%"></i></div><div class="reco-plata-t">' +
        '<span class="ok">' + clp(plataLista) + ' entregado</span>' +
        (plataTot > plataLista ? '<span>' + clp(plataTot - plataLista) + ' por entregar</span>' : '') + '</div></div>';
    }
    html += '<div class="reco-lista">';
    grupos.forEach(function (g) {
      // "Cárgalos juntos" solo si en el grupo queda MÁS DE UNA pendiente (ya entregadas no).
      var pendEnGrupo = g.paradas.filter(function (x) { return !x.stop.done; });
      var juntos = pendEnGrupo.length > 1;
      var banosG = pendEnGrupo.reduce(function (s, x) { return s + (x.stop.banos - x.stop.banosDone); }, 0);
      var filas = g.paradas.map(function (x, i) { return fila(x.stop, i > 0 ? x.km : null); }).join('');
      if (!juntos) { html += filas; return; }
      // Botón de Maps del GRUPO: solo las cercanas, para ver la distancia/ruta entre ellas.
      var grupoMaps = buildMapsUrl(pendEnGrupo.map(function (x) { return x.stop; }));
      html += '<div class="reco-grupo juntos"><div class="reco-junta">🚚 Carga estos ' + banosG + ' juntos, quedan cerca</div>' + filas +
        (grupoMaps ? '<a class="reco-maps-grupo" href="' + grupoMaps + '" target="_blank" rel="noopener">Ver la ruta de estos en Maps</a>' : '') + '</div>';
    });
    html += '</div>';
    var mapsUrl = banosPend > 0 ? buildMapsUrl(pendientes) : ''; // la ruta a Maps es solo lo que FALTA
    if (banosPend <= 0) { html += '<div class="reco-listo">🎉 ¡Todo lo de hoy entregado!</div>'; }
    // (1-dic-2026, Alejandro) dos botones: la ruta en Google Maps y el mapa del día de la página (lo entregado en verde)
    html += '<div class="reco-botones">' +
      (mapsUrl ? '<a class="reco-maps" href="' + mapsUrl + '" target="_blank" rel="noopener">🧭 Ruta en Maps</a>' : '') +
      '<button type="button" class="reco-maps sec" data-md-dia="' + hoy + '">🗺️ Ver en el mapa</button></div>';
    box.innerHTML = html;
  }

  // Ordena las paradas por vecino más cercano. SIN base fija (Maipú no tiene que ver
  // con el repartidor): parte de la más al norte y encadena por cercanía. Da un orden
  // estable y geográfico; en Maps la ruta arranca igual desde donde esté el repartidor.
  function ordenarPorCercania(lista) {
    var arr = lista.slice();
    if (arr.length <= 1) return arr;
    arr.sort(function (a, b) { return (b.geo.lat || -99) - (a.geo.lat || -99); }); // norte primero
    var orden = [arr.shift()], guard = 0;
    while (arr.length && guard++ < 100) {
      var last = orden[orden.length - 1], best = 0, bd = Infinity;
      for (var i = 0; i < arr.length; i++) {
        var d = haversineKm(last.geo, arr[i].geo);
        if (d != null && d < bd) { bd = d; best = i; }
      }
      orden.push(arr.splice(best, 1)[0]);
    }
    return orden;
  }

  // Fija la altura real del header para el 'top' de los encabezados sticky.
  // (15-nov) con ResizeObserver: se actualiza sola cuando el header cambia de alto, en vez de
  // medirlo (y obligar al navegador a rehacer la página) en cada toque.
  var hdrObs = null;
  function setHeaderH() {
    var h = document.querySelector('header');
    if (!h) { return; }
    if (hdrObs) { return; }
    if (typeof ResizeObserver === 'function') {
      hdrObs = new ResizeObserver(function () { document.documentElement.style.setProperty('--header-h', h.offsetHeight + 'px'); });
      hdrObs.observe(h);
      return;
    }
    document.documentElement.style.setProperty('--header-h', h.offsetHeight + 'px');
  }

  // ---- Completadas (estado 'cobrado'). En modo normal se ocultan; en "Ver
  //      completadas" se muestran SOLO ellas y se oculta todo lo demás. ----
  function aplicarAnteriores() {
    var nCompDom = 0;
    document.querySelectorAll('.card-wrap[data-id]').forEach(function (cw) {
      if (cw.classList.contains('celebrando') || cw.classList.contains('saliendo')) { return; } // animándose
      var id = cw.getAttribute('data-id');
      var elim = eliminadoDe(id);
      cw.classList.toggle('oculto-eliminado', elim);
      if (elim) { cw.classList.remove('oculto-anterior'); return; } // eliminada: fuera de la vista y de los conteos
      var completada = estadoDe(id) === 'cobrado';
      if (completada) { nCompDom++; }
      // (11-dic) con el buscador activo manda la búsqueda: las que calzan, pendientes y completadas
      var ocultar = busqActiva() ? !calzaBusqueda(id) : (modoCompletadas ? !completada : completada);
      cw.classList.toggle('oculto-anterior', ocultar);
    });
    // (15-nov) las completadas se cuentan desde los datos: sus tarjetas se traen recién al tocar el botón.
    // Sin datos cargados (respaldo de prueba) se cuentan las tarjetas, como antes.
    var nComp = ROWS.length ? contarCompletadas() : nCompDom;
    document.querySelectorAll('.vista[data-vista="entregas"] section[data-fecha]').forEach(function (sec) {
      var vis = sec.querySelectorAll('.card-wrap:not(.oculto-anterior):not(.oculto-eliminado)').length;
      sec.style.display = vis ? '' : 'none';
    });
    // En "Ver completadas" se ocultan también limpiezas/retiros (solo completadas). Buscando, igual.
    document.querySelectorAll('.vista[data-vista="entregas"] section.agregado').forEach(function (sec) {
      sec.style.display = (modoCompletadas || busqActiva()) ? 'none' : '';
    });
    pintarResultadoBusqueda();
    var btn = document.getElementById('toggle-anteriores');
    if (!btn) return;
    if (!nComp) { btn.hidden = true; btn.classList.remove('modo-activo'); modoCompletadas = false; return; }
    btn.hidden = false;
    btn.classList.toggle('modo-activo', modoCompletadas);
    document.body.classList.toggle('modo-completadas', modoCompletadas);
    btn.textContent = modoCompletadas ? '← Volver a ver clientes pendientes por entregar' : ('✓ Ver completadas (' + nComp + ')');
    var tit = document.getElementById('modo-titulo');
    if (tit) { tit.hidden = !modoCompletadas; tit.textContent = '👀 Estás viendo los clientes entregados y cobrados'; }
  }

  // ---- (11-dic-2026) BUSCADOR. Pedido del dueño: «con nombre, por comuna, por número de teléfono...
  //      rut de la empresa... o por calle». Busca en los DATOS de cada entrega (no en el texto de la
  //      tarjeta), sin tildes ni mayúsculas. Teléfonos y RUT se comparan por sus dígitos: da lo mismo
  //      si se escribe +56 9..., 9 1234 5678 o con puntos y guion. Varias palabras: tienen que estar todas.
  //      Con algo escrito se ven las que calzan, pendientes y completadas. Al borrar, todo vuelve a como estaba.
  // texto comparable: minúsculas, sin tildes (la ñ queda n) y sin signos
  function buscaNorm(s) {
    return String(s == null ? '' : s).toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '')
      .replace(/['’´`]/g, '').replace(/[^a-z0-9]+/g, ' ').trim();
  }
  // teléfono: solo dígitos y, si es un celular de 9 dígitos, con el 56 delante (como lo guarda el bot)
  function buscaTel(t) {
    var d = String(t == null ? '' : t).replace(/\D/g, '');
    return (d.length === 9 && d.charAt(0) === '9') ? '56' + d : d;
  }
  // RUT: solo dígitos y la k (sin puntos ni guion)
  function buscaRut(r) { return String(r == null ? '' : r).toLowerCase().replace(/[^0-9k]/g, ''); }
  // lo que se puede buscar de UNA entrega: t = texto (nombres, empresa, direcciones, comuna),
  // c = el mismo texto sin espacios, n = teléfonos y RUT entre barras (para no calzar a caballo de dos)
  function buscaIndice(d, comunaGeo) {
    d = d || {};
    var f = (d.factura && typeof d.factura === 'object') ? d.factura : {};
    var com = (comunaGeo && comunaGeo !== 'Sin comuna') ? comunaGeo : '';
    var t = buscaNorm([d.cliente, d.contacto_respaldo, f.razon_social, d.direccion, f.direccion, d.comuna, com]
      .filter(function (x) { return x != null && x !== '' && typeof x !== 'object'; }).join(' '))
      .replace(/\bregion metropolitana( de santiago)?\b/g, ' ').replace(/ +/g, ' ').trim();
    var tels = [];
    var sumar = function (x, min) {
      if (x == null || x === '' || typeof x === 'object') { return; }
      String(x).split(/[\/,;|]|\s+(?:y|o)\s+/i).forEach(function (p) {
        var n = buscaTel(p);
        if (n.length >= min) { tels.push(n); }
      });
    };
    sumar(d.telefono, 4); sumar(d.telefono_respaldo, 4); sumar(d.contacto_respaldo, 8);
    return { t: t, c: t.replace(/ /g, ''), n: '|' + tels.join('|') + '|' + buscaRut(f.rut) + '|' };
  }
  // lo escrito, en piezas: un número (teléfono o RUT, 4 dígitos o más) o una palabra
  var BUSCA_NUM = /^[+\d.\-()]+[kK]?$/;
  function buscaTokens(q) {
    q = String(q == null ? '' : q).trim();
    if (!q) { return []; }
    var dig = q.replace(/\D/g, '');
    // todo es número (con espacios, puntos o guiones): un solo teléfono o RUT
    if (/^[+\d\s.\-()]+[kK]?$/.test(q) && dig.length >= 4) { return [{ n: buscaRut(q), d: dig }]; }
    var out = [], buf = [];
    var pieza = function (p) {
      var dp = p.replace(/\D/g, '');
      if (BUSCA_NUM.test(p) && dp.length >= 4) { out.push({ n: buscaRut(p), d: dp }); return; }
      var t = buscaNorm(p);
      if (t) { out.push({ t: t }); }
    };
    // números seguidos que juntos parecen un teléfono o un RUT («juan 9 1234 5678») van juntos
    var vaciar = function () {
      if (!buf.length) { return; }
      var junto = buf.join(''), dj = junto.replace(/\D/g, '');
      if (buf.length > 1 && dj.length >= 8) { out.push({ n: buscaRut(junto), d: dj }); }
      else { buf.forEach(pieza); }
      buf = [];
    };
    q.split(/\s+/).forEach(function (p) {
      if (BUSCA_NUM.test(p) && /\d/.test(p)) { buf.push(p); return; }
      vaciar(); pieza(p);
    });
    vaciar();
    return out;
  }
  // ¿la entrega calza con TODAS las piezas?
  function buscaCalza(idx, toks) {
    if (!idx || !toks || !toks.length) { return false; }
    return toks.every(function (k) {
      if (k.d) {
        if (idx.n.indexOf(k.n) >= 0 || idx.n.indexOf(k.d) >= 0) { return true; }
        if (k.d.length >= 11 && k.d.indexOf('56') === 0 && idx.n.indexOf(k.d.slice(2)) >= 0) { return true; }
        return idx.t.indexOf(k.d) >= 0; // número de calle o de depto
      }
      return idx.t.indexOf(k.t) >= 0 || (k.t.length >= 4 && idx.c.indexOf(k.t.replace(/ /g, '')) >= 0);
    });
  }
  var BUSCA = { q: '', tok: [], gen: 0, cargando: false, idx: {}, timer: 0, enCamino: {} };
  var AVISO_BUSCA = '⚠ Sin conexión, faltan algunos resultados. Reintenta.';
  function quitarAvisoBusqueda() {
    var p = document.getElementById('estado-online');
    if (p && p.textContent === AVISO_BUSCA) { p.hidden = true; p.textContent = ''; }
  }
  function busqActiva() { return BUSCA.tok.length > 0; }
  // índice de una entrega, guardado mientras la fila no cambie
  function buscaIdx(id, cw) {
    var f = FILA[id];
    if (!f) {
      // respaldo sin datos (prueba local): se busca en lo que muestra la tarjeta
      var el = cw || EN_DOM[id];
      return el ? buscaIndice({ cliente: el.textContent || '' }, '') : null;
    }
    var com = (GEO[id] || {}).comuna || '';
    var llave = (f.updated_at || '') + '|' + com;
    var c = BUSCA.idx[id];
    if (c && c.u === llave) { return c.v; }
    var v = buscaIndice(f.data || {}, com);
    BUSCA.idx[id] = { u: llave, v: v };
    return v;
  }
  function calzaBusqueda(id, cw) { return buscaCalza(buscaIdx(id, cw), BUSCA.tok); }
  // «N resultados» o «No encontramos a nadie con eso» debajo del buscador
  function pintarResultadoBusqueda() {
    var p = document.getElementById('busca-res');
    if (!p) { return; }
    if (!busqActiva()) { p.hidden = true; p.textContent = ''; p.classList.remove('nada'); return; }
    var n = document.querySelectorAll('.vista[data-vista="entregas"] .card-wrap[data-id]:not(.oculto-anterior):not(.oculto-eliminado)').length;
    var txt;
    if (BUSCA.cargando) { txt = n ? (n + (n === 1 ? ' resultado' : ' resultados') + '. Buscando más…') : 'Buscando…'; }
    else if (n) { txt = n + (n === 1 ? ' resultado' : ' resultados'); }
    else { txt = 'No encontramos a nadie con eso'; }
    p.textContent = txt;
    p.classList.toggle('nada', !n && !BUSCA.cargando);
    p.hidden = false;
  }
  function aplicarBusqueda() {
    clearTimeout(BUSCA.timer);
    var inp = document.getElementById('busca-input');
    var q = inp ? String(inp.value || '') : '';
    var antes = busqActiva();
    BUSCA.q = q.trim();
    BUSCA.tok = buscaTokens(BUSCA.q);
    var gen = ++BUSCA.gen;
    BUSCA.cargando = false;
    var activa = busqActiva();
    document.body.classList.toggle('buscando', activa);
    var x = document.getElementById('busca-borrar');
    if (x) { x.hidden = !q.length; }
    if (!activa) {
      quitarAvisoBusqueda();
      // vuelta a la lista de antes: en la lista normal salen las completadas que trajo la búsqueda
      if (antes && !modoCompletadas) { sacarCompletadas(); }
      aplicarAnteriores(); aplicarTareas();
      if (antes) { reubicarCards(); }
      return;
    }
    // las que calzan y no están en la página (completadas que aún no se traen): se piden
    // a la red solo con 3 letras o más (o un número), y sin repetir las que ya van en camino
    var letras = BUSCA.tok.reduce(function (a, k) { return a + (k.d ? 99 : k.t.replace(/ /g, '').length); }, 0);
    var faltan = (ROWS.length && letras >= 3) ? idsDe(function (id) { return !eliminadoDe(id) && !EN_DOM[id] && !BUSCA.enCamino[id] && calzaBusqueda(id); }) : [];
    aplicarAnteriores(); aplicarTareas();
    if (!faltan.length) { return; }
    faltan.forEach(function (id) { BUSCA.enCamino[id] = 1; });
    BUSCA.cargando = true;
    pintarResultadoBusqueda();
    pedirTarjetas(faltan, 15000).catch(function () { return false; }).then(function (ok) {
      faltan.forEach(function (id) { delete BUSCA.enCamino[id]; });
      if (gen !== BUSCA.gen) { return; } // ya se escribió otra cosa
      BUSCA.cargando = false;
      try { ponerCompletadas(faltan); } catch (e) { console.warn('Búsqueda: tarjetas con error:', e); }
      aplicarAnteriores();
      if (!ok && faltan.some(function (id) { return !EN_DOM[id]; })) {
        var p = document.getElementById('estado-online');
        if (p) { p.hidden = false; p.textContent = AVISO_BUSCA; }
      } else { quitarAvisoBusqueda(); }
    });
  }

  // Animación al completar (entregado + cobrado): card dorada con mensaje de éxito,
  // luego se desvanece y colapsa suavemente (las de abajo suben sin brusquedad).
  function celebrar(card, mensaje, onFin) {
    card.classList.add('celebrando');
    var ov = document.createElement('div');
    ov.className = 'celebra-overlay';
    ov.textContent = mensaje;
    card.appendChild(ov);
    setTimeout(function () {
      if (busqActiva()) {
        if (ov.parentNode) { ov.parentNode.removeChild(ov); }
        card.classList.remove('celebrando');
        if (onFin) { onFin(); }
        return;
      }
      card.style.height = card.offsetHeight + 'px';
      void card.offsetHeight; // reflow para animar desde la altura actual
      card.classList.add('colapsando');
      card.style.height = '0px'; card.style.marginTop = '0'; card.style.marginBottom = '0';
      var hecho = false;
      var fin = function () {
        if (hecho) return; hecho = true;
        card.removeEventListener('transitionend', fin);
        if (ov.parentNode) { ov.parentNode.removeChild(ov); }
        card.classList.remove('celebrando');
        if (onFin) { onFin(); }
        card.classList.remove('colapsando');
        card.style.height = ''; card.style.marginTop = ''; card.style.marginBottom = '';
      };
      card.addEventListener('transitionend', fin);
      setTimeout(fin, 700);
    }, 1800);
  }

  // Confirmación DENTRO de la card (al des-marcar entregado/cobrado).
  function confirmarEnCard(card, mensaje, onSi) {
    card.classList.add('con-confirm');
    var ov = document.createElement('div');
    ov.className = 'confirm-overlay';
    ov.innerHTML = '<div class="conf-msg">' + escapeHtml(mensaje) + '</div>'
      + '<div class="conf-acc"><button type="button" class="conf-no">Cancelar</button>'
      + '<button type="button" class="conf-si">Sí, confirmar</button></div>';
    card.appendChild(ov);
    function cerrar() { if (ov.parentNode) { ov.parentNode.removeChild(ov); } card.classList.remove('con-confirm'); }
    ov.querySelector('.conf-no').addEventListener('click', function (ev) { ev.preventDefault(); ev.stopPropagation(); cerrar(); });
    ov.querySelector('.conf-si').addEventListener('click', function (ev) { ev.preventDefault(); ev.stopPropagation(); cerrar(); onSi(); });
  }

  // ---- (11-dic-2026, Alejandro) sacar a alguien de la lista: primero el porqué ----
  // Si solo cambia de fecha, se mueve (no se pierde). Si sale, queda con su motivo en «Clientes perdidos»,
  // con «Deshacer» unos segundos y «Volver a la lista» desde ahí.
  var MOTIVOS_SACAR = [
    { k: 'fecha', t: '📅 Cambia de fecha' },
    { k: 'cancelo', t: '❌ Canceló', m: 'Canceló' },
    { k: 'repetida', t: '🔁 Estaba repetida', m: 'Estaba repetida' },
    { k: 'otro', t: '✏️ Otro motivo', m: 'Otro motivo' }
  ];
  function sacarDeLista(id, card) {
    var cli = card.querySelector('.cliente');
    var nombre = cli ? cli.textContent.trim() : 'Cliente';
    var elegido = '';
    var bg = document.createElement('div');
    bg.className = 'modal-bg';
    bg.innerHTML = '<div class="modal sacar-modal"><button type="button" class="modal-x" aria-label="Cerrar">✕</button>'
      + '<h3>¿Por qué sale de la lista?</h3>'
      + '<p class="modal-sub"><b>' + escapeHtml(nombre) + '</b> · ' + escapeHtml(fechaLarga(fechaDe(id))) + '</p>'
      + '<div class="sacar-ops">' + MOTIVOS_SACAR.map(function (o) {
        return '<button type="button" class="sacar-op" data-k="' + o.k + '">' + o.t + '</button>';
      }).join('') + '</div>'
      + '<div class="sacar-fecha" hidden><label class="nv-conf-et" for="sacar-f">¿Para qué día?</label>'
      + '<input type="date" id="sacar-f" value="' + escapeHtml(fechaDe(id) || '') + '">'
      + '<p class="modal-sub">No sale de la lista, solo se mueve a ese día.</p></div>'
      + '<div class="sacar-com" hidden><label class="nv-conf-et" for="sacar-c">Comentario (opcional)</label>'
      + '<textarea id="sacar-c" rows="2" maxlength="200" placeholder="Por ejemplo, arrendó con otra empresa"></textarea></div>'
      + '<p class="nv-conf-err" hidden></p>'
      + '<div class="modal-acciones"><button type="button" class="btn-modal cancelar">Cancelar</button>'
      + '<button type="button" class="btn-modal sacar-ok" disabled>Elige un motivo</button></div></div>';
    document.body.appendChild(bg);
    function cerrar() { if (document.body.contains(bg)) { document.body.removeChild(bg); } }
    bg.addEventListener('click', function (ev) { if (ev.target === bg) { cerrar(); } });
    bg.querySelector('.cancelar').addEventListener('click', cerrar);
    bg.querySelector('.modal-x').addEventListener('click', cerrar);
    var ok = bg.querySelector('.sacar-ok'), err = bg.querySelector('.nv-conf-err');
    bg.querySelectorAll('.sacar-op').forEach(function (b) {
      b.addEventListener('click', function () {
        elegido = b.getAttribute('data-k');
        bg.querySelectorAll('.sacar-op').forEach(function (o) { o.classList.toggle('on', o === b); });
        bg.querySelector('.sacar-fecha').hidden = elegido !== 'fecha';
        bg.querySelector('.sacar-com').hidden = elegido === 'fecha';
        ok.disabled = false;
        ok.className = 'btn-modal sacar-ok ' + (elegido === 'fecha' ? 'primary' : 'peligro');
        ok.textContent = elegido === 'fecha' ? '📅 Mover a ese día' : '✕ Sacar de la lista';
        err.hidden = true;
      });
    });
    ok.addEventListener('click', function () {
      if (elegido === 'fecha') {
        var f = bg.querySelector('#sacar-f').value;
        if (!f) { err.textContent = 'Elige el día nuevo.'; err.hidden = false; return; }
        cerrar();
        if (f !== fechaDe(id)) { flipReubicar(function () { upsert(id, { fecha: f }); }); }
        avisoDeshacer('📅 ' + nombre + ' quedó para el ' + fechaBoton(f), null);
        return;
      }
      var m = MOTIVOS_SACAR.filter(function (o) { return o.k === elegido; })[0];
      var com = bg.querySelector('#sacar-c').value.replace(/\s+/g, ' ').trim();
      if (com) { com = com.charAt(0).toUpperCase() + com.slice(1); }
      var notaAntes = (estado[id] || {}).nota || null;
      var nota = elegido === 'otro' && com ? com : m.m + (com ? '. ' + com : '');
      cerrar();
      card.classList.add('saliendo');
      upsert(id, { eliminado: true, nota: nota });
      salirIzquierda(card, function () {
        card.classList.remove('saliendo');
        reubicarCards(); actualizarProgreso(); aplicarAnteriores(); aplicarTareas(); refrescarComision();
      });
      avisoDeshacer('✕ Se sacó a ' + nombre + ' de la lista', function () { upsert(id, { eliminado: false, nota: notaAntes }); });
    });
  }
  function volverALista(id) {
    upsert(id, { eliminado: false, nota: null });
  }
  // Aviso abajo con «Deshacer» por 8 segundos
  function avisoDeshacer(texto, alDeshacer) {
    var v = document.querySelector('.deshacer-toast');
    if (v) { v.parentNode.removeChild(v); }
    var t = document.createElement('div');
    t.className = 'deshacer-toast';
    t.innerHTML = '<span>' + escapeHtml(texto) + '</span>' + (alDeshacer ? '<button type="button">Deshacer</button>' : '');
    document.body.appendChild(t);
    var quitar = function () { if (t.parentNode) { t.parentNode.removeChild(t); } };
    if (alDeshacer) { t.querySelector('button').addEventListener('click', function () { quitar(); alDeshacer(); }); }
    setTimeout(quitar, alDeshacer ? 8000 : 3500);
  }

  // Sale por la izquierda y cierra el hueco suavemente (las de abajo suben).
  function salirIzquierda(card, onFin) {
    card.style.height = card.offsetHeight + 'px';
    void card.offsetHeight;
    card.classList.add('saliendo-anim');
    card.style.transform = 'translateX(-110%)';
    card.style.opacity = '0';
    setTimeout(function () { card.style.height = '0px'; card.style.marginTop = '0'; card.style.marginBottom = '0'; }, 280);
    var hecho = false;
    function fin() {
      if (hecho) return; hecho = true;
      card.classList.remove('saliendo-anim');
      card.style.height = ''; card.style.transform = ''; card.style.opacity = ''; card.style.marginTop = ''; card.style.marginBottom = '';
      if (onFin) { onFin(); }
    }
    setTimeout(fin, 660);
  }

  // ====================== TAREAS (limpiezas / retiros) ======================
  function tContactadoDe(id) { var s = tEstado[id]; return !!(s && s.contactado); }
  function tRealizadaDe(id) {
    var s = tEstado[id];
    if (s && typeof s.realizada === 'boolean') return s.realizada;
    return !!(TAREAS[id] && TAREAS[id].hecha);
  }
  function pintarTarea(card) {
    var id = card.getAttribute('data-tid');
    var cont = tContactadoDe(id);
    var cb = card.querySelector('.btn-coordinar');
    if (cb) {
      if (cont) { cb.textContent = '✓ Ya lo contacté'; cb.disabled = true; cb.classList.add('contactado'); }
      else { cb.innerHTML = WA_SVG + ' Coordinar con el cliente'; cb.disabled = false; cb.classList.remove('contactado'); }
    }
    var acc = card.querySelector('.contacto-accesos');
    if (acc) { acc.hidden = !cont; }
    var hint = card.querySelector('.tarea-hint');
    if (hint) { hint.textContent = cont ? '🟢 Coordinado · listo para realizar' : '⚪ Pendiente · coordina con el cliente'; hint.hidden = false; }
  }
  function pintarTareas() { document.querySelectorAll('.tarea-card[data-tid]').forEach(pintarTarea); }

  function tUpsert(id, patch) {
    var prev = tEstado[id] || {};
    var row = { id: id, contactado: tContactadoDe(id), realizada: tRealizadaDe(id), realizada_at: prev.realizada_at || null };
    for (var k in patch) { row[k] = patch[k]; }
    tEstado[id] = row;
    var card = document.querySelector('.tarea-card[data-tid="' + String(id).replace(/"/g, '\\"') + '"]');
    if (card) { pintarTarea(card); }
    if (!SUPA.url || !SUPA.key) return Promise.resolve();
    return fetch(SUPA.url + '/rest/v1/tarea_estado', {
      method: 'POST',
      headers: headers({ 'Content-Type': 'application/json', 'Prefer': 'resolution=merge-duplicates,return=minimal' }),
      body: JSON.stringify(row)
    }).then(function (r) { if (!r.ok) { throw new Error('HTTP ' + r.status); } bannerOnline(true); })
      .catch(function (e) { console.warn(e); bannerOnline(false); });
  }

  // Filtra las tareas (limpiezas/retiros) por sección:
  //  - solo se muestran las de entregas ENTREGADAS (y no eliminadas);
  //  - por defecto solo hasta hoy+5 días (más los pendientes vencidos);
  //  - las realizadas se ocultan salvo "Ver realizadas".
  // Dos toggles arriba (bajo el título): "Ver todas" (futuras) y "Ver realizadas".
  function aplicarTareas() {
    var lim = isoDesplazado(5); // ventana: hasta hoy + 5 días
    document.querySelectorAll('section.agregado[data-tareas]').forEach(function (sec) {
      var verReal = sec.getAttribute('data-ver-real') === 'si';
      var verTodas = sec.getAttribute('data-ver-todas') === 'si';
      var nReal = 0, nFuturo = 0, nVisible = 0;
      sec.querySelectorAll('.tarea-card[data-tid]').forEach(function (c) {
        if (c.classList.contains('celebrando')) return;
        var tid = c.getAttribute('data-tid');
        var ent = c.getAttribute('data-ent') || parentEntId(tid);
        var f = c.getAttribute('data-fecha') || '';
        var entregado = entregadoDe(ent) && !eliminadoDe(ent);
        var realizada = tRealizadaDe(tid);
        var futuro = f > lim;
        var hideNoEnt = !entregado;
        var hideReal = entregado && realizada && !verReal;
        var hideFut = entregado && !realizada && futuro && !verTodas;
        c.classList.toggle('oculto-no-entregado', hideNoEnt);
        c.classList.toggle('oculto-anterior', hideReal);
        c.classList.toggle('oculto-futuro', hideFut);
        if (entregado && realizada) nReal++;
        if (entregado && !realizada && futuro) nFuturo++;
        if (!hideNoEnt && !hideReal && !hideFut) nVisible++;
      });
      // Ocultar encabezados de día sin tareas visibles.
      sec.querySelectorAll('.tarea-dia').forEach(function (dia) {
        var vis = dia.querySelectorAll('.tarea-card:not(.oculto-no-entregado):not(.oculto-anterior):not(.oculto-futuro)').length;
        dia.classList.toggle('oculto', !vis);
      });
      var cnt = sec.querySelector('.conteo');
      if (cnt) { cnt.textContent = nVisible; }
      var bTodas = sec.querySelector('.ver-todas');
      if (bTodas) {
        if (!nFuturo) { bTodas.hidden = true; }
        else {
          bTodas.hidden = false;
          bTodas.textContent = (verTodas ? '▴ Mostrar solo próximos 5 días' : '📅 Ver todas — próximas (' + nFuturo + ')');
          bTodas.classList.toggle('modo-activo', verTodas);
        }
      }
      var bReal = sec.querySelector('.ver-realizadas');
      if (bReal) {
        if (!nReal) { bReal.hidden = true; }
        else {
          bReal.hidden = false;
          bReal.textContent = (verReal ? '▴ Ocultar realizadas (' : '✓ Ver realizadas (') + nReal + ')';
          bReal.classList.toggle('modo-activo', verReal);
        }
      }
      // Si no queda nada visible ni toggles disponibles, se oculta la sección
      // (a menos que estemos en "Ver completadas", que lo maneja aplicarAnteriores).
      if (!modoCompletadas && !busqActiva()) { sec.style.display = (nVisible || nReal || nFuturo) ? '' : 'none'; }
    });
  }

  function wireTareas() {
    document.querySelectorAll('.tarea-card[data-tid]').forEach(function (card) {
      var id = card.getAttribute('data-tid');
      var t = TAREAS[id] || {};
      var cb = card.querySelector('.btn-coordinar');
      if (cb) {
        cb.addEventListener('click', function (ev) {
          ev.preventDefault();
          if (cb.disabled || tContactadoDe(id)) return;
          var dia = diaRelativo(t.fecha);
          // Se presenta quien llega y pregunta UNA cosa (10-sep, misma corrección que el
          // botón de contacto de la entrega): antes prometía «le confirmo el horario»
          // —una promesa que nadie cumple después— y no preguntaba nada, así que el
          // repartidor llegaba sin saber si podía entrar. Los iconos se quedan: son los
          // que Alejandro prefiere en lo que ve el cliente.
          var msg = (t.tipo === 'retiro')
            ? 'Hola 👋, le escribo de Destape Rápido, soy el repartidor. Voy a retirar su baño ' + dia + '. ¿Me confirma que puedo pasar? ¡Gracias! 🙌'
            : 'Hola 👋, le escribo de Destape Rápido, soy el repartidor. Voy a hacer el aseo de su baño ' + dia + '. ¿Me confirma que puedo pasar? ¡Gracias! 🙌';
          tUpsert(id, { contactado: true });
          if (t.tel) { window.location.href = 'whatsapp://send?phone=' + t.tel + '&text=' + encodeURIComponent(msg); }
        });
      }
      card.querySelectorAll('.acc-link').forEach(function (a) {
        a.addEventListener('click', function (ev) {
          ev.preventDefault(); ev.stopPropagation();
          var href = a.getAttribute('href') || '';
          if (/^https?:/.test(href)) { window.open(href, '_blank'); } else { window.location.href = href; }
        });
      });
      var rb = card.querySelector('.btn-realizada');
      if (rb) {
        rb.addEventListener('click', function (ev) {
          ev.preventDefault();
          if (tRealizadaDe(id)) return;
          var pregunta = (t.tipo === 'retiro') ? '¿Confirmas que hiciste el retiro?' : '¿Confirmas que hiciste la limpieza?';
          confirmarEnCard(card, pregunta, function () {
            card.classList.add('celebrando');
            tUpsert(id, { realizada: true, realizada_at: new Date().toISOString() });
            var msg = (t.tipo === 'retiro') ? '✅ Retiro realizado con éxito' : '✅ Limpieza realizada con éxito';
            celebrar(card, msg, aplicarTareas);
          });
        });
      }
    });
    // Toggle "Ver realizadas": muestra/oculta las tareas ya hechas de esa sección.
    document.querySelectorAll('.ver-realizadas').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var sec = btn.closest('section.agregado');
        if (!sec) return;
        sec.setAttribute('data-ver-real', sec.getAttribute('data-ver-real') === 'si' ? 'no' : 'si');
        aplicarTareas();
      });
    });
    // Toggle "Ver todas": muestra/oculta las tareas más allá de los próximos 5 días.
    document.querySelectorAll('.ver-todas').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var sec = btn.closest('section.agregado');
        if (!sec) return;
        sec.setAttribute('data-ver-todas', sec.getAttribute('data-ver-todas') === 'si' ? 'no' : 'si');
        aplicarTareas();
      });
    });
  }

  function loadTareas() {
    // (15-nov) sin tareas en la página (las secciones de limpiezas y retiros se quitaron el 7-nov)
    // no se pide su estado: una lectura menos en cada carga
    if (!SUPA.url || !SUPA.key || !Object.keys(TAREAS).length) { pintarTareas(); aplicarTareas(); return; }
    leer('/rest/v1/tarea_estado?select=*')
      .then(function (rows) { (rows || []).forEach(function (row) { tEstado[row.id] = row; }); })
      .catch(function (e) { console.warn(e); })
      .then(function () { pintarTareas(); aplicarTareas(); });
  }

  function bannerOnline(ok) {
    var p = document.getElementById('estado-online');
    if (!p) return;
    if (ok) { p.hidden = true; }
    else { p.hidden = false; p.textContent = '⚠ Sin conexión: el último cambio no se guardó. Reintenta.'; }
  }

  function upsert(id, patch) {
    var prev = estado[id] || {};
    var row = {
      id: id, estado: estadoDe(id), fecha: fechaDe(id) || null,
      comision_pagada: pagadaDe(id), pagada_at: prev.pagada_at || null, contactado: contactadoDe(id),
      reagendar_avisado: reagendarAvisadoDe(id), eliminado: eliminadoDe(id)
    };
    for (var k in patch) { row[k] = patch[k]; }
    if (row.fecha === '') { row.fecha = null; }
    estado[id] = row;
    var card = EN_DOM[id] || qCard(id);
    if (card) { pintarCard(card); }
    reubicarCards();
    actualizarProgreso();
    aplicarAnteriores();
    aplicarTareas();
    refrescarComision(); // la cabecera al tiro; la pestaña Comisión solo si está a la vista
    pintarPerdidos();    // (19-nov) sacar una tarjeta la suma al tiro a los clientes perdidos
    if (!SUPA.url || !SUPA.key) return Promise.resolve(true);
    return fetch(SUPA.url + '/rest/v1/entrega_estado', {
      method: 'POST',
      headers: headers({ 'Content-Type': 'application/json', 'Prefer': 'resolution=merge-duplicates,return=minimal' }),
      body: JSON.stringify(row)
    }).then(function (r) {
      if (!r.ok) { throw new Error('HTTP ' + r.status); }
      bannerOnline(true); return true;
    }).catch(function (e) { console.warn('No se pudo guardar', e); bannerOnline(false); return false; });
  }

  // ====================== VISTA COMISIÓN (flujo de pago) ======================
  function loadSel() { try { return JSON.parse(localStorage.getItem(SEL_KEY)); } catch (e) { return null; } }
  function saveSel() { try { localStorage.setItem(SEL_KEY, JSON.stringify(Array.from(comDesel))); } catch (e) {} }
  function seleccionadas() { return comPorPagar.concat(pubPorPagar).filter(function (id) { return !comDesel.has(id); }); }

  function comisionables() {
    var ids = Object.keys(META).filter(function (id) {
      var m = META[id];
      return m.comisiona && m.comision && cobradoDe(id) && !eliminadoDe(id);
    });
    ids.sort(function (a, b) { return (fechaDe(a) || '').localeCompare(fechaDe(b) || ''); });
    return ids;
  }

  // ====================== VISTA MES ======================
  // La cabecera muestra «llevo X / Y si se cobra todo» y esa cifra no se podía abrir:
  // para saber de dónde salía había que sumar las tarjetas a mano. Tocarla ahora lleva
  // acá, al mes desglosado. Se calcula del mismo META y los mismos estados vivos que
  // pintan las tarjetas, así que nunca puede decir algo distinto de lo que se ve arriba.
  var mesElegido = null;   // 'AAAA-MM'; null = el mes con la entrega más reciente
  var mesFiltro = 'todas'; // 'todas' | 'falta'

  function mesesConEntregas() {
    var set = {};
    Object.keys(META).forEach(function (id) {
      if (eliminadoDe(id)) return;
      var f = fechaDe(id);
      if (f && f.length >= 7) { set[f.slice(0, 7)] = true; }
    });
    return Object.keys(set).sort().reverse();
  }

  function nombreMes(m) {
    var p = (m || '').split('-');
    if (p.length !== 2) return m;
    return (MESES[parseInt(p[1], 10) - 1] || m) + ' ' + p[0];
  }

  function renderMes() {
    var cont = document.getElementById('mes-panel');
    var sel = document.getElementById('mes-select');
    if (!cont || !sel) return;

    var meses = mesesConEntregas();
    if (!meses.length) { sel.innerHTML = ''; cont.innerHTML = '<p class="mes-vacio">Todavía no hay entregas cargadas.</p>'; return; }
    if (!mesElegido || meses.indexOf(mesElegido) === -1) { mesElegido = meses[0]; }
    sel.innerHTML = meses.map(function (m) {
      return '<option value="' + m + '"' + (m === mesElegido ? ' selected' : '') + '>'
        + escapeHtml(nombreMes(m).charAt(0).toUpperCase() + nombreMes(m).slice(1)) + '</option>';
    }).join('');

    var ids = Object.keys(META).filter(function (id) {
      return !eliminadoDe(id) && (fechaDe(id) || '').slice(0, 7) === mesElegido;
    });
    ids.sort(function (a, b) { return (fechaDe(a) || '').localeCompare(fechaDe(b) || ''); });

    var total = 0, cobrado = 0, banos = 0, pendientes = [];
    ids.forEach(function (id) {
      var m = META[id], mto = m.monto || 0;
      total += mto;
      if (m.tipo === 'bano') { banos += (m.banos || 0); }
      if (cobradoDe(id)) { cobrado += mto; } else { pendientes.push(id); }
    });

    // Una sola lista con filtro, no dos: antes lo pendiente salía dos veces (marcado en
    // ámbar arriba y repetido abajo en «lo que falta cobrar»), y leyendo el panel parecía
    // que había el doble de entregas por cobrar de las que hay.
    var verSoloFalta = (mesFiltro === 'falta') && pendientes.length > 0;
    var mostrar = verSoloFalta ? pendientes : ids;

    var html = '<div class="mes-cifras">'
      + '<div class="mes-c total"><div class="r">Total del mes</div><div class="v">' + clp(total) + '</div></div>'
      + '<div class="mes-c ok"><div class="r">Ya cobrado</div><div class="v">' + clp(cobrado) + '</div></div>'
      + '<div class="mes-c falta"><div class="r">Por cobrar</div><div class="v">' + clp(total - cobrado) + '</div></div>'
      + '</div>';
    if (pendientes.length) {
      html += '<div class="mes-filtro">'
        + '<button type="button" data-filtro="todas"' + (verSoloFalta ? '' : ' class="on"') + '>'
        + 'Todas · ' + ids.length + '</button>'
        + '<button type="button" data-filtro="falta"' + (verSoloFalta ? ' class="on falta"' : '') + '>'
        + 'Por cobrar · ' + pendientes.length + '</button>'
        + '</div>';
    }
    html += '<div class="mes-tit"><span>' + mostrar.length + ' entregas</span>'
      + '<span>' + banos + ' baños en el mes</span></div>'
      + '<div class="mes-lista">';
    mostrar.forEach(function (id) {
      var m = META[id], pend = !cobradoDe(id);
      var f = (fechaDe(id) || '');
      html += '<div class="mes-f' + (pend ? ' pend' : '') + '">'
        + '<span class="d">' + escapeHtml(f.slice(8) || '—') + '</span>'
        + '<span class="cli">' + escapeHtml(m.cliente || id) + '</span>'
        + '<span class="mto">' + clp(m.monto || 0)
        + (condCobro(m) ? '<small class="mto-c">' + condCobro(m) + '</small>' : '') + '</span>'
        + '<span class="et">' + (pend ? 'por cobrar' : 'cobrado') + '</span>'
        + '</div>';
    });
    if (!mostrar.length) { html += '<p class="mes-vacio">No hay entregas en este mes.</p>'; }
    html += '</div>';
    // (19-nov-2026) al final, los clientes perdidos del mes (no suman en las cifras de arriba)
    // en el orden de la lista de arriba (del 1 al 31); sin la etiqueta «perdido» por fila: el título ya lo dice
    // y así el nombre y el motivo tienen más espacio
    var perdMes = perdidos().filter(function (p) { return p.fecha.slice(0, 7) === mesElegido; }).reverse();
    if (perdMes.length) {
      var montoPerd = perdMes.reduce(function (s, p) { return s + p.monto; }, 0);
      html += '<div class="mes-tit perd"><span>' + perdMes.length + (perdMes.length === 1 ? ' cliente perdido' : ' clientes perdidos')
        + '</span><span>' + clp(montoPerd) + '</span></div><div class="mes-lista perd">';
      perdMes.forEach(function (p) {
        html += '<div class="mes-f perd">'
          + '<span class="d">' + escapeHtml(p.fecha.slice(8) || '—') + '</span>'
          + '<span class="cli">' + escapeHtml(p.cliente) + '<small class="mot">' + escapeHtml(p.motivo) + '</small></span>'
          + '<span class="mto">' + clp(p.monto) + (p.cond ? '<small class="mto-c">' + p.cond + '</small>' : '') + '</span>'
          + '</div>';
      });
      html += '</div>';
    }
    cont.innerHTML = html;

    cont.querySelectorAll('.mes-filtro button').forEach(function (b) {
      b.addEventListener('click', function () {
        mesFiltro = b.getAttribute('data-filtro');
        renderMes();
      });
    });
  }

  // ====================== CLIENTES PERDIDOS ======================
  /* (19-nov-2026, pedido de Alejandro) «al final mostrar todos los clientes perdidos, y que también se
     vea en el mes». Perdido = una entrega que se sacó y no se hizo. Sale de dos lados:
      (1) las que se sacaron desde esta página (entrega_estado.eliminado, botón 🗑 de la tarjeta);
      (2) las que retiró el bot porque el cliente canceló o quedó en pausa (entrega.eliminado). Esas no
          vienen en la carga normal (la consulta `lite` las deja fuera): se piden aparte DESPUÉS de pintar
          (Q.perdidas, no atrasan la carga) y quedan guardadas en el teléfono para abrir sin señal.
     NO cuentan como perdidas, porque no se perdió nada:
      - las cobradas (la plata llegó; pasa cuando el bot retira una tarjeta ya pagada);
      - las de prueba (nombre con «prueba» o el WhatsApp de Alejandro);
      - las reemplazadas por otra tarjeta del mismo cliente: el bot vuelve a despachar con id nuevo
        cuando cambia la fecha o el monto (misma persona, otra tarjeta). Con los datos del 19-nov
        eran 5 casos así.
     Si un cliente se perdió dos veces seguidas (reagendó y después canceló), sale una sola vez. */
  var PERDIDAS_BOT = [];        // filas de `entrega` con eliminado=true de ESTA vista
  var perdidosAbierto = false;
  var CACHE_PERD = 'entregas_perdidas_v1' + SUFIJO_VISTA;
  function tel8(t) { var d = soloDigitosJS(t); return d.length >= 8 ? d.slice(-8) : ''; }
  function nombreNorm(s) { return normTxtJS(s).replace(/\([^)]*\)/g, ' ').replace(/\s+/g, ' ').trim(); }
  function diasEntre(a, b) {
    var x = dateDe(String(a || '').slice(0, 10)), y = dateDe(String(b || '').slice(0, 10));
    return (x && y) ? Math.abs(x - y) / 864e5 : Infinity;
  }
  // ¿son la misma persona? Por teléfono; por nombre solo si a una de las dos le falta el teléfono.
  function mismaPersona(a, b) {
    if (a.tel && b.tel) { return a.tel === b.tel; }
    return !!a.nom && a.nom === b.nom;
  }
  function perdidos() {
    if (!ROWS.length && !PERDIDAS_BOT.length) { return []; }
    var dueno = tel8(APP.whatsapp || '');
    var ficha = function (row, id) {
      var d = (row && row.data) || {};
      var st = estado[id] || {};
      return { id: id, d: d, tel: tel8(d.telefono), nom: nombreNorm(d.cliente),
        fecha: String(st.fecha || row.fecha || d.fecha || '').slice(0, 10),
        inf: String(row.informado_at || '').slice(0, 10), nota: String(st.nota || '').trim() };
    };
    var vistos = {}, cand = [], vivas = [];
    ROWS.forEach(function (row) {
      var id = idDeFila(row);
      if (!id || vistos[id]) { return; }
      vistos[id] = 1;
      if (eliminadoDe(id)) { cand.push(ficha(row, id)); cand[cand.length - 1].bot = false; }
      else { vivas.push(ficha(row, id)); }
    });
    PERDIDAS_BOT.forEach(function (row) {
      var id = idDeFila(row);
      if (!id || vistos[id]) { return; } // volvió a la lista (ya no está retirada): manda la carga viva
      vistos[id] = 1;
      cand.push(ficha(row, id)); cand[cand.length - 1].bot = true;
    });
    cand = cand.filter(function (c) {
      if (cobradoDe(c.id)) { return false; }
      if (/prueba|no conectado/i.test(String(c.d.cliente || '')) || (dueno && c.tel === dueno)) { return false; }
      // reemplazada por una tarjeta viva del mismo cliente: la misma fecha, o despachada después y a menos de un mes
      return !vivas.some(function (o) {
        if (!mismaPersona(c, o)) { return false; }
        var dd = diasEntre(c.fecha, o.fecha);
        return dd <= 2 || (dd <= 31 && !!o.inf && o.inf >= c.inf);
      });
    });
    // el mismo cliente perdido dos veces a menos de un mes: queda la última que traía monto (pasó en
    // agosto: la segunda tarjeta salió sin monto ni teléfono y la buena era la primera)
    var conMonto = function (c) { return Number(((c.d || {}).pago || {}).monto) > 0 ? 1 : 0; };
    var gana = function (o, c) {
      if (conMonto(o) !== conMonto(c)) { return conMonto(o) > conMonto(c); }
      return o.inf > c.inf || (o.inf === c.inf && o.id > c.id);
    };
    cand = cand.filter(function (c) {
      return !cand.some(function (o) {
        return o !== c && mismaPersona(c, o) && diasEntre(c.fecha, o.fecha) <= 31 && gana(o, c);
      });
    });
    return cand.map(function (c) {
      var m = META[c.id] || metaDeData(c.d);
      var g = geoDeData(c.d);
      return { id: c.id, cliente: String(c.d.cliente || 'Cliente sin nombre'), fecha: c.fecha,
        monto: Number(m.monto) || 0, cond: condCobro(m), tel: soloDigitosJS(c.d.telefono || ''),
        comuna: (g.comuna && g.comuna !== 'Sin comuna') ? g.comuna : String(c.d.comuna || ''),
        motivo: c.nota || (c.bot ? 'Canceló con el bot' : 'Se sacó de la lista'), volver: !c.bot && eliminadoDe(c.id) };
    }).sort(function (a, b) { return a.fecha < b.fecha ? 1 : (a.fecha > b.fecha ? -1 : 0); });
  }
  // Al pie de Entregas: el botón «Ver clientes perdidos (N)» y, abierto, todos, de lo más nuevo a lo más viejo.
  function pintarPerdidos() {
    var pie = document.getElementById('perdidos-pie');
    if (!pie) { return; }
    var lista = CARGADO ? perdidos() : [];
    if (!lista.length) { pie.hidden = true; pie.innerHTML = ''; perdidosAbierto = false; return; }
    pie.hidden = false;
    var html = '<button type="button" class="ver-perdidos' + (perdidosAbierto ? ' abierto' : '') + '" data-acc="ver-perdidos">'
      + (perdidosAbierto ? '▴ Cerrar clientes perdidos' : '✕ Ver clientes perdidos') + ' (' + lista.length + ')</button>';
    if (perdidosAbierto) {
      var total = lista.reduce(function (s, p) { return s + p.monto; }, 0);
      html += '<div class="perd-hero"><div class="r">Clientes perdidos</div><div class="v">' + clp(total) + '</div>'
        + '<div class="s">' + lista.length + (lista.length === 1 ? ' entrega que no se hizo' : ' entregas que no se hicieron') + '</div></div>';
      var mesAct = '';
      lista.forEach(function (p, i) {
        var mes = p.fecha.slice(0, 7);
        if (mes !== mesAct) {
          mesAct = mes;
          var delMes = lista.filter(function (q) { return q.fecha.slice(0, 7) === mes; });
          var suma = delMes.reduce(function (s, q) { return s + q.monto; }, 0);
          var nom = mes ? nombreMes(mes) : 'Sin fecha';
          html += '<div class="perd-mes"><span>' + escapeHtml(nom.charAt(0).toUpperCase() + nom.slice(1)) + ' · ' + delMes.length
            + '</span><span>' + clp(suma) + '</span></div>';
        }
        var donde = [p.comuna, p.fecha ? fechaLarga(p.fecha) : ''].filter(Boolean).join(' · ');
        html += '<div class="perd-item">'
          + '<div class="perd-main"><div class="perd-cli">' + escapeHtml(p.cliente) + '</div>'
          + (donde ? '<div class="perd-dir">📍 ' + escapeHtml(donde) + '</div>' : '')
          + (p.tel ? '<div class="perd-dir"><a href="https://wa.me/' + p.tel + '" target="_blank" rel="noopener">' + WA_SVG + ' +' + p.tel + '</a></div>' : '')
          + '<div class="perd-motivo">✕ ' + escapeHtml(p.motivo) + '</div>'
          + (p.volver ? '<button type="button" class="perd-volver" data-volver="' + escapeHtml(p.id) + '">↩ Volver a la lista</button>' : '') + '</div>'
          + '<div class="perd-monto">' + clp(p.monto) + (p.cond ? '<small>' + p.cond + '</small>' : '') + '</div>'
          + '</div>';
      });
    }
    pie.innerHTML = html;
  }
  // Las que retiró el bot: se piden una vez por visita, después de pintar.
  function cargarPerdidasBot() {
    if (SIN_VISTA || !SUPA.url || !SUPA.key || !Q.perdidas) { return; }
    leer(Q.perdidas).then(function (rows) {
      if (!Array.isArray(rows)) { return; }
      PERDIDAS_BOT = rows.filter(esDeEstaVista);
      cacheSet(CACHE_PERD, PERDIDAS_BOT);
      pintarPerdidos();
      /*@NUEVO:perdidas@*/
      if (VISTA_ACTUAL === 'mes') { renderMes(); }
    });
  }

  // Total recaudado: lo que LLEVAN (cobrado) y el total si se concreta TODO.
  // También actualiza el contador de pendientes (no completadas) en vivo.
  function actualizarGanado() {
    var llevan = 0, total = 0, pend = 0;
    Object.keys(META).forEach(function (id) {
      if (eliminadoDe(id)) { return; }
      var mm = META[id].monto || 0;
      total += mm;
      if (cobradoDe(id)) { llevan += mm; }
      if (estadoDe(id) !== 'cobrado') { pend++; }
    });
    // Mientras no lleguen los datos vivos, la cabecera muestra el esqueleto: las cifras
    // horneadas pueden ser de hace semanas (33 pendientes que ya no existen).
    if (!CARGADO) { setHeaderH(); return; }
    var el = document.getElementById('ganado-total');
    if (el) { el.innerHTML = '💰 <b>' + clp(llevan) + '</b> <span class="proy">/ ' + clp(total) + ' si se cobra todo</span>'; }
    /*@NUEVO:ganado@*/
    var pc = document.getElementById('pend-count');
    if (pc) { pc.textContent = pend; }
    var pp = document.getElementById('pend-pal');
    if (pp) { pp.textContent = pend === 1 ? 'pendiente' : 'pendientes'; }
    setHeaderH(); // el alto del header cambia con la línea de "ganado"
    // la vista del mes sale del mismo cálculo: se repinta junto con él si está a la vista
    // (15-nov); si no, se pinta al abrirla (irAVista siempre la repinta)
    if (VISTA_ACTUAL === 'mes') { renderMes(); }
  }

  function setActualizado(txt) { var a = document.getElementById('hdr-act'); if (a) { a.textContent = txt; } }
  function horaCorta(d) { var h = d.getHours(), m = d.getMinutes(); return (h < 10 ? '0' : '') + h + ':' + (m < 10 ? '0' : '') + m; }

  // ====================== PUBLICIDAD (cobro_publicidad) ======================
  function upsertPub(id, patch) {
    var prev = PUB[id] || {};
    var row = {};
    for (var k in prev) { row[k] = prev[k]; }
    for (var q in patch) { row[q] = patch[q]; }
    PUB[id] = row;
    renderHeaderPub(); refrescarComision();
    if (!SUPA.url || !SUPA.key) return Promise.resolve(true);
    return fetch(SUPA.url + '/rest/v1/cobro_publicidad?id=eq.' + encodeURIComponent(id), {
      method: 'PATCH',
      headers: headers({ 'Content-Type': 'application/json', 'Prefer': 'return=minimal' }),
      body: JSON.stringify(patch)
    }).then(function (r) {
      if (!r.ok) { throw new Error('HTTP ' + r.status); }
      bannerOnline(true); return true;
    }).catch(function (e) { console.warn('No se pudo guardar publicidad', e); bannerOnline(false); return false; });
  }

  // Miniatura + monto pendiente a la derecha de la cabecera. Sin cobros, no aparece.
  function renderHeaderPub() {
    var btn = document.getElementById('hdr-pub');
    if (!btn) { return; }
    var ids = pubActivos();
    if (!ids.length) { btn.hidden = true; setHeaderH(); return; }
    var pend = pubPendientes();
    var muestra = PUB[pend[0] || ids[0]];
    var img = btn.querySelector('.hdr-pub-img');
    var src = muestra.miniatura || muestra.imagen || '';
    if (img && src && img.getAttribute('src') !== src) {
      img.src = src;
      img.onerror = function () { if (muestra.imagen && img.src.indexOf(muestra.imagen) === -1) { img.src = muestra.imagen; } };
    }
    var total = pend.reduce(function (t, id) { return t + (Number(PUB[id].monto) || 0); }, 0);
    var m = btn.querySelector('.hdr-pub-monto');
    if (m) {
      if (pend.length) { m.textContent = clp(total); m.classList.remove('al-dia'); }
      else { m.textContent = 'Al día ✓'; m.classList.add('al-dia'); }
    }
    btn.hidden = false;
    setHeaderH();
  }

  // (15-nov) acá había una primera versión de irAVista (la que pulsaba el botón); nunca corría porque
  // la de más abajo, con el mismo nombre, la pisa. Se quitó para que no confunda.

  function bloquePub(id, conBoton) {
    var pb = PUB[id] || {};
    var det = pb.detalle || {};
    var lineas = '';
    if (det.clics != null) { lineas += '<div class="bank-row"><span>Clics (personas que entraron al aviso)</span><b>' + escapeHtml(String(det.clics)) + '</b></div>'; }
    if (det.contactos != null) { lineas += '<div class="bank-row"><span>Contactos (escribieron o llamaron)</span><b>' + escapeHtml(String(det.contactos)) + '</b></div>'; }
    if (det.costo_por_contacto) { lineas += '<div class="bank-row"><span>Costo por cada contacto</span><b>' + clp(det.costo_por_contacto) + '</b></div>'; }
    var chip = pb.pagado
      ? '<span class="pub-chip pag">✓ Pagada' + (pb.pagada_at ? ' · ' + fechaLarga(String(pb.pagada_at).split('T')[0]) : '') + '</span>'
      : '<span class="pub-chip pend">Pendiente</span>';
    var imgHtml = pb.imagen ? '<img class="pub-img" alt="Desglose de la publicidad ' + escapeHtml(pb.campana || '') + '" src="' + escapeHtml(pb.imagen) + '">' : '';
    imgHtml += tablaPorDia(det);
    var boton = (conBoton && !pb.pagado) ? '<button type="button" class="pub-ir" data-id="' + escapeHtml(id) + '">💰 Pagar mi parte</button>' : '';
    return '<div class="pub-bloque">'
      + '<div class="pub-bloque-head"><div><div class="pub-bloque-tit">📣 ' + escapeHtml(pb.campana || 'Publicidad') + '</div>'
      + '<div class="pub-bloque-per">' + escapeHtml(pb.plataforma || '') + ' · ' + escapeHtml(pubPeriodo(pb)) + '</div></div>' + chip + '</div>'
      + '<div class="bank"><div class="bank-row"><span>Total gastado en publicidad</span><b>' + clp(pb.gasto_total) + '</b></div>'
      + lineas
      + '<div class="bank-row bank-total"><span>Tu parte (' + escapeHtml(pubPorc(pb)) + ')</span><b>' + clp(pb.monto) + '</b></div></div>'
      + (det.retorno && det.retorno.generado
          ? '<div class="pub-gen">Con estos avisos se generaron <b>' + clp(det.retorno.generado) + '</b> en '
            + escapeHtml(String(det.retorno.clientes || 0)) + ' clientes.'
            + (det.retorno.veces ? ' Por cada $1 de publicidad volvieron $' + escapeHtml(String(Math.round(det.retorno.veces))) + '.' : '') + '</div>'
          : '')
      + (pb.nota ? '<p class="modal-sub">' + escapeHtml(pb.nota) + '</p>' : '')
      + boton + imgHtml + '</div>';
  }

  // Día por día en texto: cada fila es un día del período con lo que se gastó y cuántos contactaron.
  var DIAS_CORTO = ['dom', 'lun', 'mar', 'mié', 'jue', 'vie', 'sáb'];
  var MESES_CORTO = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];
  function tablaPorDia(det) {
    var dias = (det && det.por_dia) || [];
    if (!dias.length) { return ''; }
    var conContactos = dias.some(function (d) { return Number(d.contactos) > 0; });
    var conClics = dias.some(function (d) { return Number(d.clics) > 0; });
    var tg = 0, tc = 0, tk = 0;
    var filas = dias.map(function (d) {
      var f = new Date(d.fecha + 'T12:00:00');
      var g = Number(d.gasto) || 0, c = Number(d.contactos) || 0, k = Number(d.clics) || 0;
      tg += g; tc += c; tk += k;
      var lbl = DIAS_CORTO[f.getDay()] + ' ' + f.getDate() + ' ' + MESES_CORTO[f.getMonth()];
      return '<tr><td>' + lbl + '</td>'
        + (conClics ? '<td class="' + (k ? '' : 'cero') + '">' + (k ? k : '—') + '</td>' : '')
        + (conContactos ? '<td class="' + (c ? '' : 'cero') + '">' + (c ? c : '—') + '</td>' : '')
        + '<td class="' + (g ? '' : 'cero') + '">' + (g ? clp(g) : 'apagado') + '</td></tr>';
    });
    var explica = '<div class="pub-explica">'
      + (conClics ? '<p><b>Clics</b> son las personas que buscaron en Google, vieron el aviso y lo tocaron para entrar a la página.</p>' : '')
      + (conContactos ? '<p><b>Contactos</b> son las que después escribieron por WhatsApp, llamaron o mandaron el formulario. Ahí llegan los clientes.</p>' : '')
      + '<p><b>Gasto</b> es lo que cobró Google ese día. Google cobra por cada clic, no por mostrar el aviso. Si dice "apagado", ese día los avisos no salieron y no se cobró nada.</p>'
      + '</div>';
    return '<div class="pub-dias-tit">Día por día</div>' + explica + '<table class="pub-dias"><thead><tr><th>Día</th>'
      + (conClics ? '<th>Clics<small>entraron</small></th>' : '')
      + (conContactos ? '<th>Contactos<small>escribieron</small></th>' : '') + '<th>Gasto</th></tr></thead><tbody>'
      + filas.join('')
      + '<tr class="sum"><td>Total</td>' + (conClics ? '<td>' + tk + '</td>' : '') + (conContactos ? '<td>' + tc + '</td>' : '') + '<td>' + clp(tg) + '</td></tr>'
      + '</tbody></table>';
  }

  // (11-dic-2026, Alejandro: «en la publicidad solo salga la última y un botón que muestre las demás, porque existirá el
  // día donde sean cientas») se ven las pendientes y la más nueva. Las demás, detrás de un botón.
  // un solo escuchador para los botones «Ver las anteriores» (sin onclick en línea)
  document.addEventListener('click', function (ev) {
    var b = ev.target && ev.target.closest ? ev.target.closest('.ver-anteriores-pub') : null;
    if (!b) { return; }
    ev.stopPropagation();
    if (b.nextElementSibling) { b.nextElementSibling.hidden = false; }
    b.remove();
  }, true);
  function pubVisibles(ids, pend) {
    if (ids.length <= 1) { return ids.map(function (id) { return bloquePub(id, true); }).join(''); }
    var ver = ids.filter(function (id, i) { return i === 0 || pend.indexOf(id) !== -1; });
    var resto = ids.filter(function (id) { return ver.indexOf(id) === -1; });
    return ver.map(function (id) { return bloquePub(id, true); }).join('')
      + (resto.length ? '<button type="button" class="ver-anteriores-pub">Ver '
        + (resto.length === 1 ? 'la anterior' : 'las ' + resto.length + ' anteriores') + ' ▾</button><div hidden>'
        + resto.map(function (id) { return bloquePub(id, true); }).join('') + '</div>' : '');
  }
  // Modal con el desglose de la publicidad (todas las rendiciones, la más nueva arriba).
  function abrirModalPublicidad(idSolo) {
    var ids = pubActivos();
    if (idSolo && PUB[idSolo]) { ids = [idSolo]; }
    if (!ids.length) { return; }
    var pend = pubPendientes();
    var tot = pend.reduce(function (t, id) { return t + (Number(PUB[id].monto) || 0); }, 0);
    var bg = document.createElement('div');
    bg.className = 'modal-bg';
    bg.innerHTML = '<div class="modal"><button type="button" class="modal-x" aria-label="Cerrar">✕</button><h3>📣 Publicidad</h3>'
      + '<p class="modal-sub">Alejandro paga los avisos de Google que traen clientes y a ti te toca una parte. '
      + (pend.length ? 'Pendiente por pagar: <b>' + clp(tot) + '</b>.' : 'Estás al día. ✓') + '</p>'
      + pubVisibles(ids, pend)
      + '<div class="modal-acciones"><button type="button" class="btn-modal cancelar">Cerrar</button></div></div>';
    document.body.appendChild(bg);
    function cerrar() { if (document.body.contains(bg)) { document.body.removeChild(bg); } }
    bg.addEventListener('click', function (ev) { if (ev.target === bg) { cerrar(); } });
    bg.querySelector('.cancelar').addEventListener('click', cerrar);
    bg.querySelector('.modal-x').addEventListener('click', cerrar);
    bg.querySelectorAll('.pub-ir').forEach(function (b) {
      b.addEventListener('click', function () {
        comDesel.delete('pub:' + b.getAttribute('data-id')); saveSel();
        comisionSucia = true; // cambió la selección: la pestaña se vuelve a armar al abrirla
        cerrar(); irAVista('comision');
      });
    });
  }

  // Modal con TODA la info del cliente/entrega (reusa el detalle de su card).
  // (15-nov) si la tarjeta no está puesta en la página (una completada que nadie abrió), se arma
  // aparte desde su HTML, pintada con su estado como si estuviera en la lista; si tampoco está en
  // memoria, el modal abre al tiro con «Cargando…» y se rellena cuando llega.
  function detalleDe(cw) {
    var d = cw && cw.querySelector('.detalle');
    return d ? d.innerHTML : '<p>Sin detalle disponible.</p>';
  }
  function verInfoEntrega(id) {
    var m = META[id] || {};
    // con red, una tarjeta guardada que ya no está al día se pide de nuevo (sin red sirve la guardada)
    var enLinea = !!(SUPA.url && FILA[id] && navigator.onLine !== false);
    var card = EN_DOM[id] || document.querySelector('.card-wrap[data-id="' + String(id).replace(/"/g, '\\"') + '"]')
      || ((!enLinea || tarjetaAlDia(id)) ? tarjetaSuelta(id) : null);
    var detalle = card ? detalleDe(card) : (enLinea ? '<p>Cargando…</p>' : '<p>Sin detalle disponible.</p>');
    if (!card && enLinea) {
      pedirTarjetas([id], 15000).then(function () {
        var dest = document.querySelector('.modal .info-clon[data-info-id="' + String(id).replace(/"/g, '\\"') + '"]');
        if (dest) { dest.innerHTML = detalleDe(tarjetaSuelta(id)); }
      });
    }
    var estLbl = (ESTADOS[estadoDe(id)] || ESTADOS['pendiente'])[0];
    var fOrig = m.fecha, fAct = fechaDe(id);
    var reag = (fAct && fOrig && fAct !== fOrig)
      ? '<div class="info-reag">⚠ Reagendada: de ' + fechaLarga(fOrig) + ' a ' + fechaLarga(fAct) + '</div>' : '';
    var bg = document.createElement('div');
    bg.className = 'modal-bg';
    bg.innerHTML = '<div class="modal"><button type="button" class="modal-x" aria-label="Cerrar">✕</button><h3>' + escapeHtml(m.cliente || 'Cliente') + '</h3>'
      + '<div class="modal-sub">Estado: ' + estLbl + ' · Entrega: ' + fechaLarga(fAct || fOrig) + '</div>'
      + reag
      + '<div class="info-clon" data-info-id="' + escapeHtml(id) + '">' + detalle + '</div>'
      + '<div class="modal-acciones"><button type="button" class="btn-modal cancelar">Cerrar</button></div></div>';
    document.body.appendChild(bg);
    bg.addEventListener('click', function (ev) { if (ev.target === bg) { document.body.removeChild(bg); } });
    bg.querySelector('.cancelar').addEventListener('click', function () { document.body.removeChild(bg); });
    bg.querySelector('.modal-x').addEventListener('click', function () { document.body.removeChild(bg); });
  }

  // Modal con la foto del comprobante de un pago (la sube Alejandro manual).
  function verTransferencia(key) {
    var url = COMPROB[key];
    var bg = document.createElement('div');
    bg.className = 'modal-bg';
    bg.innerHTML = '<div class="modal"><h3>Comprobante de transferencia</h3>'
      + '<div class="transf-cuerpo"></div>'
      + '<div class="modal-acciones"><button type="button" class="btn-modal cancelar">Cerrar</button></div></div>';
    var cuerpo = bg.querySelector('.transf-cuerpo');
    if (url) {
      var img = document.createElement('img');
      img.className = 'transf-img'; img.alt = 'comprobante'; img.src = url;
      var falta = document.createElement('div');
      falta.className = 'transf-falta'; falta.style.display = 'none';
      falta.textContent = 'Aún no subiste la foto de este pago (' + url + ').';
      img.addEventListener('error', function () { img.style.display = 'none'; falta.style.display = 'block'; });
      cuerpo.appendChild(img); cuerpo.appendChild(falta);
    } else {
      cuerpo.innerHTML = '<div class="transf-falta">Aún no hay comprobante para este pago. Súbelo manualmente.</div>';
    }
    document.body.appendChild(bg);
    bg.addEventListener('click', function (ev) { if (ev.target === bg) { document.body.removeChild(bg); } });
    bg.querySelector('.cancelar').addEventListener('click', function () { document.body.removeChild(bg); });
  }

  /* (15-nov) La pestaña Comisión lista TODAS las comisiones, también las ya pagadas (~165 tarjetas):
     rearmarla en cada toque de «Entregado» o «Cobrado» era lo que más demoraba la página. Ahora la
     cabecera se actualiza al tiro y la pestaña se arma solo si está a la vista; si no, queda marcada
     y se arma al abrirla. */
  function refrescarComision() {
    if (VISTA_ACTUAL === 'comision') { renderComision(); return; }
    comisionSucia = true;
    actualizarGanado();
  }
  function renderComision() {
    comisionSucia = false;
    actualizarGanado();
    var cont = document.getElementById('comision-panel');
    if (!cont) return;
    var ids = comisionables();
    var porPagar = ids.filter(function (id) { return !pagadaDe(id); });
    var pagadas = ids.filter(function (id) { return pagadaDe(id); });

    if (comDesel === null) { comDesel = new Set(loadSel() || []); }
    comPorPagar = porPagar; // por defecto todas marcadas, salvo las destildadas
    var pubPend = pubPendientes(), pubPag = pubActivos().filter(function (id) { return PUB[id].pagado; });
    pubPorPagar = pubPend.map(function (id) { return 'pub:' + id; });

    var deudaCom = porPagar.reduce(function (s, id) { return s + META[id].comision; }, 0);
    var deudaPub = pubPend.reduce(function (s, id) { return s + (Number(PUB[id].monto) || 0); }, 0);
    var deuda = deudaCom + deudaPub;
    var yaPagada = pagadas.reduce(function (s, id) { return s + META[id].comision; }, 0)
      + pubPag.reduce(function (s, id) { return s + (Number(PUB[id].monto) || 0); }, 0);

    // Tarjeta de un cobro de publicidad (misma silueta que la comisión: check, texto, monto).
    function cardPub(id, paid) {
      var pb = PUB[id] || {}, sid = 'pub:' + id;
      var check = paid
        ? '<span class="com-pagada-tag">✓ Pagada</span>'
        : '<input type="checkbox" class="com-check" data-id="' + escapeHtml(sid) + '"' + (comDesel.has(sid) ? '' : ' checked') + '>';
      var rev = paid ? '<button type="button" class="com-revocar" data-id="' + escapeHtml(sid) + '">Revocar</button>' : '';
      var mini = (pb.miniatura || pb.imagen) ? '<img class="pub-mini" alt="" src="' + escapeHtml(pb.miniatura || pb.imagen) + '">' : '';
      return '<div class="com-card pub-card' + (paid ? ' com-pagada' : '') + '">'
        + '<div class="com-top">' + check + mini
        + '<div class="com-main"><div class="com-cli">📣 Publicidad · ' + escapeHtml(pb.campana || '') + '</div>'
        + '<div class="com-dir">' + escapeHtml(pubPeriodoCorto(pb)) + ' · ' + (Number(pb.fraccion) === 0.5 ? 'la mitad de ' : escapeHtml(pubPorc(pb)) + ' de ') + clp(pb.gasto_total) + '</div></div>'
        + '<div class="com-monto">' + clp(pb.monto) + '</div>' + rev + '</div>'
        + '<div class="com-acciones"><button type="button" class="com-info pub-info" data-id="' + escapeHtml(id) + '">🧾 Ver el desglose</button></div>'
        + '</div>';
    }

    // (19-nov) la comuna (antes iba `m.direccion`, que META no trae, y quedaba «📍  · fecha»)
    function comunaCom(id) { var c = (GEO[id] || {}).comuna || ''; return (c && c !== 'Sin comuna') ? c + ' · ' : ''; }
    function card(id, paid) {
      var m = META[id];
      var check = paid
        ? '<span class="com-pagada-tag">✓ Pagada</span>'
        : '<input type="checkbox" class="com-check" data-id="' + escapeHtml(id) + '"' + (comDesel.has(id) ? '' : ' checked') + '>';
      var rev = paid ? '<button type="button" class="com-revocar" data-id="' + escapeHtml(id) + '">Revocar</button>' : '';
      // (15-nov) el logo sale de un solo <symbol> de la página: antes cada tarjeta repetía 1,4 KB de dibujo
      var wa = m.tel ? '<button type="button" class="com-wa" data-id="' + escapeHtml(id) + '"><svg class="ico-wa" viewBox="0 0 175.216 175.552" width="17" height="17" aria-hidden="true"><use href="#ico-wa-sym"></use></svg> Revisar en WhatsApp</button>' : '';
      return '<div class="com-card' + (paid ? ' com-pagada' : '') + '">'
        + '<div class="com-top">' + check
        + '<div class="com-main"><div class="com-cli">' + escapeHtml(m.cliente) + '</div>'
        + '<div class="com-dir">📍 ' + escapeHtml(comunaCom(id)) + fechaLarga(fechaDe(id)) + '</div>'
        + (pctTxt(id) ? '<div class="com-dir">' + chipPct(id) + '</div>' : '') + '</div>'
        + '<div class="com-monto">' + clp(m.comision) + (m.pct ? '<small class="com-pct">al ' + m.pct + '%</small>' : '') + '</div>' + rev + '</div>'
        + '<div class="com-acciones">' + wa
        + '<button type="button" class="com-info" data-id="' + escapeHtml(id) + '">📋 Ver toda la info</button></div>'
        + '</div>';
    }

    var deudaTxt = (pubPend.length && porPagar.length) ? 'Te deben (comisiones + publicidad)'
      : (pubPend.length ? 'Te deben (publicidad)' : 'Te deben (cobradas sin pagar)');
    var html = '<div class="cp-head"><span class="cp-titulo">💰 Comisión a pagar</span></div>'
      + '<div class="com-deuda"><span>' + deudaTxt + '</span><b>' + clp(deuda) + '</b></div>';
    if (pubPend.length) {
      html += '<div class="com-sec-tit">📣 Publicidad · pendiente por pagar</div>'
        + pubPend.map(function (id) { return cardPub(id, false); }).join('');
    }
    if (porPagar.length) {
      html += '<div class="com-sec-tit">' + (pubPend.length ? 'Comisiones · selecciona las que vas a pagar' : 'Selecciona las que vas a pagar') + '</div>'
        + porPagar.map(function (id) { return card(id, false); }).join('');
    } else if (!pubPend.length) {
      html += '<p class="cp-vacio">No hay comisiones pendientes de pago. 🎉</p>';
    }
    if (pagadas.length || pubPag.length) {
      // Agrupar por momento de pago: cada grupo es un "Pago N" con su comprobante.
      // La publicidad pagada entra al grupo de su pagada_at (mismo pago, misma foto).
      var grupos = {};
      pagadas.forEach(function (id) {
        var k = pagadaAtDe(id) || 'sin-fecha';
        (grupos[k] = grupos[k] || []).push(id);
      });
      pubPag.forEach(function (id) {
        var k = PUB[id].pagada_at || 'sin-fecha';
        (grupos[k] = grupos[k] || []).push('pub:' + id);
      });
      var claves = Object.keys(grupos).sort();
      html += '<div class="com-sec-tit">Mis pagos recibidos · ' + clp(yaPagada) + '</div>';
      // (11-dic-2026) el pago más nuevo arriba y a la vista. Los anteriores, detrás de un botón (serán cientos)
      var nPagos = claves.length;
      claves.slice().reverse().forEach(function (k, j) {
        var i = nPagos - 1 - j;
        if (j === 1) {
          html += '<button type="button" class="ver-anteriores-pub">Ver '
            + (nPagos - 1 === 1 ? 'el pago anterior' : 'los ' + (nPagos - 1) + ' pagos anteriores') + ' ▾</button><div hidden>';
        }
        var idsg = grupos[k];
        var tot = idsg.reduce(function (s, id) { return s + montoSel(id); }, 0);
        var fechaTxt = (k === 'sin-fecha') ? 'sin fecha' : fechaLarga(k.split('T')[0]);
        html += '<div class="pago-grupo"><div class="pago-head">'
          + '<span class="pago-tit">Pago ' + (i + 1) + ' · ' + fechaTxt + '</span>'
          + '<span class="pago-tot">' + clp(tot) + '</span></div>'
          + '<button type="button" class="com-ver-transf" data-key="' + escapeHtml(k) + '">📷 Ver transferencia</button>'
          + idsg.map(function (id) { return esPub(id) ? cardPub(pubIdDe(id), true) : card(id, true); }).join('')
          + '</div>';
      });
      if (nPagos > 1) { html += '</div>'; }
    }
    cont.innerHTML = html;
    wireComision(cont);
    updateBarra();
  }
  /* (15-nov) los botones de la pestaña Comisión van por delegación: UN escuchador en el panel en vez
     de ~500 que se volvían a enganchar cada vez que se armaba. Mismas acciones que antes. */
  function wireComision(cont) {
    if (cont.__wired) { return; }
    cont.__wired = true;
    cont.addEventListener('change', function (ev) {
      var ch = ev.target && ev.target.closest ? ev.target.closest('.com-check') : null;
      if (!ch || !cont.contains(ch)) { return; }
      var id = ch.getAttribute('data-id');
      if (ch.checked) comDesel.delete(id); else comDesel.add(id);
      saveSel(); updateBarra();
    });
    cont.addEventListener('click', function (ev) {
      var b = ev.target && ev.target.closest ? ev.target.closest('button') : null;
      if (!b || !cont.contains(b)) { return; }
      if (b.classList.contains('com-revocar')) {
        var rid = b.getAttribute('data-id');
        if (esPub(rid)) {
          if (confirm('¿Revocar el pago de esta publicidad? Volverá a quedar como pendiente.')) {
            upsertPub(pubIdDe(rid), { pagado: false, pagada_at: null });
          }
          return;
        }
        if (confirm('¿Revocar el pago de esta comisión? Volverá a quedar como pendiente.')) {
          upsert(rid, { comision_pagada: false, pagada_at: null });
        }
        return;
      }
      if (b.classList.contains('com-wa')) {
        var tel = (META[b.getAttribute('data-id')] || {}).tel;
        if (tel) { window.location.href = 'whatsapp://send?phone=' + tel; }
        return;
      }
      if (b.classList.contains('pub-info')) { abrirModalPublicidad(b.getAttribute('data-id')); return; }
      if (b.classList.contains('com-info')) { verInfoEntrega(b.getAttribute('data-id')); return; }
      if (b.classList.contains('com-ver-transf')) { verTransferencia(b.getAttribute('data-key')); }
    });
  }

  function seleccionTotal() {
    return seleccionadas().reduce(function (t, id) { return t + montoSel(id); }, 0);
  }
  function updateBarra() {
    var barra = document.getElementById('barra-pagar');
    if (!barra) return;
    var n = seleccionadas().length;
    var total = seleccionTotal();
    var btn = barra.querySelector('.btn-pagar');
    btn.disabled = (n === 0);
    btn.textContent = n ? ('Pagar ' + clp(total) + ' · ' + n + ' selec.') : 'Selecciona comisiones';
    barra.hidden = false;
  }

  function abrirModalPago() {
    if (comDesel === null) return;
    var seleccion = seleccionadas();
    if (!seleccion.length) return;
    var total = seleccionTotal();
    var detalle = seleccion.map(function (id) { return '<div class="bank-row"><span>' + escapeHtml(labelSel(id)) + '</span><b>' + clp(montoSel(id)) + '</b></div>'; }).join('');
    var hayPub = seleccion.some(esPub), hayCom = seleccion.some(function (id) { return !esPub(id); });
    var titulo = hayPub && hayCom ? 'Pagar comisión y publicidad' : (hayPub ? 'Pagar publicidad' : 'Pagar comisión');
    var bg = document.createElement('div');
    bg.className = 'modal-bg';
    bg.innerHTML =
      '<div class="modal"><h3>' + titulo + '</h3>'
      + '<p class="modal-sub">Transfiere el total y mándame el comprobante por WhatsApp. Queda registrada la hora del pago.</p>'
      + '<div class="bank">' + detalle + '<div class="bank-row bank-total"><span>Total</span><b>' + clp(total) + '</b></div></div>'
      + '<div class="bank"><div class="bank-row"><span>Titular</span><b>' + escapeHtml(BANCO.titular || '') + '</b></div>'
      + '<div class="bank-row"><span>Banco</span><b>' + escapeHtml(BANCO.banco || '') + '</b></div>'
      + '<div class="bank-row"><span>Cuenta RUT</span><b>' + escapeHtml(BANCO.cuenta || '') + '</b></div>'
      + (BANCO.email ? '<div class="bank-row"><span>Email</span><b>' + escapeHtml(BANCO.email) + '</b></div>' : '') + '</div>'
      + '<label class="file-comp">📎 Adjuntar comprobante (opcional)<input type="file" accept="image/*" class="comp-input"></label>'
      + '<img class="comp-preview" alt="comprobante">'
      + '<div class="modal-acciones"><button type="button" class="btn-modal cancelar">Cancelar</button>'
      + '<button type="button" class="btn-modal primary confirmar">Marcar pagadas y abrir WhatsApp</button></div></div>';
    document.body.appendChild(bg);
    bg.addEventListener('click', function (ev) { if (ev.target === bg) document.body.removeChild(bg); });
    bg.querySelector('.cancelar').addEventListener('click', function () { document.body.removeChild(bg); });
    var fileInput = bg.querySelector('.comp-input');
    var preview = bg.querySelector('.comp-preview');
    fileInput.addEventListener('change', function () {
      var f = fileInput.files && fileInput.files[0];
      if (f) { preview.src = URL.createObjectURL(f); preview.style.display = 'block'; }
    });
    bg.querySelector('.confirmar').addEventListener('click', function () {
      var btn = bg.querySelector('.confirmar');
      btn.disabled = true; btn.textContent = 'Guardando…';
      var ahora = new Date().toISOString();
      Promise.all(seleccion.map(function (id) {
          return esPub(id) ? upsertPub(pubIdDe(id), { pagado: true, pagada_at: ahora })
                           : upsert(id, { comision_pagada: true, pagada_at: ahora });
        }))
        .then(function (oks) {
          // Si algún guardado falló, revertir el optimismo y NO dar por pagado.
          var fallo = false;
          oks.forEach(function (ok, i) {
            if (ok) { return; }
            fallo = true; var id = seleccion[i];
            if (esPub(id)) { var pb = PUB[pubIdDe(id)]; if (pb) { pb.pagado = false; pb.pagada_at = null; } }
            else if (estado[id]) { estado[id].comision_pagada = false; estado[id].pagada_at = null; }
          });
          if (fallo) {
            renderHeaderPub(); refrescarComision();
            btn.disabled = false; btn.textContent = 'Marcar pagadas y abrir WhatsApp';
            alert('No se pudo registrar el pago (sin conexión). Reintenta cuando tengas señal.');
            return;
          }
          var lineas = seleccion.map(function (id) { return '• ' + labelSel(id) + ': ' + clp(montoSel(id)); });
          var texto = 'Hola Alejandro, te transfiero ' + (hayPub && hayCom ? 'la comisión y la publicidad' : (hayPub ? 'mi parte de la publicidad' : 'la comisión')) + ':\n' + lineas.join('\n')
            + '\nTotal: ' + clp(total) + '\nFecha: ' + new Date().toLocaleString('es-CL')
            + '\n(Te envío el comprobante de la transferencia.)';
          if (document.body.contains(bg)) document.body.removeChild(bg);
          if (WA) { window.location.href = 'whatsapp://send?phone=' + WA + '&text=' + encodeURIComponent(texto); }
        });
    });
  }

  // ---- Contenido de entregas desde Supabase (tabla `entrega`) ----
  // El contenido (cliente, monto, etc.) también vive en Supabase: la tarjeta ya
  // viene renderizada en `card_html` (misma función Python que hornea el listado).
  // La página pide ese HTML y lo inyecta, ordenado por `informado_at` DESC (la más
  // reciente informada arriba). Si el fetch falla o viene vacío, quedan las
  // horneadas de respaldo (free tier: Supabase se pausa por inactividad).

  // Puertos JS de las funciones puras del generador, para recomputar el META
  // (comisión, progreso, ganado) desde el `data` crudo de cada fila.
  function soloDigitosJS(t) {
    var d = String(t == null ? '' : t).replace(/\D/g, '');
    if (d.indexOf('56') === 0) { return d; }
    if (d.charAt(0) === '9' && d.length === 9) { return '56' + d; }
    return d;
  }
  // MISMA REGLA QUE contacto_cobro() EN PYTHON (R1): quien compra va en el respaldo con la
  // etiqueta «(compra …)»; si trae número, el cobro es suyo. Sin eso, {nombre:'', tel:''}.
  function contactoCobroJS(e) {
    var m = /^(.*?)\s*\((compra[^)]*)\)\s*$/i.exec(String(e.contacto_respaldo || '').trim());
    var tel = m ? soloDigitosJS(e.telefono_respaldo || '') : '';
    return (m && tel) ? { nombre: m[1].trim(), tel: tel } : { nombre: '', tel: '' };
  }
  function banosDeJS(e) {
    var c = e.cantidad;
    if (typeof c === 'number' && c > 0) { return c; }
    var m = /(\d+)\s*ba[ñn]o/i.exec(e.servicio || '');
    return m ? parseInt(m[1], 10) : 1;
  }
  function metaDeData(e) {
    e = e || {};
    var pago = e.pago || {};
    var monto = (pago.monto != null) ? pago.monto : null;
    var esServ = (e.comision === false);
    var lleva = !!((e.factura || {}).requiere);
    var neto = (monto == null) ? 0 : Math.round(lleva ? (monto / 1.19) : monto);
    // (5-oct) ¿el monto trae IVA? MISMA regla que cuenta_cobro() en Python: `pago.con_factura`
    // del conector y, en una entrega de antes, `factura.requiere`; null = la entrega no lo dice
    var cf = pago.con_factura;
    var conIva = (cf === true || cf === false) ? cf : (lleva ? true : null);
    var comisiona = !esServ && (monto != null);
    // MISMA REGLA QUE comision_de() EN PYTHON: `comision` acepta un monto fijo cuando el
    // trato se cerró en una cifra conversada. Esta función recalcula la comisión con los
    // datos VIVOS de Supabase y pisa lo horneado, así que si no conoce la regla, un monto
    // fijo vuelve al 20% en cuanto el panel refresca (pasó con American Container: la
    // ficha decía $874.000 y el panel mostraba $1.520.000).
    var fija = (typeof e.comision === 'number') ? e.comision : null;
    // (19-nov-2026) `comision_pct`: un porcentaje propio para ESA entrega (un cliente de Peñaflor
    // quedó al 10%). Mismo campo y misma regla que comision_de() en Python y que destapes.
    var pct = (typeof e.comision_pct === 'number' && e.comision_pct > 0 && e.comision_pct <= 100) ? e.comision_pct : null;
    var comision = !comisiona ? 0
      : (fija != null ? Math.round(fija) : Math.round(neto * (pct != null ? pct / 100 : 0.20)));
    return {
      id: e.id || '', cliente: e.cliente || '—', fecha: e.fecha || '',
      neto: neto, comision: comision, comisiona: comisiona,
      estado: e.estado || 'pendiente',
      comision_pagada: !!e.comision_pagada, pagada_at: e.pagada_at || null,
      tel: soloDigitosJS(e.telefono || ''),
      tel_cobro: contactoCobroJS(e).tel, nombre_cobro: contactoCobroJS(e).nombre,
      banos: banosDeJS(e),
      tipo: esServ ? 'limpieza' : 'bano', es_servicio: esServ,
      monto: monto || 0, con_iva: conIva,
      // el porcentaje SOLO cuando se sale del 20% de siempre: con eso se marca la tarjeta y el pago
      pct: (comisiona && fija == null && pct != null && pct !== 20) ? pct : null,
      // (10-dic-2026) `comision_nota`: aviso propio cuando la comisión se sale de lo común (p-1227,
      // Alejandro: «solo la comisión por los baños sin la limpieza... para que sepa que es menos
      // comisión»). Reemplaza la etiqueta del porcentaje y sale en los mismos lugares.
      nota_com: (comisiona && typeof e.comision_nota === 'string') ? e.comision_nota.trim().slice(0, 140) : ''
    };
  }
  // Geo en VIVO (puerto JS de derivar_geo + maps_query del generador): deduce
  // comuna/zona/punto desde el `data` crudo de Supabase. Sin esto, una entrega
  // informada DESPUÉS de hornear el HTML no está en APP.geo y el "Reparto de hoy"
  // la mostraba como "Sin comuna" (y desactualizada).
  var CGEO = APP.comunas_geo || {};   // comuna normalizada -> {label, lat, lng, zona}
  var CGEO_ORD = Object.keys(CGEO).sort(function (a, b) { return b.length - a.length; });
  var COORD_RE_JS = /@?(-?\d{1,2}\.\d{3,}),\s*(-?\d{1,3}\.\d{3,})/;
  function normTxtJS(s) {
    return String(s || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '');
  }
  function matchComunaJS(t) {
    for (var i = 0; i < CGEO_ORD.length; i++) { if (t.indexOf(CGEO_ORD[i]) !== -1) { return CGEO_ORD[i]; } }
    return '';
  }
  function mapsQueryJS(e) {
    var coords = String(e.coordenadas || '').trim();
    if (coords) { return coords; }
    var d = String(e.direccion || '');
    ['http', 'Waze', 'Ubicación', 'ubicación'].forEach(function (marca) {
      var i = d.indexOf(marca); if (i !== -1) { d = d.slice(0, i); }
    });
    d = d.replace(/\([^)]*\)/g, ' ').replace(/[()]/g, ' ');
    if (d.indexOf('—') !== -1) {
      var partes = d.split('—'); var der = partes.slice(1).join('—');
      if (der.indexOf(',') !== -1 || /\d/.test(der)) { d = der; }
    }
    return d.replace(/\s+/g, ' ').replace(/\s+,/g, ',').replace(/^[\s.,;—-]+|[\s.,;—-]+$/g, '');
  }
  function geoDeData(e) {
    e = e || {};
    var dirN = normTxtJS(e.direccion);
    var key = '';
    if (e.comuna) { key = matchComunaJS(normTxtJS(e.comuna)); } // campo explícito primero
    if (!key) {
      // Igual que en Python: segmentos finales antes de "Región Metropolitana".
      var cabeza = dirN.split('region metropolitana')[0];
      var segs = cabeza.split(',').map(function (s) { return s.trim(); }).filter(Boolean).slice(-3).reverse();
      for (var i = 0; i < segs.length && !key; i++) { key = matchComunaJS(segs[i]); }
      if (!key) { key = matchComunaJS(dirN); }
    }
    var c = key ? CGEO[key] : null;
    var lat = null, lng = null, aprox = true;
    var m = COORD_RE_JS.exec(String(e.coordenadas || '')) || COORD_RE_JS.exec(String(e.direccion || ''));
    if (m) { lat = parseFloat(m[1]); lng = parseFloat(m[2]); aprox = false; }
    else if (c) { lat = c.lat; lng = c.lng; }
    return { comuna: c ? c.label : 'Sin comuna', zona: c ? c.zona : 'otra', lat: lat, lng: lng,
             aprox: aprox, cliente: e.cliente || '', mapsq: mapsQueryJS(e) };
  }

  // "✨ Nuevo": destaca lo que ESTE dispositivo no había visto (memoria en
  // localStorage, por persona: no choca con otros que miren el panel a la vez).
  var VISTAS_KEY = 'entregas_vistas_v1';
  // (15-nov) calcula cuáles son nuevas (NUEVAS) sin tocar la página: la marca se le pone a cada
  // tarjeta cuando se inyecta, también a las completadas que llegan después.
  function marcarNuevas(rows) {
    var prev = null;
    try { prev = JSON.parse(localStorage.getItem(VISTAS_KEY) || 'null'); } catch (e) { prev = null; }
    var conocidas = {};
    (Array.isArray(prev) ? prev : []).forEach(function (id) { conocidas[id] = 1; });
    var todas = [];
    NUEVAS = {};
    rows.forEach(function (row) {
      var id = idDeFila(row);
      if (!id) { return; }
      todas.push(id);
      // Primera visita (sin memoria previa): no marcar nada, solo aprender lo actual.
      if (Array.isArray(prev) && !conocidas[id]) { NUEVAS[id] = true; }
    });
    try { localStorage.setItem(VISTAS_KEY, JSON.stringify(todas)); } catch (e) { /* modo privado: sin memoria */ }
  }

  function idDeFila(row) { return ((row && row.data) || {}).id || (row && row.id) || ''; }

  // Los DATOS de las entregas (sin tocar la página): META, GEO y la marca ✨ Nuevo.
  function aplicarEntregas(rows) {
    // META y GEO desde el `data` crudo → comisión, progreso, ganado y el
    // "Reparto de hoy" se recomputan solos aunque el HTML horneado esté viejo.
    // El geo horneado queda solo de respaldo si la deducción en vivo no da comuna.
    var nuevo = {}, geoNuevo = {}, fila = {}, col = {};
    rows.forEach(function (row) {
      var e = (row && row.data) || {};
      var id = idDeFila(row);
      if (!id) { return; }
      if (row.id) { col[row.id] = id; }
      nuevo[id] = metaDeData(e);
      var g = geoDeData(e);
      var baked = (APP.geo || {})[id];
      geoNuevo[id] = (g.comuna === 'Sin comuna' && baked && baked.comuna && baked.comuna !== 'Sin comuna') ? baked : g;
      fila[id] = row;
      // una fila completa (caché de la versión anterior) ya trae su tarjeta
      if (row.card_html) { TARJ[id] = { u: row.updated_at || '', h: row.card_html }; }
    });
    META = nuevo;
    GEO = geoNuevo;
    FILA = fila;
    COL_A_ID = col;
    ROWS = rows;
    marcarNuevas(rows);
  }
  // Las tarjetas que cambiaron desde la última visita (pedidas desde el <head>): son las más nuevas.
  function aplicarDelta(filas) {
    (filas || []).forEach(function (r) {
      if (!r || !r.card_html) { return; }
      TARJ[COL_A_ID[r.id] || r.id] = { u: r.updated_at || '', h: r.card_html };
    });
  }

  // Qué tarjetas van en la lista de siempre (pendientes) y cuáles son las completadas.
  function enLista(id) { return !eliminadoDe(id) && estadoDe(id) !== 'cobrado'; }
  function completadaDe(id) { return !eliminadoDe(id) && estadoDe(id) === 'cobrado'; }
  function idsDe(pred) {
    var vistos = {}, out = [];
    ROWS.forEach(function (row) {
      var id = idDeFila(row);
      if (!id || vistos[id] || !FILA[id]) { return; }
      vistos[id] = 1;
      if (pred(id)) { out.push(id); }
    });
    return out;
  }
  function contarCompletadas() {
    var n = 0;
    Object.keys(META).forEach(function (id) {
      if (!completadaDe(id)) { return; }
      var cw = EN_DOM[id];
      if (cw && (cw.classList.contains('celebrando') || cw.classList.contains('saliendo'))) { return; } // animándose
      n++;
    });
    return n;
  }
  // ¿La tarjeta guardada es la de la versión vigente de la entrega? (updated_at la cambia el trigger
  // entrega_touch de Supabase en cada cambio de la fila)
  function tarjetaAlDia(id) {
    var t = TARJ[id], f = FILA[id];
    return !!(t && typeof t.h === 'string' && f && (t.u || '') === (f.updated_at || ''));
  }
  // Trae de Supabase las tarjetas que faltan o cambiaron, de a 40 por consulta (la URL no crece sin
  // límite). Devuelve true si quedaron todas disponibles.
  // `ms`: cuánto esperar (lo que se pide al tocar un botón espera 15 s, no 30)
  function pedirTarjetas(ids, ms) {
    var faltan = ids.filter(function (id) { return !tarjetaAlDia(id); });
    if (!faltan.length) { return Promise.resolve(true); }
    if (!SUPA.url || !SUPA.key) { return Promise.resolve(false); }
    var deCol = {}, cols = faltan.map(function (id) { var c = (FILA[id] && FILA[id].id) || id; deCol[c] = id; return c; });
    var tandas = [];
    for (var i = 0; i < cols.length; i += 40) { tandas.push(cols.slice(i, i + 40)); }
    return Promise.all(tandas.map(function (t) {
      var lista = t.map(function (c) { return '"' + String(c).replace(/\\/g, '\\\\').replace(/"/g, '\\"') + '"'; }).join(',');
      return leer('/rest/v1/entrega?select=id,updated_at,card_html&id=in.(' + encodeURIComponent(lista) + ')', ms);
    })).then(function (res) {
      var ok = true;
      res.forEach(function (filas) {
        if (!filas) { ok = false; return; }
        filas.forEach(function (r) {
          var id = deCol[r.id] || COL_A_ID[r.id] || r.id;
          // una fila sin tarjeta armada queda anotada como vacía (no se muestra, como antes) y no se
          // cuenta como falla de red
          if (r) { TARJ[id] = { u: r.updated_at || '', h: r.card_html || '' }; }
        });
      });
      return ok && faltan.every(function (id) { return !!(TARJ[id] && typeof TARJ[id].h === 'string'); });
    });
  }
  // Pone en la página las tarjetas de esos ids que aún no están (en su día, con su marca de
  // informado y de ✨ Nuevo, con sus botones enganchados). Devuelve las recién puestas.
  function inyectar(ids) {
    var cont = document.querySelector('.vista[data-vista="entregas"]');
    if (!cont) { return []; }
    var tpl = document.createElement('template'), puestas = [];
    ids.forEach(function (id) {
      if (EN_DOM[id] || !TARJ[id] || !TARJ[id].h) { return; }
      tpl.innerHTML = String(TARJ[id].h).trim();
      var cw = tpl.content.firstElementChild;
      if (!cw) { return; }
      var row = FILA[id] || {};
      // data-informado: sella cuándo se informó, para ordenar por eso en JS.
      if (row.informado_at) { cw.setAttribute('data-informado', row.informado_at); }
      if (NUEVAS[id]) { cw.classList.add('card-nueva'); }
      getOrCreateSection(cont, cw.getAttribute('data-fecha') || (row.fecha || '')).appendChild(cw);
      EN_DOM[id] = cw;
      puestas.push(cw);
    });
    puestas.forEach(wireCard);
    return puestas;
  }
  // Una tarjeta armada aparte (no se pone en la página), pintada con su estado: para el modal
  // «Ver toda la info» de una completada que no está en la lista.
  function tarjetaSuelta(id) {
    var t = TARJ[id];
    if (!t || !t.h) { return null; }
    var tpl = document.createElement('template');
    tpl.innerHTML = String(t.h).trim();
    var cw = tpl.content && tpl.content.firstElementChild;
    if (!cw) { return null; }
    pintarCard(cw);
    return cw;
  }
  // «Ver completadas»: trae (una vez por visita) las tarjetas de las cobradas y las pone en la página.
  // De a poco: primero las más recientes (las que se ven arriba en ese modo) y el resto detrás, en
  // tandas, para que la lista aparezca al tiro aunque sean cientos.
  var TANDA_COMP = 24, genComp = 0;
  function completadasListas() { return idsDe(completadaDe).every(function (id) { return !!EN_DOM[id]; }); }
  function completadasRecientes() {
    return idsDe(completadaDe).sort(function (a, b) { return (fechaDe(b) || '').localeCompare(fechaDe(a) || ''); });
  }
  function ordenCompletadas() { return completadasRecientes().filter(function (id) { return !EN_DOM[id]; }); }
  function ponerCompletadas(ids) {
    var puestas = inyectar(ids);
    puestas.forEach(pintarCard);
    if (puestas.length) {
      // a su día, con la barra de su día y visibles u ocultas según el modo
      reubicarCards(); actualizarProgreso(); aplicarAnteriores();
    }
  }
  // la primera tanda (lo que se ve arriba); devuelve true si llegó
  function cargarCompletadas() {
    var primeras = ordenCompletadas().slice(0, TANDA_COMP);
    var habiaQuePedir = primeras.some(function (id) { return !tarjetaAlDia(id); });
    return pedirTarjetas(primeras, 15000).then(function (ok) {
      ponerCompletadas(primeras);
      if (habiaQuePedir && ok && ROWS.length) { setTimeout(guardarTarjetas, 600); } // para la próxima visita
      return ok || primeras.every(function (id) { return !!EN_DOM[id]; });
    });
  }
  // el resto, detrás (se corta si se vuelve a la lista)
  function seguirCompletadas() {
    var gen = ++genComp;
    var resto = ordenCompletadas();
    if (!resto.length) { return; }
    pedirTarjetas(resto, 15000).then(function (ok) {
      var i = 0;
      var tanda = function () {
        if (gen !== genComp || !modoCompletadas) { return; }
        try { ponerCompletadas(resto.slice(i, i + TANDA_COMP)); } catch (e) { console.warn('Tanda de completadas con error:', e); }
        i += TANDA_COMP;
        if (i < resto.length) { setTimeout(tanda, 40); return; }
        if (!ok && !completadasListas()) {
          var p = document.getElementById('estado-online');
          if (p) { p.hidden = false; p.textContent = '⚠ Sin conexión: no se pudieron cargar todas las completadas. Reintenta.'; }
        }
      };
      setTimeout(tanda, 0);
    });
  }
  function sacarCompletadas() {
    Object.keys(EN_DOM).forEach(function (id) {
      var cw = EN_DOM[id];
      if (!completadaDe(id)) { return; }
      if (cw.classList.contains('celebrando') || cw.classList.contains('saliendo') || cw.classList.contains('con-confirm')) { return; }
      if (cw.parentNode) { cw.parentNode.removeChild(cw); }
      delete EN_DOM[id];
    });
  }
  // Lo que se guarda en el teléfono para abrir sin señal: sale después de pintar, cuando el
  // celular está libre (escribir ~300 KB en el almacenamiento demora en un teléfono lento).
  function guardarCaches(vivo, completa) {
    var tarea = function () {
      if (vivo.estado) { cacheSet(CACHE_EST, vivo.estado); }
      if (vivo.lite) {
        cacheSet(CACHE_LITE, vivo.lite);
        // la caché v1 (todo, ~1,7 MB) ya no hace falta, pero solo se borra si esta carga trajo TODAS
        // las tarjetas de la lista (si no, es el único respaldo de las que faltaron)
        if (completa) { cacheDel(CACHE_ENT); }
      }
      if (vivo.pub) { cacheSet(CACHE_PUB, vivo.pub); }
      if (vivo.lite) {
        guardarTarjetas();
        // la marca: la fila más reciente que se vio en esta carga (lo que cambie después lo trae el delta)
        var max = '', maxT = -Infinity;
        vivo.lite.forEach(function (r) { var x = Date.parse((r && r.updated_at) || ''); if (x > maxT) { maxT = x; max = r.updated_at; } });
        if (max) { try { localStorage.setItem(CACHE_DESDE, max); } catch (e) { /* sin espacio */ } }
      }
    };
    if (typeof requestIdleCallback === 'function') { requestIdleCallback(tarea, { timeout: 4000 }); }
    else { setTimeout(tarea, 1200); }
  }
  // Las tarjetas que se guardan en el teléfono: las de la lista y la primera tanda de completadas
  // (las más recientes, si ya se trajeron alguna vez): así «Ver completadas» abre al tiro la próxima vez.
  function guardarTarjetas() {
    var t = {};
    idsDe(enLista).forEach(function (id) { if (TARJ[id] && TARJ[id].h) { t[id] = TARJ[id]; } });
    completadasRecientes().slice(0, TANDA_COMP).forEach(function (id) { if (TARJ[id] && TARJ[id].h) { t[id] = TARJ[id]; } });
    cacheSet(CACHE_TARJ, t);
  }
  // Si faltan tarjetas (sin red o se cortó en el paso 2) y este teléfono todavía tiene la caché v1 de
  // la versión anterior (con todas armadas), se completan desde ahí: mejor una tarjeta guardada que
  // ninguna. Quedan marcadas como no al día (u vacío), así que con red se vuelven a pedir.
  function completarDesdeV1(ids) {
    var falta = ids.filter(function (id) { return !TARJ[id] || !TARJ[id].h; });
    if (!falta.length) { return; }
    var v1 = cacheGet(CACHE_ENT);
    if (!Array.isArray(v1)) { return; }
    var porId = {};
    v1.forEach(function (r) { var i = idDeFila(r); if (i && r && r.card_html) { porId[i] = r.card_html; } });
    falta.forEach(function (id) { if (porId[id]) { TARJ[id] = { u: '', h: porId[id] }; } });
  }
  function cargarCacheTarjetas() {
    var t = cacheGet(CACHE_TARJ);
    if (t && typeof t === 'object') {
      Object.keys(t).forEach(function (id) { if (t[id] && t[id].h && !TARJ[id]) { TARJ[id] = t[id]; } });
    }
  }

  // El ancla del link de WhatsApp: #8582 (cola del id) o el id completo. Corre DESPUÉS
  // del render (las cards vienen de Supabase); expande el día si estaba colapsado,
  // centra la tarjeta y la hace pulsar unos segundos.
  // ====================== MAPA DEL DÍA (30-nov-2026, pedido de Alejandro) ======================
  /* «Un botón de mapa junto al encabezado del día, que abra a pantalla completa un mapa con los puntos donde deben ir
     los baños y que se vaya actualizando solo con los pedidos. Cada punto se toca y muestra la cantidad de baños y lo
     que hay que entregar». Por ahora SOLO MAÑANA (MD_DIAS), para probarlo antes de ponerlo en todos los días.
     - Sale de los MISMOS datos de la lista (META, estado y la tarjeta ya armada): lo que dice el mapa es lo que dice la
       tarjeta. Mientras está abierto trae de la base las entregas de ese día cada minuto (dos o tres lecturas chicas):
       una entrega nueva o un cambio hecho en otro teléfono aparece solo, sin recargar la página.
     - El punto: detrás del portero (equipo.destaperapido.cl) se le pide el MISMO punto que usa el mapa de la oficina
       (api/geo: lo que marcó el GPS al entregar, el pin del cliente, la tabla postventa_geo o, si falta,
       OpenStreetMap). Si no, el exacto de la ficha (coordenadas o el pin del link de Maps del cliente). Si no hay nada
       mejor, el centro de su comuna, con borde punteado y «Ubicación aproximada».
     - Leaflet y OpenStreetMap, los mismos de la app del equipo, se cargan solo al abrir el mapa (con su huella de
       integridad). Sin señal, la lista de abajo con Llegar y Llamar funciona igual. */
  var MD_DIAS = function () { return [mdDiaMas(1)]; };   // los días con botón de mapa (por ahora, mañana)
  var MD = { dia: '', abierto: false, items: [], orden: [], fresco: null, trayendo: false, sinSenal: false, puntos: {},
             pedidos: {}, ubicando: false, sel: '', L: null, mapa: null, capa: null, marcas: {}, yo: null, libre: true,
             firma: '', timer: null, hist: false, despues: null, volverA: null, cargaL: null, listo: true };
  var MD_LEAFLET = 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/';
  var MD_SRI = { js: 'sha512-puJW3E/qXDqYp9IfhAI54BJEaWIfloJ7JWs7OeD5i6ruC9JZL1gERT1wjtwXFlh7CjE7ZJ+/vcRZRkIYIb6p4g==',
                 css: 'sha512-h9FcoyWjHcOcmEVkxOfTLnmZFWIH0iZhZT1H2TbOq55xssQGEJHEaIm+PgoUaZbRvQTNTluNOEfb1ZRy6D3BOw==' };
  // detrás del portero la base es «/<clave>/supa» y la API del equipo «/<clave>/api/». En GitHub no hay API.
  var MD_API = (function () { var m = /^\/([a-z0-9]{14})\/supa$/.exec(String(SUPA.url || '')); return m ? '/' + m[1] + '/api/' : ''; })();
  var MD_COLOR = { 'pendiente': '#1F5AA8', 'en-camino': '#1F5AA8', 'pagado-pendiente': '#B45309', 'entregado': '#15803D', 'cobrado': '#15803D' };
  var MD_SEL = 'id,fecha,informado_at,updated_at,data';
  function mdDiaMas(n) { var d = new Date(); return isoOf(new Date(d.getFullYear(), d.getMonth(), d.getDate() + n)); }
  function mdBanos(n) { return n + (n === 1 ? ' baño' : ' baños'); }
  function mdEnRM(lat, lng) { return lat < -32.9 && lat > -34.4 && lng < -70.1 && lng > -71.8; }
  function mdHecho(it) { return it.est === 'entregado' || it.est === 'cobrado'; }
  function mdItem(id) { for (var i = 0; i < MD.items.length; i++) { if (MD.items[i].id === id) { return MD.items[i]; } } return null; }

  /** Las entregas de un día con la MISMA regla de la lista: fecha efectiva (la reagendada manda), sin las eliminadas
   *  y solo las de esta página (la de siempre o la de un relevo). `est` = id -> fila de entrega_estado. */
  function mdItems(dia, filas, est) {
    var out = [], vistos = {};
    (filas || []).forEach(function (row) {
      if (!row || !esDeEstaVista(row)) { return; }
      var id = idDeFila(row);
      if (!id || vistos[id]) { return; }
      var d = row.data || {}, st = est[id] || {};
      if (st.eliminado || (st.fecha || d.fecha || row.fecha || '') !== dia) { return; }
      vistos[id] = true;
      out.push({ id: id, d: d, m: metaDeData(d), est: st.estado || d.estado || 'pendiente', contactado: !!st.contactado,
                 u: row.updated_at || '', q: [d.direccion || '', d.maps_url || '', d.coordenadas || ''].join('|') });
    });
    return out;
  }
  /** El punto exacto que trae la ficha: coordenadas, o el pin del link de Maps del cliente (!3d…!4d… o ?q=lat,lng).
   *  Misma regla que el portero: el «@lat,lng» de un link NO vale (es el centro de la pantalla, no el lugar). */
  function mdExacto(d) {
    var m = COORD_RE_JS.exec(String(d.coordenadas || '')), u = String(d.maps_url || ''), lat, lng;
    if (!m) {
      try { u = decodeURIComponent(u); } catch (e) { /* un % suelto: se lee tal cual */ }
      m = /!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)/.exec(u) || /[?&](?:q|query|ll|destination|daddr)=(-?\d+\.\d+),\s*(-?\d+\.\d+)/.exec(u);
    }
    if (!m) { return null; }
    lat = parseFloat(m[1]); lng = parseFloat(m[2]);
    return mdEnRM(lat, lng) ? { lat: lat, lng: lng, aprox: false } : null;
  }
  /** Dónde va el punto: lo que dijo el portero para ESTA dirección, el exacto de la ficha o el de la lista (centro de
   *  la comuna, aproximado). null = no hay cómo ubicarla. */
  function mdPunto(it) {
    var p = MD.puntos[it.id];
    if (p && p.q === it.q) { return p; }
    var x = mdExacto(it.d);
    if (x) { return x; }
    var g = geoDeData(it.d);
    return g.lat != null ? { lat: g.lat, lng: g.lng, aprox: !!g.aprox } : null;
  }
  /** Lo que muestra la tarjeta, tal cual (la arma el mismo generador): servicio, dirección, cobro y el link de Llegar.
   *  Solo si la tarjeta de la página es de la MISMA versión de la ficha (updated_at): una entrega que llegó o cambió con
   *  el mapa abierto (o con la página abierta hace horas) se arma con su ficha, para no mostrar una dirección vieja. */
  function mdDeTarjeta(it) {
    var d = it.d, m = it.m, el = null, t = TARJ[it.id];
    if (t && t.h && (!it.u || t.u === it.u)) {
      el = EN_DOM[it.id] || qCard(it.id);
      if (!el) {
        var tpl = document.createElement('template');
        tpl.innerHTML = t.h;
        el = tpl.content;
      }
    }
    var txt = function (s) { var x = el && el.querySelector(s); return x ? x.textContent.replace(/\s+/g, ' ').trim() : ''; };
    var a = el && el.querySelector('.acc-map');
    var llegar = a ? (a.getAttribute('href') || '') : '';
    if (!/^https:\/\//i.test(llegar)) {
      var mu = String(d.maps_url || '').trim();
      llegar = /^https:\/\//i.test(mu) ? mu
        : 'https://www.google.com/maps/search/?api=1&query=' + encodeURIComponent(String(d.coordenadas || '').trim() || String(d.direccion || ''));
    }
    return {
      servicio: txt('.resumen-sub .banos') || (m.tipo === 'bano' ? '🚽 ' + mdBanos(m.banos || 1) : '🧽 ' + (d.servicio || 'Servicio')),
      // la dirección escrita (sin los links pegados), no las coordenadas
      dir: txt('.resumen-sub .dir').replace(/^📍\s*/, '') || mapsQueryJS({ direccion: d.direccion }) || 'Sin dirección',
      plata: txt('.resumen-sub .monto').replace(/^💵\s*/, '') || (m.monto ? clp(m.monto) + (m.con_iva === true ? ' con IVA' : '') : ''),
      llegar: llegar
    };
  }
  function mdEstado(it) {
    // pendiente y ya avisado: en verde, como la tarjeta («Cliente contactado · listo para entregar»)
    if (it.est === 'pendiente' && it.contactado) { return { txt: 'Contactado', color: '#166534', fondo: '#DCFCE7' }; }
    var e = ESTADOS[it.est] || ESTADOS['pendiente'];
    return { txt: e[0], color: e[1], fondo: e[2] };
  }
  /** El punto: el número es cuántos baños van ahí (✓ si ya se entregó, 🧽 si es una limpieza o un retiro). */
  function mdPinHtml(it, p, extra) {
    var c = it.m.tipo === 'bano' ? (MD_COLOR[it.est] || '#1F5AA8') : '#7C3AED';
    // (30-nov-2026) un 🚽 se entiende solo, un «1» parecía «parada 1»; si van varios, un globito con cuántos
    var n = it.m.banos || 1;
    var adentro = mdHecho(it) ? '✓' : (it.m.tipo === 'bano' ? '🚽' + (n > 1 ? '<span class="md-x">' + n + '</span>' : '') : '🧽');
    return '<div class="md-pin' + (p && p.aprox ? ' aprox' : '') + (mdHecho(it) ? ' hecho' : '') + (extra || '') + '" style="--c:' + c + '" aria-hidden="true">' + adentro + '</div>';
  }

  // ── el botón, bajo el encabezado del día ──
  function ponerBotonesMapa() {
    var vista = document.querySelector('.vista[data-vista="entregas"]');
    if (!vista) { return; }
    var dias = {};
    MD_DIAS().forEach(function (d) { dias[d] = { entregas: 0, banos: 0 }; });
    Object.keys(META).forEach(function (id) {
      var c = dias[fechaDe(id) || ''];
      if (!c || eliminadoDe(id)) { return; }
      c.entregas += 1;
      if (META[id].tipo === 'bano') { c.banos += META[id].banos || 1; }
    });
    Array.prototype.slice.call(vista.querySelectorAll('.md-abrir')).forEach(function (b) {
      var s = b.parentNode, f = s && s.getAttribute ? s.getAttribute('data-fecha') : '';
      if (!f || !dias[f] || !dias[f].entregas) { s.removeChild(b); }
    });
    Object.keys(dias).forEach(function (dia) {
      var sec = vista.querySelector('section[data-fecha="' + dia + '"]');
      if (!sec || !dias[dia].entregas) { return; }
      var b = sec.querySelector('.md-abrir');
      if (!b) {
        b = document.createElement('button');
        b.type = 'button';
        b.className = 'md-abrir';
        b.setAttribute('data-md-dia', dia);
        var h = sec.querySelector('.fecha-titulo');
        sec.insertBefore(b, h ? h.nextSibling : sec.firstChild);
      }
      var c = dias[dia];
      var cuanto = c.banos ? mdBanos(c.banos) : (c.entregas === 1 ? '1 entrega' : c.entregas + ' entregas');
      if (b.getAttribute('data-md-txt') !== cuanto) {
        b.setAttribute('data-md-txt', cuanto);
        b.innerHTML = '<span aria-hidden="true">🗺️</span> Ver en el mapa <small>· ' + escapeHtml(cuanto) + '</small>';
      }
    });
  }

  // ── la ventana a pantalla completa ──
  function mdModal() {
    var el = document.getElementById('mapa-dia');
    if (el) { return el; }
    el = document.createElement('div');
    el.id = 'mapa-dia';
    el.setAttribute('role', 'dialog');
    el.setAttribute('aria-modal', 'true');
    el.setAttribute('aria-labelledby', 'md-titulo');
    el.innerHTML = '<div class="md-cab"><div class="md-cab-t"><h2 id="md-titulo"></h2><p></p></div>' +
      '<button type="button" class="md-cerrar" data-md="cerrar" aria-label="Cerrar el mapa">✕ Cerrar</button></div>' +
      '<div class="md-cuerpo"><div class="md-mapa"></div><div class="md-panel"></div></div>';
    document.body.appendChild(el);
    el.addEventListener('click', function (ev) {
      var t = ev.target && ev.target.closest ? ev.target : null;
      if (!t) { return; }
      var b = t.closest('[data-md]');
      if (b) {
        var a = b.getAttribute('data-md');
        if (a === 'cerrar') { mdCerrar(); } else if (a === 'lista') { mdElegir('', false); } else if (a === 'yo') { mdYo(); } else if (a === 'reintentar') { mdCargarMapa(); }
        return;
      }
      var f = t.closest('[data-md-id]');
      if (f) { mdElegir(f.getAttribute('data-md-id'), true); return; }
      var v = t.closest('[data-md-ver]');
      if (v) { mdVerTarjeta(v.getAttribute('data-md-ver')); }
    });
    return el;
  }
  function mdAbrir(dia) {
    // MD.despues: el cierre anterior todavía espera su «atrás»; abrir ahora haría que el próximo Cerrar saque de la página
    if (MD.abierto || MD.despues || !dia) { return; }
    var el = mdModal();
    MD.dia = dia; MD.abierto = true; MD.sel = ''; MD.libre = true; MD.firma = ''; MD.fresco = null; MD.sinSenal = false;
    // (30-nov-2026, Alejandro: «¿por qué cambia de a poco?») los puntos llegaban de a uno y saltaban del centro de la
    // comuna a su lugar. Ahora el mapa y la lista esperan a tenerlos todos (casi siempre 2 o 3 segundos, máximo 5) y
    // se dibujan una sola vez. La segunda vez que se abre ya están y sale al tiro.
    MD.listo = !MD_API;
    setTimeout(function () { if (MD.abierto && !MD.listo) { MD.listo = true; mdArmar(); } }, 5000);
    MD.volverA = document.activeElement;
    el.classList.add('abierto');
    document.documentElement.classList.add('md-fijo');
    // «atrás» del teléfono cierra el mapa en vez de salir de la página
    try { history.pushState({ mapaDia: dia }, ''); MD.hist = true; } catch (e) { MD.hist = false; }
    mdArmar();
    var x = el.querySelector('.md-cerrar');
    if (x) { try { x.focus({ preventScroll: true }); } catch (e) { x.focus(); } }
    mdCargarMapa();
    mdRefrescar();
    MD.timer = setInterval(mdRefrescar, 60000);
  }
  /** Cierra el mapa. `despues` corre cuando ya se cerró (ir a una tarjeta); `desdeAtras` = lo cerró «atrás». */
  function mdCerrar(desdeAtras, despues) {
    if (!MD.abierto) { return; }
    MD.abierto = false;
    if (MD.timer) { clearInterval(MD.timer); MD.timer = null; }
    MD.fresco = null; MD.sinSenal = false;
    var el = document.getElementById('mapa-dia');
    if (el) { el.classList.remove('abierto'); }
    document.documentElement.classList.remove('md-fijo');
    var volver = MD.volverA;
    MD.volverA = null;
    var fin = function () {
      if (despues) { despues(); return; }
      if (volver && volver.focus && document.body.contains(volver)) { try { volver.focus({ preventScroll: true }); } catch (e) { /* navegador viejo */ } }
    };
    if (MD.hist && !desdeAtras) {
      MD.hist = false;
      MD.despues = fin;
      setTimeout(function () { if (MD.despues === fin) { MD.despues = null; fin(); } }, 700); // por si «atrás» no avisa
      history.back();
    } else {
      MD.hist = false;
      fin();
    }
  }
  function mdVerTarjeta(id) {
    mdCerrar(false, function () {
      var card = qCard(id);
      if (!card) {
        // llegó con el mapa abierto: la página la trae al recargar y la deja a la vista (irAlAncla)
        try { location.hash = encodeURIComponent(id); } catch (e) { /* sin ancla */ }
        location.reload();
        return;
      }
      var sec = card.closest('section[data-fecha]');
      if (sec && sec.classList.contains('colapsada-dia')) { sec.classList.remove('colapsada-dia'); COLAPSADAS[sec.getAttribute('data-fecha') || ''] = false; }
      card.scrollIntoView({ block: 'center' });
      card.classList.add('resalta');
      setTimeout(function () { card.classList.remove('resalta'); }, 5000);
    });
  }

  /** Arma todo con lo más nuevo que haya: lo que trajo el mapa (si ya trajo) o lo que tiene la página. */
  function mdArmar() {
    if (!MD.abierto) { return; }
    var src = MD.fresco || { filas: ROWS, est: estado };
    MD.items = mdItems(MD.dia, src.filas, src.est);
    if (MD.sel && !mdItem(MD.sel)) { MD.sel = ''; }
    // el orden de la lista y de la ruta: por cercanía desde la más al norte, igual que el «Reparto de hoy»
    MD.orden = ordenarPorCercania(MD.items.map(function (it) { return { it: it, geo: mdPunto(it) || { lat: null, lng: null } }; }));
    mdPintarCab();
    mdPintarPanel();
    mdPintarMapa();
    mdUbicar();
  }
  function mdPintarCab() {
    var el = document.getElementById('mapa-dia');
    if (!el) { return; }
    var tot = 0, hechos = 0, n = MD.items.length;
    MD.items.forEach(function (it) {
      if (it.m.tipo !== 'bano') { return; }
      tot += it.m.banos || 1;
      if (mdHecho(it)) { hechos += it.m.banos || 1; }
    });
    // en una línea en el celular: «Mañana, martes 1 dic»
    var fecha = encabezadoFecha(MD.dia).replace(/ de (\S{3})\S*$/, ' $1'), rel = diaRelativo(MD.dia);
    fecha = fecha.charAt(0).toLowerCase() + fecha.slice(1);
    el.querySelector('#md-titulo').textContent = rel === 'mañana' ? 'Mañana, ' + fecha : rel === 'hoy' ? 'Hoy, ' + fecha : fecha.charAt(0).toUpperCase() + fecha.slice(1);
    el.querySelector('.md-cab p').textContent = !n ? 'No quedan entregas para este día'
      : (n === 1 ? '1 entrega' : n + ' entregas') + (tot ? ' · ' + (hechos ? hechos + ' de ' + tot + ' baños entregados' : mdBanos(tot)) : '');
  }
  function mdActualizado() {
    if (MD.sinSenal) { return 'Sin señal. Se ve lo último que cargó la página.'; }
    return 'Toca un punto para ver la entrega.';
  }
  function mdPintarPanel() {
    var panel = document.querySelector('#mapa-dia .md-panel');
    if (!panel) { return; }
    if (!MD.listo) { panel.classList.remove('det'); panel.innerHTML = '<p class="md-act">Ubicando los baños…</p>'; return; }
    var it = MD.sel ? mdItem(MD.sel) : null;
    panel.classList.toggle('det', !!it);
    if (it) { panel.innerHTML = mdDetalleHtml(it); return; }
    // la ruta en Maps con lo que falta, en el orden de la lista (el punto exacto si se sabe, si no la dirección)
    var pend = MD.orden.filter(function (x) { return !mdHecho(x.it); }).map(function (x) {
      var e = mdExacto(x.it.d);
      return { mapsqsPend: [e ? e.lat + ',' + e.lng : mapsQueryJS(x.it.d)] };
    });
    var ruta = buildMapsUrl(pend);
    panel.innerHTML = '<div class="md-acciones">' +
      (ruta ? '<a class="md-btn azul" href="' + escapeHtml(ruta) + '" target="_blank" rel="noopener">🧭 Ruta en Maps</a>' : '') +
      '<button type="button" class="md-btn" data-md="yo">📍 Dónde estoy</button></div>' +
      '<p class="md-act' + (MD.sinSenal ? ' ojo' : '') + '">' + escapeHtml(mdActualizado()) +
      (MD.orden.some(function (x) { return x.geo && x.geo.aprox; }) ? ' Con borde punteado, la dirección es aproximada.' : '') +
      (MD.orden.some(function (x) { return !(x.geo && x.geo.lat != null); }) ? ' Las grises no salen en el mapa.' : '') + '</p>' +
      (MD.orden.map(function (x) { return mdFilaHtml(x.it, x.geo); }).join('') || '<p class="md-act">No quedan entregas para este día.</p>');
  }
  function mdFilaHtml(it, p) {
    var e = mdEstado(it), info = mdDeTarjeta(it), comuna = geoDeData(it.d).comuna, ok = !!(p && p.lat != null);
    // (4-dic-2026) la que no se pudo ubicar sale con el punto gris: no está en el mapa (antes se veía igual que las demás)
    return '<button type="button" class="md-fila' + (mdHecho(it) ? ' hecha' : '') + '" data-md-id="' + escapeHtml(it.id) + '">' + mdPinHtml(it, ok ? p : null, ok ? ' mini' : ' mini sin') +
      '<span class="md-fila-t"><b>' + escapeHtml(it.d.cliente || 'Sin nombre') + '</b><span>' + escapeHtml(info.servicio) + ' · ' +
      escapeHtml(comuna !== 'Sin comuna' ? comuna : info.dir) + '</span></span>' +
      '<span class="md-fila-e" style="color:' + e.color + ';background:' + e.fondo + '">' + escapeHtml(e.txt) + '</span></button>';
  }
  function mdDetalleHtml(it) {
    var e = mdEstado(it), info = mdDeTarjeta(it), p = mdPunto(it), d = it.d, g = geoDeData(d);
    var pago = (it.est === 'cobrado' || it.est === 'pagado-pendiente') ? '✅ Ya pagó. No cobrar' : (info.plata ? '💵 ' + info.plata : '');
    var aviso = !p ? 'No pude ubicar esta dirección en el mapa. Usa Llegar.'
      : p.aprox ? 'Ubicación aproximada' + (g.comuna !== 'Sin comuna' ? ', en el centro de ' + g.comuna : '') + '. Confirma la dirección antes de salir.' : '';
    // Llegar y Llamar arriba, a la vista sin bajar: es lo que se usa en la calle
    return '<div class="md-det">' +
      '<button type="button" class="md-volver" data-md="lista">‹ Ver todas</button>' +
      '<div class="md-det-cab"><b>' + escapeHtml(d.cliente || 'Sin nombre') + '</b><span style="color:' + e.color + ';background:' + e.fondo + '">' + escapeHtml(e.txt) + '</span></div>' +
      '<p>' + escapeHtml(info.servicio) + '</p>' +
      '<p>📍 ' + escapeHtml(info.dir) + '</p>' +
      (d.hora ? '<p>🕐 ' + escapeHtml(d.hora) + '</p>' : '') +
      (aviso ? '<p class="md-aprox">' + escapeHtml(aviso) + '</p>' : '') +
      '<div class="md-acciones"><a class="md-btn azul" href="' + escapeHtml(info.llegar) + '" target="_blank" rel="noopener">🗺️ Llegar</a>' +
      (it.m.tel ? '<a class="md-btn" href="tel:+' + escapeHtml(it.m.tel) + '">📞 Llamar</a>' : '') + '</div>' +
      (pago ? '<p class="md-plata">' + escapeHtml(pago) + '</p>' : '') +
      // una ya cobrada no está en la lista (está en «Ver completadas»): sin tarjeta a la que ir, no hay botón
      ((qCard(it.id) || it.est !== 'cobrado') ? '<button type="button" class="md-btn" data-md-ver="' + escapeHtml(it.id) + '">Ver su tarjeta</button>' : '') +
      '</div>';
  }
  function mdElegir(id, centrar) {
    MD.sel = id || '';
    Object.keys(MD.marcas).forEach(function (k) {
      var mk = MD.marcas[k], el = mk.getElement ? mk.getElement() : null, pin = el ? el.querySelector('.md-pin') : null;
      if (pin) { pin.classList.toggle('sel', k === MD.sel); }
      mk.setZIndexOffset(k === MD.sel ? 1000 : 0);
    });
    if (MD.sel && centrar && MD.mapa && MD.marcas[MD.sel]) {
      MD.libre = false;
      MD.mapa.setView(MD.marcas[MD.sel].getLatLng(), Math.max(MD.mapa.getZoom(), 14));
    }
    mdPintarPanel();
    var panel = document.querySelector('#mapa-dia .md-panel');
    if (panel) { panel.scrollTop = 0; }
  }

  // ── el mapa (Leaflet, solo al abrir) ──
  function mdLeaflet() {
    if (MD.cargaL) { return MD.cargaL; }
    // el estilo y el código, los dos: sin el estilo el mapa sale desarmado (teselas sueltas), así que también avisa
    var cargar = function (tag, attrs) {
      return new Promise(function (ok, mal) {
        var el = document.createElement(tag);
        Object.keys(attrs).forEach(function (k) { el[k] = attrs[k]; });
        el.crossOrigin = 'anonymous';
        el.onload = function () { ok(el); };
        el.onerror = function () { if (el.parentNode) { el.parentNode.removeChild(el); } mal(new Error('el mapa no cargó')); };
        document.head.appendChild(el);
      });
    };
    MD.cargaL = new Promise(function (ok, mal) {
      var t = setTimeout(function () { mal(new Error('el mapa tardó demasiado')); }, 25000);
      var css = MD.cssListo ? Promise.resolve() : cargar('link', { id: 'md-leaflet-css', rel: 'stylesheet', href: MD_LEAFLET + 'leaflet.min.css', integrity: MD_SRI.css })
        .then(function () { MD.cssListo = true; });
      var js = (window.L && window.L.map) ? Promise.resolve() : cargar('script', { src: MD_LEAFLET + 'leaflet.min.js', integrity: MD_SRI.js });
      Promise.all([css, js]).then(function () {
        clearTimeout(t);
        if (window.L && window.L.map) { ok(window.L); } else { mal(new Error('el mapa no partió')); }
      }, function (e) { clearTimeout(t); mal(e); });
    });
    MD.cargaL.catch(function () { MD.cargaL = null; });
    return MD.cargaL;
  }
  function mdCargarMapa() {
    var caja = document.querySelector('#mapa-dia .md-mapa');
    if (!caja) { return; }
    if (MD.mapa) { MD.mapa.invalidateSize(); MD.firma = ''; mdPintarMapa(); return; }
    caja.innerHTML = '<div class="md-sin-mapa">Cargando el mapa…</div>';
    mdLeaflet().then(function (L) {
      if (MD.mapa) { return; }
      caja.innerHTML = '';
      MD.L = L;
      MD.mapa = L.map(caja, { zoomControl: true, attributionControl: true }).setView([-33.45, -70.66], 10);
      L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 19,
        attribution: '© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a>' }).addTo(MD.mapa);
      MD.capa = L.layerGroup().addTo(MD.mapa);
      MD.mapa.on('click', function () { if (MD.sel) { mdElegir('', false); } });
      // si la persona ya está moviendo el mapa, los puntos nuevos no se lo mueven
      ['touchstart', 'mousedown', 'wheel'].forEach(function (ev) { caja.addEventListener(ev, function () { MD.libre = false; }, { passive: true }); });
      if (typeof ResizeObserver === 'function') {
        new ResizeObserver(function () { if (MD.mapa && MD.abierto) { MD.mapa.invalidateSize(); } }).observe(caja);
      }
      MD.firma = '';
      mdPintarMapa();
    }, function () {
      caja.innerHTML = '<div class="md-sin-mapa"><span>No cargó el mapa. Revisa la señal.</span><span>La lista de abajo funciona igual.</span>' +
        '<button type="button" class="md-btn" data-md="reintentar">Probar de nuevo</button></div>';
    });
  }
  function mdPintarMapa() {
    if (!MD.mapa || !MD.abierto) { return; }
    var caja = MD.mapa.getContainer(), aviso = caja.querySelector('.md-ubicando');
    if (!MD.listo) {
      if (!aviso) { aviso = document.createElement('div'); aviso.className = 'md-ubicando'; aviso.textContent = 'Ubicando los baños…'; caja.appendChild(aviso); }
      MD.capa.clearLayers();
      return;
    }
    if (aviso) { aviso.parentNode.removeChild(aviso); }
    var L = MD.L, usados = {}, limites = [];
    MD.capa.clearLayers();
    MD.marcas = {};
    MD.orden.forEach(function (x) {
      var p = x.geo, it = x.it;
      if (!p || p.lat == null) { return; }
      var ll = [p.lat, p.lng];
      // dos entregas en el mismo punto (casi siempre el centro de una comuna): la segunda se corre al lado, en pantalla
      var k = p.lat.toFixed(4) + ',' + p.lng.toFixed(4);
      var n = usados[k] = (usados[k] || 0) + 1;
      var dx = n > 1 ? Math.round(Math.cos(n * 2.4) * 30 * Math.sqrt(n - 1)) : 0;
      var dy = n > 1 ? Math.round(Math.sin(n * 2.4) * 30 * Math.sqrt(n - 1)) : 0;
      var mk = L.marker(ll, {
        icon: L.divIcon({ className: 'md-ico', iconSize: [44, 44], iconAnchor: [22 - dx, 22 - dy], html: mdPinHtml(it, p, it.id === MD.sel ? ' sel' : '') }),
        title: (it.d.cliente || '') + ', ' + (it.m.tipo === 'bano' ? mdBanos(it.m.banos || 1) : 'servicio'),
        keyboard: true, zIndexOffset: it.id === MD.sel ? 1000 : 0
      });
      mk.on('click', function () { mdElegir(it.id, false); });
      mk.addTo(MD.capa);
      MD.marcas[it.id] = mk;
      limites.push(ll);
    });
    // encuadra al abrir y cuando cambian los puntos, salvo que la persona ya esté moviendo el mapa
    var firma = limites.map(function (ll) { return ll[0].toFixed(3) + ',' + ll[1].toFixed(3); }).sort().join(';');
    if (limites.length && firma !== MD.firma && MD.libre) {
      if (limites.length === 1) { MD.mapa.setView(limites[0], 14); }
      else { MD.mapa.fitBounds(limites, { padding: [40, 40], maxZoom: 14 }); }
    }
    MD.firma = firma;
  }
  function mdYo() {
    var aviso = function (t, ojo) { var p = document.querySelector('#mapa-dia .md-act'); if (p) { p.textContent = t; p.classList.toggle('ojo', !!ojo); } };
    if (!MD.mapa) { aviso('El mapa todavía no carga.', true); return; }
    if (!navigator.geolocation) { aviso('Este teléfono no da su ubicación.', true); return; }
    aviso('Buscando dónde estás…');
    navigator.geolocation.getCurrentPosition(function (pos) {
      if (!MD.mapa || !MD.abierto) { return; }
      var L = MD.L, ll = [pos.coords.latitude, pos.coords.longitude];
      if (MD.yo) { MD.yo.remove(); }
      MD.yo = L.marker(ll, { icon: L.divIcon({ className: 'md-ico', iconSize: [22, 22], iconAnchor: [11, 11], html: '<div class="md-yo"></div>' }),
        title: 'Tú estás aquí', keyboard: false, zIndexOffset: 2000 }).addTo(MD.mapa);
      MD.libre = false;
      var lim = [ll];
      Object.keys(MD.marcas).forEach(function (k) { lim.push(MD.marcas[k].getLatLng()); });
      if (lim.length > 1) { MD.mapa.fitBounds(lim, { padding: [40, 40], maxZoom: 14 }); } else { MD.mapa.setView(ll, 13); }
      aviso('El punto azul eres tú.');
    }, function () { aviso('No pude saber dónde estás. Revisa que la ubicación esté prendida.', true); },
    { enableHighAccuracy: true, timeout: 15000, maximumAge: 60000 });
  }

  // ── los puntos que sabe el portero (el mismo del mapa de la oficina), de a uno: OpenStreetMap pide calma ──
  function mdApiGeo(id) {
    var ctl = (typeof AbortController === 'function') ? new AbortController() : null;
    var t = ctl ? setTimeout(function () { ctl.abort(); }, 30000) : null;
    return fetch(MD_API + 'geo', { method: 'POST', headers: { 'Content-Type': 'application/json' }, credentials: 'same-origin',
        body: JSON.stringify({ entrega_id: id }), signal: ctl ? ctl.signal : undefined })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (j) { return (j && j.ok && j.punto) ? j.punto : null; })
      .catch(function () { return null; })
      .then(function (x) { if (t) { clearTimeout(t); } return x; });
  }
  function mdUbicar() {
    if (!MD_API || MD.ubicando) { return; }
    var falta = MD.items.filter(function (it) {
      var p = MD.puntos[it.id];
      return !(p && p.q === it.q) && !MD.pedidos[it.id + '|' + it.q];
    });
    if (!falta.length) {
      if (!MD.listo) { MD.listo = true; mdArmar(); }    // ya estaban todos: se dibuja de una
      return;
    }
    MD.ubicando = true;
    // de a 3 a la vez: cada punto ya guardado tarda casi un segundo en el portero, y de a uno se demoraban 6 segundos.
    // Más de 3 no: un punto nuevo se busca en OpenStreetMap, que pide calma (el portero ya espera entre sus búsquedas)
    var cola = falta.slice(0, 25);
    cola.forEach(function (it) { MD.pedidos[it.id + '|' + it.q] = true; });
    var uno = function () {
      var it = cola.shift();
      if (!it) { return Promise.resolve(); }
      return mdApiGeo(it.id).then(function (pt) {
        if (pt && typeof pt.lat === 'number' && typeof pt.lng === 'number' && mdEnRM(pt.lat, pt.lng)) {
          var antes = mdPunto(it);
          MD.puntos[it.id] = { lat: pt.lat, lng: pt.lng, aprox: !!pt.aprox, q: it.q };
          var ahora = MD.puntos[it.id];
          // mientras se espera la primera vez no se dibuja nada; después, los que cambian se dibujan juntos (cada ~300 ms)
          if (MD.abierto && MD.listo && !MD.rearmar && (!antes || antes.lat !== ahora.lat || antes.lng !== ahora.lng || !!antes.aprox !== ahora.aprox)) {
            MD.rearmar = setTimeout(function () { MD.rearmar = null; mdArmar(); }, 300);
          }
        }
      }).then(uno);
    };
    var cadena = Promise.all([uno(), uno(), uno()]);
    cadena.then(function () {
      MD.ubicando = false;
      if (!MD.abierto) { return; }
      if (!MD.listo) { MD.listo = true; mdArmar(); } else { mdUbicar(); }
    });
  }

  // ── se actualiza solo: mientras está abierto, lo de ese día cada minuto ──
  function mdRefrescar() {
    if (!MD.abierto || MD.trayendo || document.hidden || !SUPA.url) { return; }
    var dia = MD.dia;
    MD.trayendo = true;
    Promise.all([
      leer('/rest/v1/entrega_estado?select=id,estado,fecha,eliminado,contactado', 20000),
      leer('/rest/v1/entrega?select=' + MD_SEL + '&eliminado=eq.false&or=(fecha.eq.' + dia + ',data-%3E%3Efecha.eq.' + dia + ')', 20000)
    ]).then(function (r) {
      var est = r[0], filas = r[1];
      if (!Array.isArray(est) || !Array.isArray(filas)) { return null; }
      var mapa = {}, tengo = {};
      est.forEach(function (x) { if (x && x.id) { mapa[x.id] = x; } });
      filas.forEach(function (f) { tengo[idDeFila(f)] = true; });
      // las que se reagendaron PARA este día desde otra fecha
      var faltan = est.filter(function (x) { return x && x.fecha === dia && !x.eliminado && !tengo[x.id]; }).map(function (x) { return x.id; });
      if (!faltan.length) { return { est: mapa, filas: filas }; }
      // mismo escape que pedirTarjetas: comillas y barras dentro del id no rompen la consulta
      var lista = faltan.slice(0, 60).map(function (id) { return '"' + String(id).replace(/\\/g, '\\\\').replace(/"/g, '\\"') + '"'; }).join(',');
      return leer('/rest/v1/entrega?select=' + MD_SEL + '&eliminado=eq.false&id=in.(' + encodeURIComponent(lista) + ')', 20000).then(function (mas) {
        return Array.isArray(mas) ? { est: mapa, filas: filas.concat(mas) } : null;
      });
    }).then(function (res) {
      MD.trayendo = false;
      if (!MD.abierto || dia !== MD.dia) { return; }
      if (!res) { MD.sinSenal = true; mdPintarPanel(); return; }
      MD.sinSenal = false;
      MD.fresco = { filas: res.filas, est: res.est, at: new Date() };
      mdArmar();
    }, function () { MD.trayendo = false; });
  }

  document.addEventListener('click', function (ev) {
    var b = ev.target && ev.target.closest ? ev.target.closest('[data-md-dia]') : null;
    if (b) { mdAbrir(b.getAttribute('data-md-dia')); }
  });
  document.addEventListener('keydown', function (ev) { if (MD.abierto && ev.key === 'Escape') { mdCerrar(); } });
  document.addEventListener('visibilitychange', function () { if (MD.abierto && !document.hidden) { mdRefrescar(); } });
  window.addEventListener('popstate', function () {
    if (MD.despues) { var f = MD.despues; MD.despues = null; setTimeout(f, 0); return; }
    if (MD.abierto) { mdCerrar(true); }
  });

  function irAlAncla() {
    var h = decodeURIComponent((location.hash || '').replace(/^#/, '')).trim();
    if (!h) { return; }
    var cards = Array.prototype.slice.call(document.querySelectorAll('.card-wrap[data-id]'));
    var card = null;
    for (var i = 0; i < cards.length; i++) {
      var id = cards[i].getAttribute('data-id') || '';
      if (id === h || id.slice(-h.length) === h) { card = cards[i]; break; }
    }
    if (!card) { return; }
    var sec = card.closest('section');
    if (sec) { sec.classList.remove('colapsada-dia'); COLAPSADAS[sec.getAttribute('data-fecha') || ''] = false; }
    card.scrollIntoView({ block: 'center' });
    card.classList.add('resalta');
    setTimeout(function () { card.classList.remove('resalta'); }, 5000);
  }

  function load() {
    if (window.__REDIRIGE__) { return; } // la pre-carga ya mandó a otra dirección: no se pinta nada
    // (7-nov-2026) sin clave en el enlace: página vacía con aviso, sin tocar la base
    if (SIN_VISTA) {
      document.querySelectorAll('.vista[data-vista="entregas"] .card-wrap[data-id], section.agregado[data-tareas]').forEach(function (c) { c.remove(); });
      var h0 = document.querySelector('header h1');
      if (h0) { h0.textContent = 'Enlace incompleto'; }
      document.title = 'Enlace incompleto';
      var p0 = document.getElementById('estado-online');
      if (p0) { p0.hidden = false; p0.textContent = 'Este enlace está incompleto. Abre el enlace completo que te mandaron.'; }
      setActualizado('sin enlace');
      CARGADO = true; revelar();
      return;
    }
    // la página de un relevo se reconoce de un vistazo (cabecera y pestaña), sin mostrar su clave
    if (REPARTIDOR_VISTA) {
      var h1 = document.querySelector('header h1');
      if (h1) { h1.textContent = '🔀 Entregas de relevo'; }
      document.title = 'Entregas de relevo';
    }
    var vivoDe = { estado: null, lite: null, pub: null }; // lo que llegó vivo (se guarda en el teléfono al final)
    // (19-nov) las que retiró el bot, de la última visita: se reemplazan cuando llegan las vivas
    PERDIDAS_BOT = (cacheGet(CACHE_PERD) || []).filter(esDeEstaVista);
    var completa = false, terminado = false;
    var done = function () {
      if (terminado) { return; }
      terminado = true;
      CARGADO = true;
      // (15-nov) pase lo que pase al pintar, la página se muestra (antes una excepción dejaba el velo)
      try { pintarTodo(); reubicarCards(); actualizarProgreso(); aplicarAnteriores(); aplicarTareas(); renderHeaderPub(); refrescarComision(); }
      catch (e) { console.warn('Error al pintar la página:', e); }
      try { pintarPerdidos(); } catch (e) { console.warn('Error al pintar los clientes perdidos:', e); }
      try { var bi = document.getElementById('busca-input'); if (bi && bi.value.trim()) { aplicarBusqueda(); } }
      catch (e) { console.warn('Error al aplicar la búsqueda:', e); }
      revelar(); irAlAncla(); guardarCaches(vivoDe, completa);
      // (19-nov) las que retiró el bot (clientes perdidos): con la página ya a la vista
      setTimeout(cargarPerdidasBot, 400);
    };
    if (!SUPA.url || !SUPA.key) { setActualizado('sin conexión a la base'); done(); return; }
    // Las tres lecturas ya salieron desde el <head> (window.__PRE__); si ese script no corrió, se piden acá.
    var pre = window.__PRE__ || {};
    // Estado mutable (entregado/cobrado/…): puebla el mapa `estado`. null = no llegó.
    var pEstado = pre.estado || leer(Q.estado);
    // DATOS de las entregas, sin la tarjeta armada, ordenados por informado_at DESC.
    var pLite = pre.lite || leer(Q.lite);
    // Cobros de publicidad (la parte que le toca al repartidor). Si falla, simplemente no se muestra.
    var pPub = pre.pub || leer(Q.pub);
    // Tarjetas que cambiaron desde la última visita de este teléfono (la entrega nueva del aviso).
    var desde = ('desde' in pre) ? pre.desde : (function () { try { return localStorage.getItem(CACHE_DESDE); } catch (e) { return null; } })();
    var pDelta = pre.delta || ((desde && Q.delta) ? leer(Q.delta + encodeURIComponent(desde)) : Promise.resolve(null));
    Promise.all([pEstado, pLite, pPub, pDelta]).then(function (res) {
      var est = res[0], rows = res[1], pubs = res[2], delta = res[3];
      var vivo = true, sinNada = false, incompleta = false;
      // solo las tarjetas de ESTA vista (la lista de siempre o la del relevo): ver REPARTIDOR_VISTA
      if (rows) { rows = rows.filter(esDeEstaVista); }
      // la publicidad es del reparto de siempre: en la página de un relevo no se muestra
      if (REPARTIDOR_VISTA) { pubs = []; }
      // Estado: vivo → se guarda al final; si no llegó, usa el de la última visita (si hay).
      if (est) { vivoDe.estado = est; }
      else { vivo = false; est = cacheGet(CACHE_EST) || []; }
      est.forEach(function (row) { estado[row.id] = row; });
      // Tarjetas guardadas en este teléfono (solo se usan si siguen al día).
      cargarCacheTarjetas();
      // Entregas: vivas; si no llegaron, las de la última visita (caché v2 o, si este teléfono aún
      // no la tiene, la v1 con sus tarjetas). (15-nov) Ya no hay respaldo horneado en el HTML: era de
      // junio a agosto y, sin red, mostraba 33 entregas viejas como pendientes. Sin nada, la lista
      // queda vacía y se dice.
      if (rows) { vivoDe.lite = rows; }
      else {
        vivo = false;
        rows = (cacheGet(CACHE_LITE) || []).filter(esDeEstaVista);
        if (!rows.length) { rows = (cacheGet(CACHE_ENT) || []).filter(esDeEstaVista); }
        if (!rows.length) { sinNada = true; }
      }
      if (rows.length) {
        try { aplicarEntregas(rows); }
        catch (e) { console.warn('No se pudo aplicar las entregas:', e); }
      }
      if (vivoDe.lite) { aplicarDelta(delta); }
      /* (7-nov-2026) en la página de un relevo los MONTOS que no son suyos no cuentan: la cabecera
         («llevo X / Y si se cobra todo») y la pestaña Comisión solo cuentan las tarjetas de esta vista */
      if (REPARTIDOR_VISTA) {
        var mios = {}; rows.forEach(function (r) { var i = idDeFila(r); if (i) { mios[i] = true; } });
        Object.keys(META).forEach(function (id) { if (!mios[id]) { delete META[id]; } });
      }
      if (pubs) { vivoDe.pub = pubs; } else { pubs = cacheGet(CACHE_PUB) || []; }
      pubs.forEach(function (pb) { if (pb && pb.id) { PUB[pb.id] = pb; } });
      // Paso 2: las tarjetas de la lista (pendientes) que este teléfono no tiene o que cambiaron.
      // Se piden si los datos llegaron vivos (aunque el estado venga de la caché).
      var ids = idsDe(enLista);
      var paso2 = vivoDe.lite ? pedirTarjetas(ids) : Promise.resolve(true);
      return paso2.then(function (todas) {
        if (!todas) { incompleta = true; }
        // lo que no se pudo traer (o sin red lo que no estaba guardado): la caché v1 de este teléfono, si hay
        if (incompleta || !vivoDe.lite) { completarDesdeV1(ids); }
        completa = !!vivoDe.lite && !incompleta;
        try { inyectar(ids); } catch (e) { console.warn('No se pudieron poner las tarjetas:', e); incompleta = true; }
        setActualizado(vivo && !incompleta ? 'Actualizado ' + horaCorta(new Date())
          : (sinNada ? 'Sin conexión' : 'Sin conexión · lo último guardado'));
        if (!vivo || incompleta) {
          var p = document.getElementById('estado-online');
          if (p) {
            p.hidden = false;
            p.textContent = sinNada
              ? '⚠ Sin conexión con la base. Cuando vuelva la señal, recarga.'
              : (vivo ? '⚠ Sin conexión: puede que falten entregas o que alguna no esté al día. Recarga cuando tengas señal.'
                : '⚠ Sin conexión con la base: estás viendo lo último guardado en este teléfono.');
          }
        }
        done();
      });
    }).catch(function (e) { console.warn('La carga terminó con un error:', e); done(); });
  }

  // (15-nov) wire() engancha las tarjetas que haya y lo global; inyectar() engancha solo las nuevas.
  function wire() {
    document.querySelectorAll('.card-wrap[data-id]').forEach(wireCard);
    wireGlobales();
  }
  function wireCard(card) {
      var id = card.getAttribute('data-id');
      if (card.__wired) { return; } // no re-enganchar (cards ya inyectadas desde Supabase)
      card.__wired = true;
      card.querySelectorAll('.est-btn').forEach(function (b) {
        b.addEventListener('click', function (ev) {
          ev.preventDefault(); ev.stopPropagation();
          var e = b.getAttribute('data-estado');
          var quitando = (e === 'entregado' && entregadoDe(id)) || (e === 'cobrado' && cobradoDe(id));
          function aplicar() {
            var ent = entregadoDe(id), cob = cobradoDe(id);
            if (e === 'entregado') { ent = !ent; } else { cob = !cob; }
            var next = cob ? (ent ? 'cobrado' : 'pagado-pendiente') : (ent ? 'entregado' : 'pendiente');
            var completa = (next === 'cobrado' && estadoDe(id) !== 'cobrado');
            // En "Ver completadas", des-marcar saca la card de la vista: sale por la izquierda.
            var sale = modoCompletadas && !busqActiva() && estadoDe(id) === 'cobrado' && next !== 'cobrado';
            if (completa) { card.classList.add('celebrando'); }
            if (sale) { card.classList.add('saliendo'); }
            upsert(id, { estado: next });
            /*@NUEVO:entregado@*/
            if (completa) {
              var mm = META[id] || {};
              var msgC = (mm.tipo === 'limpieza') ? '✅ Limpieza realizada con éxito'
                : '✅ ' + ((mm.banos > 1) ? 'Baños entregados' : 'Baño entregado') + ' con éxito';
              celebrar(card, msgC, function () { aplicarAnteriores(); reubicarCards(); actualizarProgreso(); refrescarComision(); });
            } else if (sale) {
              salirIzquierda(card, function () {
                card.classList.remove('saliendo');
                aplicarAnteriores(); reubicarCards(); actualizarProgreso(); refrescarComision();
              });
            }
          }
          if (quitando) {
            var msg = (e === 'cobrado')
              ? '¿Confirmas que el cliente NO pagó? Volverá a pendiente de cobro.'
              : '¿Confirmas que NO se entregó? Volverá a pendiente de entrega.';
            confirmarEnCard(card, msg, aplicar);
          } else { aplicar(); }
        });
      });
      var input = card.querySelector('.fecha-input');
      if (input) {
        // (11-dic-2026) Chrome de escritorio solo abre el calendario si se toca el iconito, que aquí
        // está invisible. showPicker() lo abre con un toque en cualquier parte del botón.
        input.addEventListener('click', function (ev) {
          // en el celular el toque ya abre el calendario nativo: no se toca
          if (typeof input.showPicker !== 'function' || (window.matchMedia && matchMedia('(pointer: coarse)').matches)) return;
          try { ev.preventDefault(); input.showPicker(); } catch (er) { /* sin permiso: queda lo normal */ }
        });
        input.addEventListener('change', function () {
          flipReubicar(function () { upsert(id, { fecha: input.value || null }); });
        });
      }
      var del = card.querySelector('.btn-eliminar');
      if (del) {
        del.addEventListener('click', function (ev) {
          ev.preventDefault(); ev.stopPropagation();
          if (eliminadoDe(id)) return;
          sacarDeLista(id, card);
        });
      }
      var cbtn = card.querySelector('.btn-contacto');
      if (cbtn) {
        cbtn.addEventListener('click', function (ev) {
          ev.preventDefault(); ev.stopPropagation();
          var tel = (META[id] && META[id].tel) || '';
          // Pendiente reagendar: mensaje para reagendar; se activa una sola vez.
          if (pendienteReagendar(id)) {
            // Una sola pregunta y la disculpa primero (9-sep): proponer fecha nueva antes
            // de saber si todavía quiere el servicio adelanta un paso que no corresponde.
            // Sin emoji ni exclamación: es un mensaje al cliente.
            var msgR = 'Hola, le escribo de Destape Rápido. No cumplimos con la entrega prevista '
              + 'y le pido disculpas. ¿Todavía necesita el servicio?';
            upsert(id, { reagendar_avisado: true });
            if (tel) { window.location.href = 'whatsapp://send?phone=' + tel + '&text=' + encodeURIComponent(msgR); }
            return;
          }
          if (cbtn.disabled || contactadoDe(id)) return;
          // Se presenta quien llega y pregunta UNA cosa (9-sep): «disponibilidad y la
          // dirección» juntas obligaban al cliente a contestar dos veces, y la dirección
          // ya viene en la tarjeta. Sin emoji ni exclamación.
          var msg = 'Hola, le escribo de Destape Rápido, soy el repartidor. Voy a entregar su '
            + 'baño químico ' + diaRelativo(fechaDe(id)) + '. ¿Me confirma que puede recibirlo?';
          upsert(id, { contactado: true });
          if (tel) { window.location.href = 'whatsapp://send?phone=' + tel + '&text=' + encodeURIComponent(msg); }
        });
      }
      // Accesos rápidos: navegan sin abrir/cerrar la card.
      card.querySelectorAll('.acc-link').forEach(function (a) {
        a.addEventListener('click', function (ev) {
          ev.preventDefault(); ev.stopPropagation();
          var href = a.getAttribute('href') || '';
          if (/^https?:/.test(href)) { window.open(href, '_blank'); }
          else { window.location.href = href; }
        });
      });
      // "El cliente pagó por adelantado": delega en el botón "Cobrado" de la barra de
      // arriba en vez de escribir el estado por su cuenta. Así hay UN solo camino
      // (misma confirmación al desmarcar, misma celebración si ya estaba entregado) y
      // no se pueden desincronizar los dos botones. Funciona también en entregas
      // futuras, donde la barra está oculta: ese es justo el caso del que transfiere
      // antes de la entrega.
      var bpa = card.querySelector('.btn-pago-adelantado');
      if (bpa) {
        bpa.addEventListener('click', function (ev) {
          ev.preventDefault(); ev.stopPropagation();
          var cb = card.querySelector('.est-btn.est-cobrado');
          if (cb) { cb.click(); }
        });
      }
      // "Ver toda la información": abre/cierra el detalle (botón dentro de summary
      // no togglea solo). Texto inverso al estar abierto.
      var vi = card.querySelector('.btn-ver-info');
      if (vi) {
        vi.addEventListener('click', function (ev) {
          ev.preventDefault(); ev.stopPropagation();
          var det = card.querySelector('details');
          if (det) {
            det.open = !det.open;
            vi.textContent = det.open ? 'Ver menos información ▴' : 'Ver toda la información del cliente ▾';
          }
        });
      }
  }
  function wireGlobales() {
    if (wire.__globals) { return; } // los listeners globales se enganchan una sola vez
    wire.__globals = true;
    var ta = document.getElementById('toggle-anteriores');
    if (ta) {
      var alternar = function () {
        modoCompletadas = !modoCompletadas;
        // (15-nov) al volver a la lista, las completadas salen de la página (quedan en memoria y
        // vuelven sin pedir nada si se toca otra vez): con 180 tarjetas puestas, cada toque costaba
        // lo mismo que antes del arreglo
        if (!modoCompletadas) { genComp++; sacarCompletadas(); }
        aplicarAnteriores();
        aplicarTareas();
        reubicarCards(); // el historial se ordena al revés (lo más reciente arriba)
        if (busqActiva()) { aplicarBusqueda(); } // (11-dic) sacarCompletadas se llevó las que calzaban
        window.scrollTo({ top: 0, behavior: 'smooth' });
      };
      ta.addEventListener('click', function () {
        if (ta.__cargando) { return; }
        // (15-nov) las tarjetas de las completadas se traen recién acá: la primera tanda antes de
        // cambiar de modo (con «Cargando…» si hay que pedirla) y el resto detrás
        if (!modoCompletadas && ROWS.length && !completadasListas()) {
          var antes = ta.textContent;
          ta.__cargando = true;
          var aviso = setTimeout(function () { ta.textContent = 'Cargando completadas…'; }, 120);
          cargarCompletadas().catch(function (e) { console.warn('Completadas con error:', e); return false; }).then(function (ok) {
            clearTimeout(aviso);
            ta.__cargando = false;
            // si mientras cargaba se fue a otra pestaña, no se cambia de modo a escondidas
            if (ok && VISTA_ACTUAL !== 'entregas') { aplicarAnteriores(); return; }
            if (!ok) {
              ta.textContent = antes;
              var p = document.getElementById('estado-online');
              if (p) { p.hidden = false; p.textContent = '⚠ Sin conexión: no se pudieron cargar las completadas. Reintenta.'; }
              return;
            }
            alternar();
            seguirCompletadas();
          });
          return;
        }
        alternar();
        if (modoCompletadas) { seguirCompletadas(); }
      });
    }
    // (11-dic) buscador: filtra 200 ms después de la última tecla. Enter busca al tiro y cierra el
    // teclado, Escape o la ✕ borran y vuelven a la lista de antes.
    var bi = document.getElementById('busca-input'), bx = document.getElementById('busca-borrar');
    if (bi) {
      bi.addEventListener('input', function () {
        clearTimeout(BUSCA.timer);
        if (bx) { bx.hidden = !bi.value.length; }
        BUSCA.timer = setTimeout(aplicarBusqueda, 200);
      });
      bi.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter') { ev.preventDefault(); aplicarBusqueda(); bi.blur(); }
        else if (ev.key === 'Escape') { bi.value = ''; aplicarBusqueda(); bi.blur(); }
      });
    }
    if (bx && bi) {
      bx.addEventListener('click', function () { bi.value = ''; aplicarBusqueda(); bi.blur(); });
    }
    // Pinchar el encabezado de un día lo colapsa/expande (delegado, también sirve
    // para las secciones que crea el reagendado).
    var ve = document.querySelector('.vista[data-vista="entregas"]');
    if (ve) {
      ve.addEventListener('click', function (ev) {
        var h = ev.target.closest('.fecha-titulo');
        if (!h) return;
        var sec = h.closest('section[data-fecha]');
        if (sec) { COLAPSADAS[sec.getAttribute('data-fecha')] = sec.classList.toggle('colapsada-dia'); }
      });
    }
    var bp = document.getElementById('barra-pagar');
    if (bp) { bp.querySelector('.btn-pagar').addEventListener('click', abrirModalPago); }
  }

  function irAVista(v) {
    VISTA_ACTUAL = v;
    var btns = document.querySelectorAll('.vista-btn');
    btns.forEach(function (x) { x.classList.toggle('activo', x.getAttribute('data-vista') === v); });
    // (15-nov) la Comisión se arma al abrirla si algo cambió mientras no se miraba
    if (v === 'comision' && comisionSucia) { renderComision(); }
    document.querySelectorAll('.vista').forEach(function (sec) {
      sec.hidden = (sec.getAttribute('data-vista') !== v);
    });
    document.body.classList.toggle('vista-comision', v === 'comision');
    if (v === 'mes') { renderMes(); }
    window.scrollTo(0, 0);
  }

  function wireVistas() {
    document.querySelectorAll('.vista-btn').forEach(function (b) {
      b.addEventListener('click', function () { irAVista(b.getAttribute('data-vista')); });
    });
    // La ganancia de la cabecera abre el mes: es la cifra que uno quiere desarmar cuando
    // la mira, y hasta ahora no llevaba a ninguna parte.
    var g = document.getElementById('ganado-total');
    if (g) {
      g.setAttribute('role', 'button');
      g.setAttribute('tabindex', '0');
      g.setAttribute('title', 'Ver el detalle del mes');
      g.addEventListener('click', function () { irAVista('mes'); });
      g.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); irAVista('mes'); }
      });
    }
    var sel = document.getElementById('mes-select');
    if (sel) {
      sel.addEventListener('change', function () { mesElegido = sel.value; renderMes(); });
    }
    // (19-nov) «Ver clientes perdidos»: abre y cierra la lista al pie de Entregas
    var pp = document.getElementById('perdidos-pie');
    if (pp) {
      pp.addEventListener('click', function (ev) {
        var vb = ev.target && ev.target.closest ? ev.target.closest('[data-volver]') : null;
        if (vb) { volverALista(vb.getAttribute('data-volver')); avisoDeshacer('↩ Volvió a la lista', null); return; }
        var b = ev.target && ev.target.closest ? ev.target.closest('[data-acc="ver-perdidos"]') : null;
        if (!b) { return; }
        perdidosAbierto = !perdidosAbierto;
        pintarPerdidos();
        if (perdidosAbierto && pp.scrollIntoView) { pp.scrollIntoView({ block: 'start', behavior: 'smooth' }); }
      });
    }
  }

  function revelar() {
    var m = document.querySelector('main'); if (m) { m.classList.add('listo'); }
    document.body.classList.add('listo');
    var sk = document.getElementById('skel'); if (sk) { sk.hidden = true; }
    setHeaderH();
    // (15-nov) la muestra invisible de tarjeta «Falta cobrar» ya cumplió (ver #precalentar en el HTML)
    setTimeout(function () { var pc = document.getElementById('precalentar'); if (pc && pc.parentNode) { pc.parentNode.removeChild(pc); } }, 2500);
  }

  setHeaderH();
  window.addEventListener('resize', setHeaderH);
  // Pintura inicial con META (bajo el velo) para que, si la red tarda, lo que se
  // revele ya esté lo más correcto posible. El velo se levanta en done() tras el fetch.
  // (15-nov) la selección de comisiones se lee al partir: la pestaña se arma recién al abrirla
  if (comDesel === null) { comDesel = new Set(loadSel() || []); }
  pintarTodo(); reubicarCards(); actualizarProgreso(); aplicarAnteriores(); refrescarComision();
  pintarTareas(); aplicarTareas();
  setTimeout(function () { if (!CARGADO) { setActualizado('La base no responde…'); } revelar(); }, 10000); // fallback si la red no responde
  var hp = document.getElementById('hdr-pub');
  if (hp) { hp.addEventListener('click', function () { abrirModalPublicidad(); }); }
  wireVistas();
  wire();
  wireTareas();
  /*@NUEVO:init@*/
  load();
  loadTareas();
})();
</script>"""


# ── VISTA PREVIA de la página única del repartidor (24-nov-2026) ─────────────────────────────────
# La misma página con lo nuevo: sale aparte en listado-nuevo.html y la sirve el portero de la app del equipo en
# equipo.destaperapido.cl/<clave>/nuevo/entregas/. listado.html (la de siempre) sale IDÉNTICA: los huecos
# /*@NUEVO:x@*/ de SCRIPT_ESTADO se borran enteros (con su línea) y no se agrega CSS.
RE_HUECO_NUEVO = re.compile(r"^[ \t]*/\*@NUEVO:(\w+)@\*/\n", re.M)
NUEVO_CSS = r"""  /* ===== VISTA PREVIA: página única del repartidor (24-nov-2026). Solo en listado-nuevo.html ===== */
  /* (11-dic-2026) confirmar la entrega para los trabajadores */
  .nv-conf { display:flex; align-items:center; gap:8px; }
  .nv-conf .nv-conf-btn { flex:1 1 auto; min-height:48px; font-size:16px; }
  .nv-conf[hidden] { display:none; }
  .nv-conf-btn { min-height:40px; padding:0 14px; border-radius:10px; border:1.5px solid #1F5AA8; background:#EFF6FF;
    color:#1F5AA8; font:inherit; font-weight:700; font-size:14px; cursor:pointer; }
  .nv-conf-ok { flex:1 1 auto; min-width:0; font-size:13px; font-weight:600; color:#15803D; background:#F0FDF4; border-radius:8px; padding:6px 10px; }
  .nv-conf-quitar { flex:none; min-height:40px; padding:0 10px; border-radius:8px; border:1px solid #CBD5E1; background:#fff; color:#475569;
    font:inherit; font-size:13px; cursor:pointer; }
  .nv-conf-modal textarea { width:100%; box-sizing:border-box; font:inherit; font-size:16px; padding:10px; border:1.5px solid #CBD5E1;
    border-radius:10px; margin:4px 0 10px; resize:vertical; }
  .nv-conf-et { display:block; font-weight:700; font-size:14px; margin-top:6px; }
  .nv-conf-err { color:#B91C1C; font-size:14px; margin:0 0 8px; }
  body.nv { padding-bottom:calc(72px + env(safe-area-inset-bottom)); }
  /* (30-nov-2026) cabecera más simple («siento que son muchas cosas»): ver nuevoIniciar y nuevoGanado */
  body.nv .hdr-row { position:relative; display:block; }
  body.nv .hdr-row h1 { padding-right:120px; }
  body.nv .hdr-pub { position:absolute; top:-4px; right:0; min-height:32px; }
  .nv-linea { margin-top:8px; font-size:15px; font-weight:600; }
  .nv-hoy { font-weight:800; }
  .nv-hoy:not(:empty)::after { content:" · "; font-weight:600; }
  .nv-plata { margin-top:12px; }
  .nv-fila { display:flex; align-items:center; justify-content:space-between; gap:10px; margin-bottom:6px; }
  .nv-act { font-size:13px; opacity:.8; text-align:right; }
  body.nv header .ganado { display:block; margin:0; font-size:15px; font-weight:600; opacity:1; line-height:1.25; }
  body.nv header .ganado b { font-size:24px; font-weight:800; }
  body.nv header .ganado::after { content:" ›"; opacity:.75; font-weight:700; }
  body.nv header .ganado.nv-sin-ir { cursor:default; }
  body.nv header .ganado.nv-sin-ir::after { content:none; }
  .nv-que { opacity:.92; }
  .nv-chip { flex:none; display:inline-flex; align-items:center; gap:4px; min-height:36px; margin:0; padding:0 12px;
    background:rgba(255,255,255,.14); border:1px solid rgba(255,255,255,.4); color:#fff; border-radius:999px; font:inherit;
    font-size:14px; font-weight:700; cursor:pointer; }
  .nv-barra { display:flex; height:8px; margin:10px 0 8px; border-radius:4px; overflow:hidden; background:rgba(255,255,255,.25); }
  .nv-barra:empty { display:none; }
  .nv-barra i { display:block; height:100%; }
  .nv-leyenda { display:flex; flex-wrap:wrap; gap:4px 16px; font-size:14px; font-weight:600; }
  .nv-leyenda:empty { display:none; }
  .nv-l { display:inline-flex; align-items:center; gap:6px; }
  .nv-l::before { content:""; flex:none; width:9px; height:9px; border-radius:50%; }
  .nv-l.por::before { background:rgba(255,255,255,.7); }
  .nv-l.per { color:#FECACA; }
  .nv-l.per::before { background:#EF4444; }
  .nv-l.amar::before { background:#FACC15; }
  .nv-l.verde::before { background:#4ADE80; }
  .nv-leyenda.col { flex-direction:column; gap:3px; }
  .nv-total { padding-left:15px; color:#CBD5E1; font-size:14px; font-weight:600; }
  .nv-men-resumen { background:#fff; border:1px solid var(--linea); border-radius:14px; padding:12px 14px; margin:2px 0 12px; }
  .nv-men-resumen p { margin:0; font-size:15px; line-height:1.4; }
  .nv-men-resumen p + p { margin-top:8px; }
  .nv-men-resumen p.amar { color:#854D0E; }
  .nv-men-resumen p.suave { font-size:14px; color:#475569; }
  .nv-men-ver { display:grid; grid-template-columns:1fr 1fr; gap:4px; padding:4px; background:#E2E8F0; border-radius:12px; margin:0 0 12px; }
  .nv-men-ver button { min-height:44px; border:0; border-radius:9px; background:none; font:inherit; font-size:15px; font-weight:700; color:#475569; cursor:pointer; }
  .nv-men-ver button.on { background:#fff; color:var(--azul); box-shadow:0 1px 3px rgba(15,23,42,.15); }
  .nv-men-ver button.amar.on { color:#854D0E; }
  .nv-suave { opacity:.92; font-weight:700; }
  .nv-tag { border-radius:6px; padding:1px 7px; font-weight:800; }
  .nv-tag.rojo { background:#DC2626; color:#fff; }
  .nv-tag.amarillo { background:#FACC15; color:#422006; }
  /* la publicidad, una píldora chica arriba a la derecha (la miniatura y el detalle siguen en su ventana) */
  body.nv .hdr-pub { flex-direction:row; gap:6px; min-height:36px; padding:0 12px; border-radius:999px;
    background:rgba(255,255,255,.14); border:1px solid rgba(255,255,255,.4); }
  body.nv .hdr-pub-img, body.nv .hdr-pub-lbl { display:none; }
  body.nv .hdr-pub::before { content:"📣"; font-size:15px; }
  body.nv .hdr-pub-monto { background:none; padding:0; font-size:14px; color:#FEF3C7; }
  body.nv .hdr-pub-monto.al-dia { background:none; color:#fff; }
  /* las pestañas Entregas / Comisión / Mes, un selector liviano en vez de tres botones grandes */
  body.nv .vistas { gap:4px; padding:4px; background:#E2E8F0; border-radius:12px; }
  body.nv .vista-btn { min-height:44px; padding:6px 8px; border:0; background:none; color:#475569; font-size:15px; border-radius:9px; }
  body.nv .vista-btn.activo { background:#fff; color:var(--azul); box-shadow:0 1px 3px rgba(15,23,42,.15); }
  /* «Ver completadas» como enlace, no como otra caja (en su modo sigue siendo el botón fijo de abajo) */
  body.nv .ver-anteriores:not(.modo-activo) { border:0; background:none; color:var(--azul); margin:0 0 4px; padding:8px; min-height:44px; }
  /* (11-dic-2026, Alejandro: «que no ocupe tanto espacio esos 3 botones... solo con un icono») solo dibujos, 56 px.
     Los mismos de la app del equipo: Entregas, Limpiezas y retiros, Baños en terreno y Mapa */
  .nv-nav { position:fixed; left:0; right:0; bottom:0; z-index:25; display:grid; grid-template-columns:repeat(4,1fr);
    background:#fff; border-top:1px solid #CBD5E1; box-shadow:0 -2px 12px rgba(15,23,42,.07); padding-bottom:env(safe-area-inset-bottom); }
  .nv-nav a { min-height:62px; display:flex; flex-direction:column; align-items:center; justify-content:center; color:#64748B; text-decoration:none; }
  .nv-nav .ico { width:32px; height:32px; }
  .nv-nav .nv-t { display:block; margin-top:2px; font-size:11.5px; font-weight:700; line-height:1.1; color:#64748B; white-space:nowrap; }
  .nv-nav a.on .nv-t { color:var(--azul); }
  .nv-nav a:not(.on) .ico-color { opacity:.6; filter:saturate(.75); }
  .nv-nav .ico .ib { fill:var(--ico,#1E5AA8); stroke:#fff; stroke-width:1.6; }
  .nv-nav .ico .is { stroke:#fff; fill:none; }
  .nv-nav .ico .isf { fill:#fff; stroke:none; }
  .nv-nav a.on { color:var(--ico,var(--azul)); background:#EFF6FF; box-shadow:inset 0 3px 0 var(--ico,var(--azul)); }
  body.nv .barra-pagar { bottom:calc(66px + env(safe-area-inset-bottom)); }
  body.nv .ver-anteriores.modo-activo { bottom:calc(78px + env(safe-area-inset-bottom)); }
  body.nv .modo-titulo { bottom:150px; }
  .nv-velo { position:fixed; inset:0; z-index:60; background:rgba(15,23,42,.55); display:flex; align-items:flex-end; }
  .nv-hoja { width:100%; max-width:560px; margin:0 auto; background:#fff; border-radius:18px 18px 0 0; box-sizing:border-box;
    padding:18px 16px calc(22px + env(safe-area-inset-bottom)); display:flex; flex-direction:column; gap:10px; color:var(--tinta); }
  .nv-hoja-cab { display:flex; justify-content:space-between; align-items:center; }
  .nv-hoja-cab h2 { margin:0; font-size:21px; font-weight:800; }
  .nv-cerrar { border:0; background:#F1F5F9; border-radius:10px; width:42px; height:42px; font-size:18px; cursor:pointer; }
  .nv-op { text-align:left; border:1px solid #CBD5E1; background:#fff; border-radius:14px; padding:12px 14px; font:inherit;
    display:flex; flex-direction:column; gap:3px; cursor:pointer; color:inherit; }
  .nv-op.on { border:3px solid var(--azul); background:#EFF6FF; }
  .nv-op-t { display:flex; justify-content:space-between; font-size:18px; font-weight:800; }
  .nv-op.on .nv-op-t { color:var(--azul); }
  .nv-op-v { font-size:15px; font-weight:700; color:#15803D; }
  .nv-op-d { font-size:15px; color:#475569; }
  .nv-op-d .rojo { color:#B91C1C; }
  .nv-op-d .amar { color:#A16207; }
  .nv-men-tit { display:flex; justify-content:space-between; align-items:baseline; margin:14px 2px 8px; font-size:14px;
    font-weight:800; letter-spacing:.4px; color:#475569; }
  .nv-men-ayuda { color:var(--gris); font-size:14px; margin:-2px 2px 10px; }
  .nv-men-vacio { color:var(--gris); text-align:center; padding:30px 10px; }
  .nv-tar { background:#fff; border:1px solid var(--linea); border-radius:16px; padding:12px 14px; margin-bottom:10px;
    display:flex; flex-direction:column; gap:6px; }
  .nv-tar.rev { background:#FEFCE8; border-color:#FDE68A; }
  .nv-tar-cab { display:flex; justify-content:space-between; gap:8px; font-size:17px; }
  .nv-tar-m { color:#166534; white-space:nowrap; }
  .nv-tar-m span { font-size:13px; color:#475569; font-weight:600; }
  .nv-tar-d { font-size:15px; color:#475569; }
  .nv-tar-acc { display:grid; grid-template-columns:1fr 1fr; gap:8px; margin-top:2px; }
  .nv-tar-acc.uno { grid-template-columns:1fr; }
  .nv-b { min-height:46px; border-radius:12px; display:flex; align-items:center; justify-content:center; font-size:16px;
    font-weight:800; text-decoration:none; }
  .nv-b.verde { background:#15803D; color:#fff; }
  .nv-b.wa { background:#25D366; color:#fff; }
  .nv-b.blanco { background:#fff; color:#0F172A; border:1px solid #CBD5E1; font-weight:700; }
  .nv-b-txt { display:flex; align-items:center; justify-content:center; min-height:44px; color:#B91C1C; font-size:15px; font-weight:700; text-decoration:none; }
"""
NUEVO_JS = r"""  // ====================== VISTA PREVIA: PÁGINA ÚNICA DEL REPARTIDOR (24-nov-2026) ======================
  /* Solo existe en listado-nuevo.html, que el portero sirve en equipo.destaperapido.cl/<clave>/nuevo/entregas/.
     Suma, sin cambiar lo de siempre:
      - abajo la barra Entregas · Limpiezas y retiros · Mapa (las otras dos son la oficina, /<clave>/nuevo/);
      - arriba la plata del período (verde cobrado, gris por cobrar, rojo perdido) y el chip para elegir Esta semana,
        Este mes (por defecto), Todo o Arriendos mensuales;
      - Arriendos mensuales: lo que entra cada mes por los baños de 1 mes o más (las reglas de logica.js de la oficina)
        y los que terminaron sin que nadie anotara nada, en amarillo con Sigue o Se retiró;
      - al marcar Entregado (el mismo día), el punto GPS del baño, si la ficha no traía uno exacto.
     El 5% de Alejandro en las renovaciones no es oficial: solo lo ve él (el portero pone window.__NV__.cinco). */
  var NV = { conf: null, clave: '', periodo: 'mes', guardado: 'mes', men: null, cargando: null, pv: null, cinco: !!((window.__NV__ || {}).cinco) };
  var NV_NOMBRE = { semana: 'Esta semana', mes: 'Este mes', todo: 'Todo', mensuales: 'Arriendos mensuales' };
  var NV_MES_AB = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];
  function nvBase() { return '/' + NV.clave + '/'; }
  function nvFecha(iso) { var p = String(iso || '').split('-'); return p.length === 3 ? (+p[2]) + ' ' + NV_MES_AB[+p[1] - 1] : ''; }
  function nvBanos(n) { return n + (n === 1 ? ' baño' : ' baños'); }
  function nvRango(p) {
    var hoy = todayISO();
    if (p === 'semana') {
      var d = dateDe(hoy), lun = (d.getDay() + 6) % 7;
      return [isoOf(new Date(d.getFullYear(), d.getMonth(), d.getDate() - lun, 12)), isoOf(new Date(d.getFullYear(), d.getMonth(), d.getDate() - lun + 6, 12))];
    }
    if (p === 'mes') { return [hoy.slice(0, 7) + '-01', hoy.slice(0, 7) + '-31']; }
    return ['', '9999-12-31'];
  }
  // la plata del período: lo mismo que suma la vista del Mes (sin las eliminadas) y los clientes perdidos aparte
  function nvSumas(p) {
    var r = nvRango(p), o = { cob: 0, por: 0, per: 0, nper: 0 };
    Object.keys(META).forEach(function (id) {
      if (eliminadoDe(id)) { return; }
      var f = fechaDe(id) || '';
      if (p !== 'todo' && (!f || f < r[0] || f > r[1])) { return; }
      var mto = META[id].monto || 0;
      if (cobradoDe(id)) { o.cob += mto; } else { o.por += mto; }
    });
    perdidos().forEach(function (x) { if (p === 'todo' || (x.fecha >= r[0] && x.fecha <= r[1])) { o.per += x.monto; o.nper++; } });
    return o;
  }
  function nvBarra(partes) {
    var tot = partes.reduce(function (s, x) { return s + x[0]; }, 0);
    if (!tot) { return ''; }
    return partes.map(function (x) { return x[0] > 0 ? '<i style="width:' + (100 * x[0] / tot).toFixed(1) + '%;background:' + x[1] + '"></i>' : ''; }).join('');
  }
  /* (30-nov-2026, más simple a pedido de Alejandro: «siento que son muchas cosas») La plata del período en tres
     piezas: la cifra grande (lo cobrado, toca y abre el Mes) con el período al lado, la barra, y debajo una sola línea
     con lo que falta y lo perdido, cada uno con el punto del color de su tramo en la barra. Sin dibujos ni etiquetas. */
  function nuevoGanado(el) {
    if (!NV.clave) { return; }
    var chip = document.getElementById('nv-chip'), barra = document.getElementById('nv-barra'), hoyEl = document.getElementById('nv-hoy');
    var ley = document.getElementById('nv-leyenda') || { innerHTML: '' };
    if (chip) { chip.innerHTML = escapeHtml(NV_NOMBRE[NV.periodo]) + ' <span aria-hidden="true">▾</span>'; }
    el.classList.toggle('nv-sin-ir', NV.periodo === 'mensuales');
    if (ley.classList) { ley.classList.toggle('col', NV.periodo === 'mensuales'); }
    if (NV.periodo === 'mensuales') {
      var m = NV.men;
      if (!m) {
        el.innerHTML = '<span class="nv-suave">Sumando los arriendos…</span>';
        ley.innerHTML = '';
        if (barra) { barra.innerHTML = ''; }
      } else {
        if (barra) { barra.innerHTML = nvBarra([[m.act.m, '#4ADE80'], [m.rev.m, '#FACC15']]); }
        // (30-nov-2026, Alejandro: «esos 7 millones y esos 3 millones, ¿qué diferencia son? no se entiende») la cifra
        // grande es lo de los arriendos vigentes; lo amarillo, los que se acabaron sin que nadie anotara si siguen
        el.innerHTML = '<b>' + clp(m.act.m) + '</b> <span class="nv-que">al mes</span>';
        // (30-nov-2026, Alejandro) una cifra por línea, y bajo los vigentes, en gris, el total si siguen todos los por confirmar
        ley.innerHTML = '<span class="nv-l verde">' + nvBanos(m.act.b) + ' vigentes' + (NV.cinco ? ' · tu 5% ' + clp(m.act.c) : '') + '</span>' +
          (m.rev.n ? '<span class="nv-total">Si siguen los por confirmar, ' + clp(m.act.m + m.rev.m) + '</span>' +
            '<span class="nv-l amar">' + clp(m.rev.m) + ' por confirmar (' + m.rev.n + ')</span>' : '');
      }
      if (hoyEl) { hoyEl.innerHTML = ''; }
      return;
    }
    var o = nvSumas(NV.periodo);
    if (barra) { barra.innerHTML = nvBarra([[o.cob, '#4ADE80'], [o.por, 'rgba(255,255,255,.55)'], [o.per, '#EF4444']]); }
    el.innerHTML = '<b>' + clp(o.cob) + '</b> <span class="nv-que">cobrado</span>';
    ley.innerHTML = '<span class="nv-l por">' + clp(o.por) + ' por cobrar</span>' +
      (o.nper ? '<span class="nv-l per">' + clp(o.per) + ' perdidos (' + o.nper + ')</span>' : '');
    if (hoyEl) {
      var hoy = todayISO(), n = 0, ok = 0;
      Object.keys(META).forEach(function (id) { if (!eliminadoDe(id) && fechaDe(id) === hoy) { n++; if (entregadoDe(id)) { ok++; } } });
      var canc = perdidos().filter(function (x) { return x.fecha === hoy; }).length;
      hoyEl.innerHTML = (n ? 'Hoy ' + ok + ' de ' + n + (n === 1 ? ' entregado' : ' entregados') : (canc ? 'Hoy' : '')) +
        (canc ? (n ? ' · ' : ' ') + '<span class="nv-tag rojo">' + canc + (canc === 1 ? ' cancelado' : ' cancelados') + '</span>' : '');
    }
  }
  function nvElegirPeriodo() {
    var fila = function (p) {
      var on = p === NV.periodo, det;
      if (p === 'mensuales') {
        det = NV.men
          ? '<span class="nv-op-v">🔁 ' + clp(NV.men.act.m) + ' entra cada mes</span><span class="nv-op-d">' + nvBanos(NV.men.act.b) + ' de 1 mes o más' +
            (NV.men.rev.n ? ' · <b class="amar">⚠ ' + NV.men.rev.n + ' sin confirmar</b>' : '') + '</span>'
          : '<span class="nv-op-d">Lo que entra cada mes por los baños de 1 mes o más</span>';
      } else {
        var o = nvSumas(p);
        det = '<span class="nv-op-v">💰 ' + clp(o.cob) + ' cobrado</span><span class="nv-op-d">⏳ ' + clp(o.por) + ' por cobrar' +
          (o.nper ? ' · <b class="rojo">✕ ' + clp(o.per) + ' perdidos (' + o.nper + ')</b>' : '') + '</span>';
      }
      return '<button type="button" class="nv-op' + (on ? ' on' : '') + '" data-p="' + p + '"><span class="nv-op-t">' + (p === 'mensuales' ? '🔁 ' : '') +
        NV_NOMBRE[p] + (on ? '<span>✓</span>' : '') + '</span>' + det + '</button>';
    };
    var velo = document.createElement('div');
    velo.className = 'nv-velo';
    velo.innerHTML = '<div class="nv-hoja" role="dialog" aria-modal="true" aria-label="Qué quieres ver"><div class="nv-hoja-cab"><h2>📅 ¿Qué quieres ver?</h2>' +
      '<button type="button" class="nv-cerrar" aria-label="Cerrar">✕</button></div>' + ['semana', 'mes', 'todo', 'mensuales'].map(fila).join('') + '</div>';
    document.body.appendChild(velo);
    velo.addEventListener('click', function (ev) {
      var b = ev.target.closest ? ev.target.closest('[data-p]') : null;
      if (b) { nvPeriodo(b.getAttribute('data-p')); }
      if (b || ev.target === velo || (ev.target.closest && ev.target.closest('.nv-cerrar'))) { velo.remove(); }
    });
  }
  function nvPeriodo(p) {
    NV.periodo = p;
    if (p === 'mensuales') {
      irAVista('mensuales');
      nvMensuales();
    } else {
      NV.guardado = p;
      try { localStorage.setItem('nv_periodo', p); } catch (e) { /* modo privado */ }
      if (VISTA_ACTUAL === 'mensuales') { irAVista('entregas'); }
    }
    nvMarcarNav();
    actualizarGanado();
  }
  // ---- Arriendos mensuales: los datos de la oficina (las mismas reglas de logica.js) ----
  function nvPV() {
    if (window.PV && window.PV.servicio) { return Promise.resolve(window.PV); }
    if (!NV.pv) {
      NV.pv = new Promise(function (ok, no) {
        var s = document.createElement('script');
        s.src = nvBase() + 'logica.js?v=4';
        s.onload = function () { if (window.PV && window.PV.servicio) { ok(window.PV); } else { NV.pv = null; no(new Error('No cargaron las reglas')); } };
        s.onerror = function () { NV.pv = null; no(new Error('No cargaron las reglas')); };
        document.head.appendChild(s);
      });
    }
    return NV.pv;
  }
  function nvCalcular(D, PV) {
    var est = {}, tar = {}, evs = {};
    (D.estados || []).forEach(function (x) { est[x.id] = x; });
    (D.tareas || []).forEach(function (x) { tar[x.id] = x; });
    (D.eventos || []).forEach(function (x) { (evs[x.entrega_id] = evs[x.entrega_id] || []).push(x); });
    var nuevaSuma = function () { return { m: 0, c: 0, n: 0, b: 0, lista: [] }; };
    var out = { act: nuevaSuma(), rev: nuevaSuma(), hoy: D.hoy };
    (D.filas || []).forEach(function (f) {
      if (!esDeEstaVista(f)) { return; }
      var s = PV.servicio(f, est[f.id], tar, evs[f.id] || [], D.hoy);
      if (!s || (s.grupo !== 'activo' && s.grupo !== 'revisar')) { return; }
      if (!(PV.esLargo([s.periodo, s.notas, s.servicioTexto].join(' ')) || (s.duracion || 0) >= 28)) { return; }
      var e = f.data || {}, pago = e.pago || {};
      var monto = Number(pago.monto) || 0;
      // lo que se paga cada mes es el arriendo, sin el flete (el flete se cobra una vez)
      var fm = /flete[^$\d]*\$?\s*([\d.]+)/i.exec(String(pago.detalle_neto || e.detalle || ''));
      var conIva = pago.con_factura === true || (pago.con_factura == null && !!(e.factura || {}).requiere);
      var flete = fm ? Number(fm[1].replace(/\./g, '')) : 0;
      if (conIva) { flete = Math.round(flete * 1.19); }
      var mensual = Math.max(0, monto - flete);
      var neto = conIva ? Math.round(mensual / 1.19) : mensual;
      var propio = e.origen === 'propio';
      var g = s.grupo === 'revisar' ? out.rev : out.act;
      var x = { id: s.id, cliente: s.cliente, lugar: s.lugar, banos: s.cantidad || 1, fin: s.fin, tel: s.telefono, mensual: mensual,
        cinco: propio ? 0 : Math.round(neto * 0.05), propio: propio, sinMonto: !monto };
      g.lista.push(x); g.m += mensual; g.c += x.cinco; g.n++; g.b += x.banos;
    });
    out.rev.lista.sort(function (a, b) { return String(b.fin || '').localeCompare(String(a.fin || '')); });
    out.act.lista.sort(function (a, b) { return String(a.fin || '9999').localeCompare(String(b.fin || '9999')); });
    return out;
  }
  function nvCargarMensuales() {
    if (NV.cargando) { return NV.cargando; }
    var datos = fetch(nvBase() + 'api/datos', { headers: { accept: 'application/json' }, cache: 'no-store' })
      .then(function (r) { if (!r.ok) { throw new Error('La oficina no respondió'); } return r.json(); });
    NV.cargando = Promise.all([nvPV(), datos]).then(function (x) {
      NV.men = nvCalcular(x[1], x[0]); NV.cargando = null; return NV.men;
    }, function (e) { NV.cargando = null; throw e; });
    return NV.cargando;
  }
  function nvTel(t) {
    var d = soloDigitosJS(t || '');
    if (d.length === 8) { d = '569' + d; } else if (d.length === 9 && d.charAt(0) === '9') { d = '56' + d; }
    return d.length >= 11 ? d : '';
  }
  function nvPintarMensuales() {
    var sec = document.getElementById('nv-men'), m = NV.men;
    if (!sec || !m) { return; }
    var ir = function (accion, id) { return nvBase() + 'nuevo/#' + accion + '=' + encodeURIComponent(id); };
    var tarjeta = function (x, rev) {
      var tel = nvTel(x.tel);
      var msj = 'Hola, ¿cómo está? Le escribo por el baño en ' + (x.lugar || 'su dirección') + '.' +
        (x.fin ? ' El arriendo termina el ' + nvFecha(x.fin) + '.' : '') + ' ¿Lo quiere seguir usando otro mes?';
      var acc = rev
        ? '<a class="nv-b verde" href="' + ir('renovo', x.id) + '">✓ Sigue</a><a class="nv-b blanco" href="' + ir('retirado', x.id) + '">Se retiró</a>'
        : (tel ? '<a class="nv-b wa" href="https://wa.me/' + tel + '?text=' + encodeURIComponent(msj) + '" target="_blank" rel="noopener">' + WA_SVG + ' Preguntar</a>' : '') +
          '<a class="nv-b blanco" href="' + ir('renovo', x.id) + '">🔁 Extender</a>';
      return '<div class="nv-tar' + (rev ? ' rev' : '') + '"><div class="nv-tar-cab"><b>' + escapeHtml(x.cliente) + '</b><b class="nv-tar-m">' +
        (x.sinMonto ? '<span>sin monto</span>' : clp(x.mensual) + '<span> /mes</span>') + '</b></div>' +
        '<div class="nv-tar-d">📍 <b>' + escapeHtml(x.lugar || 'Sin dirección') + '</b> · ' + nvBanos(x.banos) +
        (x.fin ? ' · ' + (rev ? 'terminó el ' : 'termina el ') + nvFecha(x.fin) : '') + (x.propio ? ' · Cliente propio' : '') + '</div>' +
        '<div class="nv-tar-acc' + (tel || rev ? '' : ' uno') + '">' + acc + '</div>' +
        // (30-nov-2026, Alejandro: «si quiero sacar algún vigente porque canceló antes») la misma hoja de «Se retiró»
        // de la oficina: pide el día y deja de contar en los vigentes, en los baños en terreno y en las limpiezas
        (rev ? '' : '<a class="nv-b-txt" href="' + ir('retirado', x.id) + '">¿Canceló antes? Marcar como retirado</a>') + '</div>';
    };
    var ver = (NV.menVer === 'rev' && m.rev.n) ? 'rev' : 'act';
    // «¿ese mensual es el del primer mes o desde el segundo?» (Alejandro): es lo de cada mes SIN el flete. El primer mes
    // se paga eso más el flete (ej. Valentina, $226.100 el primer mes y $190.400 los siguientes)
    var h = '<div class="nv-men-resumen"><p><b>' + clp(m.act.m) + ' al mes</b> pagan los ' + m.act.n + (m.act.n === 1 ? ' arriendo vigente' : ' arriendos vigentes') +
      ' (' + nvBanos(m.act.b) + ').</p><p class="suave">Es lo que paga cada uno al mes, sin el flete. El primer mes pagan además el flete, que se cobra una sola vez.</p>' +
      (m.rev.n ? '<p class="amar"><b>' + m.rev.n + (m.rev.n === 1 ? ' arriendo terminó' : ' arriendos terminaron') + '</b> y nadie anotó si siguen. Si siguen, son ' +
        clp(m.rev.m) + ' más al mes, en total ' + clp(m.act.m + m.rev.m) + '.</p>' : '') + '</div>';
    if (m.rev.n) {
      h += '<div class="nv-men-ver" role="tablist">' +
        '<button type="button" role="tab" data-men="act" aria-selected="' + (ver === 'act') + '" class="' + (ver === 'act' ? 'on' : '') + '">Vigentes · ' + m.act.n + '</button>' +
        '<button type="button" role="tab" data-men="rev" aria-selected="' + (ver === 'rev') + '" class="amar' + (ver === 'rev' ? ' on' : '') + '">¿Siguen? · ' + m.rev.n + '</button></div>';
    }
    if (ver === 'rev') {
      h += '<p class="nv-men-ayuda">Se acabó el plazo y nadie anotó si siguen. Toca Sigue o Se retiró.</p>' + m.rev.lista.map(function (x) { return tarjeta(x, true); }).join('');
    } else {
      h += m.act.lista.length ? m.act.lista.map(function (x) { return tarjeta(x, false); }).join('') : '<p class="nv-men-vacio">No hay arriendos de 1 mes o más.</p>';
    }
    h += '<p class="nv-men-ayuda">Cambia solo cuando se anota que alguien renovó o se retiró.' +
      (NV.cinco ? ' Tu 5% es solo para mirar. Todavía no es oficial y no cuenta los clientes propios del repartidor.' : '') + '</p>';
    sec.innerHTML = h;
    sec.onclick = function (ev) {
      var b = ev.target && ev.target.closest ? ev.target.closest('[data-men]') : null;
      if (!b) { return; }
      NV.menVer = b.getAttribute('data-men');
      nvPintarMensuales();
    };
  }
  function nvMensuales() {
    var sec = document.getElementById('nv-men');
    if (!sec) { return; }
    if (NV.men) { nvPintarMensuales(); } else { sec.innerHTML = '<p class="nv-men-vacio">Sumando los arriendos…</p>'; }
    nvCargarMensuales().then(function () { nvPintarMensuales(); actualizarGanado(); }, function (e) {
      if (!NV.men) { sec.innerHTML = '<p class="nv-men-vacio">No pude traer los arriendos. ' + escapeHtml(e.message || '') + '</p>'; }
    });
  }
  // ---- (11-dic-2026) la entrega pasa a los trabajadores solo cuando el repartidor la confirma ----
  // Alejandro: «¿no será mejor que el repartidor confirme la entrega y se suba a la página de los trabajadores,
  // adjuntando la dirección exacta?». Muchos clientes cambian la fecha o cancelan por WhatsApp y la ficha no se entera.
  // Se anota como nota «CONFIRMADO ENTREGA» con la fecha de la entrega. Si después cambia el día, vuelve a pedir confirmar.
  function nvConfKey(id) { return id + '|' + (fechaDe(id) || ''); }
  function nvCargarConf() {
    return fetch(nvBase() + 'api/confirmadas', { cache: 'no-store' }).then(function (r) { return r.json(); }).then(function (j) {
      if (!j || !j.ok) { return; }
      NV.conf = {};
      (j.confirmadas || []).forEach(function (c) { NV.conf[c.entrega_id + '|' + c.fecha] = c; });
      document.querySelectorAll('.card-wrap[data-id]').forEach(nvConfCard);
    }).catch(function () { /* sin la lista no se muestra el botón */ });
  }
  // (11-dic-2026, Alejandro) donde decía «✓ Cliente contactado» ahora va el botón «🚚 Mandar al repartidor»:
  // contactado (o sin teléfono, o ya reagendado) se manda con dirección exacta y un comentario, los dos opcionales.
  function nvConfCard(card) {
    if (!NV.conf || !card) { return; }
    var id = card.getAttribute('data-id'), est = estadoDe(id);
    var crow = card.querySelector('.contacto-row'), cbtn = card.querySelector('.btn-contacto');
    if (!crow) { return; }
    var caja = crow.querySelector('.nv-conf');
    if (!caja) { caja = document.createElement('div'); caja.className = 'nv-conf'; crow.appendChild(caja); }
    var fAct = fechaDe(id), fOrig = card.getAttribute('data-fecha');
    var reag = !!(fAct && fOrig && fAct !== fOrig);
    var tel = (META[id] && META[id].tel) || '';
    var listo = (est === 'pendiente' || est === 'pagado-pendiente') && !eliminadoDe(id)
      && !pendienteReagendar(id) && !faltaActualizarFecha(id) && (contactadoDe(id) || !tel || reag);
    caja.hidden = !listo;
    if (cbtn) { cbtn.hidden = listo; }
    if (listo) { crow.hidden = false; }
    var c = listo ? NV.conf[nvConfKey(id)] : null;
    var hint = card.querySelector('.estado-hint');
    if (hint && listo) {
      hint.textContent = c ? '🚚 Mandado al repartidor · listo para entregar' : '🟢 Cliente contactado · falta mandarlo al repartidor';
      hint.hidden = false;
    }
    if (!listo) { return; }
    var html = c
      ? '<span class="nv-conf-ok">' + (c.indicacion ? '📌 ' + escapeHtml(c.indicacion) : '✓ Ya le aparece en su página') + '</span>'
        + '<button type="button" class="nv-conf-quitar" data-nv-desconf="' + escapeHtml(id) + '">Quitar</button>'
      : '<button type="button" class="nv-conf-btn" data-nv-conf="' + escapeHtml(id) + '">🚚 Mandar al repartidor</button>';
    if (caja.getAttribute('data-html') !== html) { caja.innerHTML = html; caja.setAttribute('data-html', html); }
  }
  function nvPost(ruta, cuerpo) {
    return fetch(nvBase() + 'api/' + ruta, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(cuerpo) })
      .then(function (r) { return r.json().then(function (j) { if (!r.ok || !j.ok) { throw new Error(j.error || 'no se pudo guardar'); } return j; }); });
  }
  function nvConfirmar(id) {
    var card = qCard(id);
    if (!card) { return; }
    var dirEl = card.querySelector('.resumen-sub .dir');
    var dir0 = dirEl ? dirEl.textContent.replace(/^\s*📍\s*/, '').trim() : '';
    var cli = card.querySelector('.cliente'), f = fechaDe(id);
    var bg = document.createElement('div');
    bg.className = 'modal-bg';
    bg.innerHTML = '<div class="modal nv-conf-modal"><button type="button" class="modal-x" aria-label="Cerrar">✕</button>'
      + '<h3>🚚 Mandar al repartidor</h3>'
      + '<p class="modal-sub"><b>' + escapeHtml(cli ? cli.textContent : 'Cliente') + '</b> · ' + escapeHtml(fechaLarga(f)) + '</p>'
      + '<p class="modal-sub">Antes, confirma con el cliente que sigue en pie para ese día. Recién ahí le aparece en su página.</p>'
      + '<label class="nv-conf-et" for="nv-conf-dir">Dirección exacta (si no la tenemos)</label>'
      + '<textarea id="nv-conf-dir" rows="2" placeholder="Calle, número, comuna o el link de Google Maps">' + escapeHtml(dir0) + '</textarea>'
      + '<label class="nv-conf-et" for="nv-conf-ind">Comentario (opcional)</label>'
      + '<textarea id="nv-conf-ind" rows="2" maxlength="250" placeholder="Por ejemplo, dejarlo al lado del portón"></textarea>'
      + '<p class="nv-conf-err" hidden></p>'
      + '<div class="modal-acciones"><button type="button" class="btn-modal cancelar">Cancelar</button>'
      + '<button type="button" class="btn-modal primary nv-conf-mandar">🚚 Mandar</button></div></div>';
    document.body.appendChild(bg);
    function cerrar() { if (document.body.contains(bg)) { document.body.removeChild(bg); } }
    bg.addEventListener('click', function (ev) { if (ev.target === bg) { cerrar(); } });
    bg.querySelector('.cancelar').addEventListener('click', cerrar);
    bg.querySelector('.modal-x').addEventListener('click', cerrar);
    var btn = bg.querySelector('.nv-conf-mandar'), err = bg.querySelector('.nv-conf-err');
    btn.addEventListener('click', function () {
      var dir = bg.querySelector('#nv-conf-dir').value.replace(/\s+/g, ' ').trim();
      var ind = bg.querySelector('#nv-conf-ind').value.replace(/\s+/g, ' ').trim();
      btn.disabled = true; btn.textContent = 'Guardando…'; err.hidden = true;
      // la dirección nueva queda como «ubicación» de la ficha (la usan la app del equipo y el «Cómo llegar»)
      var paso = (dir && dir !== dir0) ? nvPost('anotar', { entrega_id: id, tipo: 'ubicacion', nota: dir }) : Promise.resolve();
      paso.then(function () {
        return nvPost('anotar', { entrega_id: id, tipo: 'nota', fecha: f, nota: 'CONFIRMADO ENTREGA' + (ind ? ': ' + ind : '') });
      }).then(function (j) {
        NV.conf[id + '|' + f] = { id: j.evento && j.evento.id, entrega_id: id, fecha: f, indicacion: ind };
        if (dir && dir !== dir0 && dirEl) { dirEl.textContent = '📍 ' + dir; }
        nvConfCard(card);
        cerrar();
      }).catch(function (e) {
        btn.disabled = false; btn.textContent = '🚚 Mandar';
        err.textContent = 'No se pudo guardar. ' + (e.message || 'Revisa la señal e intenta de nuevo.'); err.hidden = false;
      });
    });
  }
  function nvDesconfirmar(id, boton) {
    var c = NV.conf && NV.conf[nvConfKey(id)];
    if (!c || !c.id) { return; }
    boton.disabled = true; boton.textContent = 'Quitando…';
    nvPost('anular', { id: c.id }).then(function () {
      delete NV.conf[nvConfKey(id)];
      nvConfCard(qCard(id));
    }).catch(function () { boton.disabled = false; boton.textContent = 'No se pudo, otra vez'; });
  }
  document.addEventListener('click', function (ev) {
    var b = ev.target.closest && ev.target.closest('[data-nv-conf],[data-nv-desconf]');
    if (!b || !NV.clave) { return; }
    ev.preventDefault(); ev.stopPropagation();
    if (b.hasAttribute('data-nv-conf')) { nvConfirmar(b.getAttribute('data-nv-conf')); }
    else { nvDesconfirmar(b.getAttribute('data-nv-desconf'), b); }
  });
  // ---- el punto GPS del baño al marcar Entregado ----
  function nvGps(id) {
    if (!NV.clave || !navigator.geolocation) { return; }
    var fila = FILA[id] || {};
    navigator.geolocation.getCurrentPosition(function (p) {
      var c = p && p.coords;
      if (!c || !(c.accuracy <= 100)) { return; }
      nvPV().then(function (PV) {
        var s = PV.servicio({ id: id, fecha: fechaDe(id), data: fila.data || {} }, { estado: 'entregado' }, {}, [], todayISO());
        // si la ficha ya traía el punto exacto (el link del cliente) no se pisa, y si el teléfono está lejos de la comuna, no se anota
        if (!s || s.exacto || !PV.puntoCreible(s, c.latitude, c.longitude)) { return; }
        return fetch(nvBase() + 'api/anotar', { method: 'POST', headers: { 'content-type': 'application/json' },
          body: JSON.stringify({ entrega_id: id, tipo: 'ubicacion', nota: c.latitude.toFixed(6) + ',' + c.longitude.toFixed(6) + ' (GPS al marcar Entregado)' }) });
      }).catch(function () { /* sin la ubicación queda la dirección de siempre */ });
    }, function () { /* no dio permiso: no pasa nada */ }, { enableHighAccuracy: true, timeout: 20000, maximumAge: 30000 });
  }
  // ---- la barra de abajo y lo de arriba ----
  function nvMarcarNav() {
    var a = document.querySelector('.nv-nav [data-nv="entregas"]');
    if (a) { a.classList.toggle('on', true); }
  }
  function nuevoIniciar() {
    var m = /^\/([a-z0-9]{14})\/supa$/.exec(String(SUPA.url || ''));
    if (!m || SIN_VISTA) { return; }                  // fuera del portero es la página de siempre
    NV.clave = m[1];
    document.body.classList.add('nv');
    try { NV.guardado = localStorage.getItem('nv_periodo') || 'mes'; } catch (e) { NV.guardado = 'mes'; }
    if (!NV_NOMBRE[NV.guardado] || NV.guardado === 'mensuales') { NV.guardado = 'mes'; }
    NV.periodo = NV.guardado;
    var sub = document.querySelector('header .hdr-txt .sub');
    var g = document.getElementById('ganado-total');
    if (sub && g) {
      var chip = document.createElement('button');
      chip.type = 'button'; chip.id = 'nv-chip'; chip.className = 'nv-chip';
      chip.addEventListener('click', nvElegirPeriodo);
      var barra = document.createElement('div');
      barra.id = 'nv-barra'; barra.className = 'nv-barra';
      var hoyEl = document.createElement('span');
      hoyEl.id = 'nv-hoy'; hoyEl.className = 'nv-hoy';
      var ley = document.createElement('div');
      ley.id = 'nv-leyenda'; ley.className = 'nv-leyenda';
      // (30-nov-2026) arriba, de lo que se usa en el día a lo que se mira de vez en cuando, en 5 líneas:
      //   Entregas                              (📣 Al día)
      //   Hoy 1 de 8 entregados · 20 pendientes
      //   (Este mes ▾)                    Actualizado 18:47
      //   $11.475.650 cobrado ›
      //   ▬▬▬▬▬▬▬▬▬▬▬ la barra
      //   ● $0 por cobrar   ● $214.200 perdidos (1)
      // Los mismos elementos de siempre (pend-count, hdr-act, ganado-total), solo cambiados de lugar.
      var caja = g.parentNode, linea = document.createElement('div'), pend = document.createElement('span');
      var plata = document.createElement('div'), fila = document.createElement('div'), act = document.createElement('span');
      linea.className = 'nv-linea'; pend.className = 'nv-pend'; plata.className = 'nv-plata'; fila.className = 'nv-fila'; act.className = 'nv-act';
      ['pend-count', 'pend-pal'].forEach(function (id, i) {
        var x = document.getElementById(id);
        if (x) { if (i) { pend.appendChild(document.createTextNode(' ')); } pend.appendChild(x); }
      });
      var ha = document.getElementById('hdr-act');
      if (ha) { act.appendChild(ha); }
      linea.appendChild(hoyEl); linea.appendChild(pend);
      fila.appendChild(chip); fila.appendChild(act);
      plata.appendChild(fila); plata.appendChild(g); plata.appendChild(barra); plata.appendChild(ley);
      caja.insertBefore(linea, sub);
      caja.insertBefore(plata, sub);
      sub.hidden = true;                                // quedó vacía (solo los separadores)
      // en Arriendos mensuales la cifra de arriba no lleva al Mes
      g.addEventListener('click', function (ev) { if (NV.periodo === 'mensuales') { ev.stopImmediatePropagation(); } }, true);
    }
    var ultima = document.querySelectorAll('div.vista[data-vista]');
    if (ultima.length) {
      var sec = document.createElement('div');
      sec.className = 'vista nv-men'; sec.setAttribute('data-vista', 'mensuales'); sec.hidden = true; sec.id = 'nv-men';
      var ult = ultima[ultima.length - 1];
      ult.parentNode.insertBefore(sec, ult.nextSibling);
    }
    // (11-dic-2026) las pestañas de arriba vuelven a llevar su dibujo (🚚 💰 📊), Alejandro las echó de menos
    // las pestañas de arriba (Entregas, Comisión, Mes) vuelven al período de plata
    document.querySelectorAll('.vista-btn').forEach(function (b) {
      b.addEventListener('click', function () { if (NV.periodo === 'mensuales') { NV.periodo = NV.guardado; actualizarGanado(); } });
    });
    var nav = document.createElement('nav');
    nav.className = 'nv-nav';
    nav.setAttribute('aria-label', 'Secciones');
    // solo el dibujo a color, el nombre va en aria-label y title (los mismos de la app del equipo, comun.js ICONOS_COLOR)
    nav.innerHTML = '<a class="on" href="#" data-nv="entregas" aria-current="page" aria-label="Entregas" title="Entregas"><svg class="ico ico-color" viewBox="0 0 32 32" aria-hidden="true" focusable="false"><path fill="#1E293B" d="M1 20h2V8a2 2 0 0 1 2-2h11a2 2 0 0 1 2 2v10h5l5 2 3 4v4h-3a4 4 0 0 1-8 0h-9a4 4 0 0 1-8 0H1z"/><path fill="#60A5FA" d="M5 8h11v12H5z"/><path fill="#2563EB" d="M3 20h20l4 2 2 3v1H3z"/><path fill="#1E293B" d="M7 10h7v10H7z"/><path fill="#93C5FD" d="M8 11h5v9H8z"/><path fill="#1E293B" d="M9 12h3v1H9zm3 3h1v2h-1z"/><circle fill="#1E293B" cx="7" cy="27" r="3"/><circle fill="#1E293B" cx="24" cy="27" r="3"/><circle fill="#FFFFFF" cx="7" cy="27" r="1"/><circle fill="#FFFFFF" cx="24" cy="27" r="1"/><path fill="#FFFFFF" d="M20 21h3l2 2h-5z"/><path fill="#2563EB" d="M20 3h7V1l4 4-4 4V7h-7z"/></svg><small class="nv-t">Entregas</small></a>' +
      '<a href="' + nvBase() + 'nuevo/#hoy" aria-label="Limpiezas y retiros" title="Limpiezas y retiros"><svg class="ico ico-color" viewBox="0 0 32 32" aria-hidden="true" focusable="false"><path fill="#1E293B" d="M5 4h6a5 5 0 0 1 10 0h6v26H5z"/><path fill="#FDBA74" d="M7 6h18v22H7z"/><path fill="#EA580C" d="M11 5a3 3 0 0 1 3-3h4a3 3 0 0 1 3 3v3H11z"/><path fill="#1E293B" d="M10 11h3v3h-3zm5 1h7v2h-7zm-5 5h3v3h-3zm5 1h4v2h-4z"/><path fill="#EA580C" d="m12 23 3 3 8-9 2 2-10 11-5-5z"/></svg><small class="nv-t">Limpiar y retirar</small></a>' +
      '<a href="' + nvBase() + 'nuevo/#clientes" aria-label="Baños en terreno" title="Baños en terreno"><svg class="ico ico-color" viewBox="0 0 32 32" aria-hidden="true" focusable="false"><path fill="#16A34A" d="M16 31S5 22 5 14a11 11 0 0 1 22 0c0 8-11 17-11 17z"/><path fill="#1E293B" d="M9 8a4 4 0 0 1 4-4h6a4 4 0 0 1 4 4v14H9z"/><path fill="#86EFAC" d="M11 8a2 2 0 0 1 2-2h6a2 2 0 0 1 2 2v12H11z"/><path fill="#16A34A" d="M13 9h6v11h-6z"/><path fill="#FFFFFF" d="M14 10h4v1h-4zm0 2h4v1h-4zm3 3h1v2h-1z"/><path fill="#FFFFFF" d="M14 24h4l-2 3z"/></svg><small class="nv-t">Baños</small></a>' +
      '<a href="' + nvBase() + 'nuevo/#mapa" aria-label="Mapa" title="Mapa"><svg class="ico ico-color" viewBox="0 0 32 32" aria-hidden="true" focusable="false"><path fill="#1E293B" d="m1 6 9-4 10 4 11-4v24l-11 4-10-4-9 4z"/><path fill="#86EFAC" d="m3 8 6-3v19l-6 3z"/><path fill="#FDE047" d="m11 5 8 3v19l-8-3z"/><path fill="#60A5FA" d="m21 8 8-3v19l-8 3z"/><path fill="#DC2626" d="M23 1a7 7 0 0 0-7 7c0 5 7 12 7 12s7-7 7-12a7 7 0 0 0-7-7z"/><circle fill="#FFFFFF" cx="23" cy="8" r="2.5"/></svg><small class="nv-t">Mapa</small></a>';
    nav.querySelector('[data-nv="entregas"]').addEventListener('click', function (ev) {
      ev.preventDefault();
      if (NV.periodo === 'mensuales') { NV.periodo = NV.guardado; }
      irAVista('entregas');
      actualizarGanado();
    });
    document.body.appendChild(nav);
    if (location.hash === '#mensuales') {
      try { history.replaceState(null, '', location.pathname + location.search); } catch (e) { /* sin historial */ }
      nvPeriodo('mensuales');
    }
    nvCargarConf();
  }
  nuevoIniciar();
"""
NUEVO_HUECOS = {
    "ganado": "    if (el) { nuevoGanado(el); }\n",
    "entregado": "            if (e === 'entregado' && ent && fechaDe(id) === todayISO()) { nvGps(id); }\n",
    "init": NUEVO_JS,
    # las que retiró el bot llegan después de pintar: la cifra roja de arriba se rehace con ellas
    "perdidas": "      if (NV.clave) { actualizarGanado(); }\n",
    "conf": "    if (NV.clave) { nvConfCard(card); }\n",
}


def script_estado(nuevo: bool = False) -> str:
    if not nuevo:
        return RE_HUECO_NUEVO.sub("", SCRIPT_ESTADO)
    return RE_HUECO_NUEVO.sub(lambda m: NUEVO_HUECOS[m.group(1)], SCRIPT_ESTADO)


def _tarea_card(tid, fecha, cliente, direccion, tel, etiqueta, nota, extra_html, contexto, coordenadas="") -> str:
    """Card interactiva de una tarea (limpieza/retiro): coordinar, accesos, realizada."""
    num = solo_digitos(tel)
    accesos = []
    # OJO: el botón WhatsApp NO va aquí; "Coordinar con el cliente" ya abre WhatsApp
    # (mismo verde + logo), así que ponerlo también en los accesos sería redundante.
    if num:
        accesos.append(f'<a class="acc-link acc-call" href="tel:{esc(tel)}">📞 Llamar</a>')
    if direccion or coordenadas:
        maps_q = maps_href(direccion, coordenadas)
        accesos.append(f'<a class="acc-link acc-map" href="{esc(maps_q)}">🗺️ Llegar 🧭</a>')
    accesos_html = f'<div class="contacto-accesos" hidden>{"".join(accesos)}</div>'
    realizada_lbl = "✅ Limpieza realizada" if contexto == "limpieza" else "✅ Retiro realizado"
    nota_html = f'<span class="ag-sub">{esc(nota)}</span>' if nota else ""
    ent_tarea = tid.split("::")[0]
    return (
        f'<div class="tarea-card" data-tid="{esc(tid)}" data-ent="{esc(ent_tarea)}" data-fecha="{esc(fecha)}">'
        '<div class="tarea-info">'
        f'<span class="ag-main"><b>{esc(cliente)}</b>'
        f'<span class="ag-dir">📍 {calle_negrita(direccion)}</span>'
        f'<span class="ag-sub">{esc(etiqueta)}</span>{nota_html}</span>'
        f'{extra_html}</div>'
        '<div class="estado-hint tarea-hint" hidden></div>'
        '<button type="button" class="btn-contacto btn-coordinar"></button>'
        f'{accesos_html}'
        f'<button type="button" class="btn-realizada">{realizada_lbl}</button>'
        '</div>'
    )


def _lista_por_dia(cards) -> str:
    """Agrupa cards [(fecha, html), ...] (ya ordenadas) en bloques por día, con
    un encabezado de fecha por bloque. Facilita ver las tareas de cada día."""
    from itertools import groupby
    bloques = []
    for fecha, grupo in groupby(cards, key=lambda x: x[0]):
        cs = "".join(html for _, html in grupo)
        cab = esc(fecha_corta(fecha)) if fecha else "Sin fecha"
        bloques.append(
            f'<div class="tarea-dia" data-dia="{esc(fecha)}">'
            f'<div class="dia-cab">{cab}</div>{cs}</div>'
        )
    return "".join(bloques)


def _seccion_tareas(titulo, cards, n_total):
    """HTML de una sección de tareas: título + toggle 'Ver realizadas' (arriba),
    lista agrupada por día, y toggle 'Ver todas — próximas' (abajo, tras el límite)."""
    return (
        f'<section class="agregado" data-tareas><h2 class="fecha-titulo">{titulo}'
        f'<span class="conteo">{n_total}</span></h2>'
        '<button class="ver-anteriores ver-realizadas" type="button" hidden></button>'
        f'<div class="tarea-lista">{_lista_por_dia(cards)}</div>'
        '<button class="ver-anteriores ver-todas" type="button" hidden></button></section>'
    )


def seccion_limpiezas(entregas: list):
    """(html, tareas) — cada limpieza es una tarea interactiva, agrupada por día."""
    filas = []
    for e in entregas:
        for idx, lp in enumerate(e.get("limpiezas") or []):
            filas.append((lp.get("fecha", ""), e, idx, lp))
    if not filas:
        return "", []
    filas.sort(key=lambda x: x[0])
    cards, tareas = [], []
    for fecha, e, idx, lp in filas:
        tid = f'{e.get("id", "")}::lim::{idx}'
        tipo = lp.get("tipo", "incluida")
        etq_t, col_t, bg_t = TIPO_LIMPIEZA.get(tipo, TIPO_LIMPIEZA["incluida"])
        extra = f'<span class="lp-badge" style="color:{col_t};background:{bg_t}">{etq_t}</span>'
        if tipo == "extra" and lp.get("valor"):
            extra += f'<span class="lp-valor">{esc(clp(lp.get("valor")))}</span>'
        cards.append((fecha, _tarea_card(tid, fecha, e.get("cliente", "—"), e.get("direccion", ""),
                                         e.get("telefono", ""), lp.get("etiqueta") or "Limpieza",
                                         lp.get("nota"), extra, "limpieza", e.get("coordenadas", ""))))
        tareas.append({"id": tid, "tel": solo_digitos(e.get("telefono", "")), "fecha": fecha,
                       "tipo": "limpieza", "hecha": lp.get("estado") == "hecha"})
    return _seccion_tareas("🧽 Limpiezas a realizar", cards, len(filas)), tareas


def seccion_retiros(entregas: list):
    """(html, tareas) — cada retiro es una tarea interactiva, agrupada por día."""
    datos = [(r.get("fecha", ""), e, r) for e in entregas if (r := e.get("retiro"))]
    if not datos:
        return "", []
    datos.sort(key=lambda x: x[0])
    cards, tareas = [], []
    for fecha, e, r in datos:
        tid = f'{e.get("id", "")}::retiro'
        extra = '<span class="lp-badge" style="color:#1E40AF;background:#DBEAFE">Retiro</span>'
        cards.append((fecha, _tarea_card(tid, fecha, e.get("cliente", "—"), e.get("direccion", ""),
                                         e.get("telefono", ""), "Retiro", r.get("nota"), extra, "retiro",
                                         e.get("coordenadas", ""))))
        tareas.append({"id": tid, "tel": solo_digitos(e.get("telefono", "")), "fecha": fecha,
                       "tipo": "retiro", "hecha": False})
    return _seccion_tareas("📦 Retiros", cards, len(datos)), tareas


# ─────────────────────────────────────────────────────────────────────────────
# Geografía para la "Recomendación de hoy": deduce comuna + zona + un punto
# (lat,lng) por entrega. Todo offline (sin API, sin costo). Las coordenadas por
# comuna son CENTROS aproximados; sirven para agrupar y estimar minutos "~", no
# para navegar (para eso ya está el botón "Cómo llegar" de cada tarjeta).
# ─────────────────────────────────────────────────────────────────────────────

# comuna/sector -> (lat, lng, zona). Los sectores (Chicureo, Lo Pinto…) traen su
# propio punto pero comparten la zona de su comuna madre.
COMUNAS_GEO = {
    # Oriente
    "lo barnechea": (-33.353, -70.518, "oriente"),
    "las condes": (-33.409, -70.569, "oriente"),
    "vitacura": (-33.380, -70.575, "oriente"),
    "la reina": (-33.443, -70.537, "oriente"),
    "nunoa": (-33.456, -70.597, "oriente"),
    "providencia": (-33.430, -70.610, "oriente"),
    "penalolen": (-33.485, -70.545, "oriente"),
    "macul": (-33.485, -70.598, "oriente"),
    # Centro
    "santiago centro": (-33.445, -70.660, "centro"),
    "santiago": (-33.445, -70.660, "centro"),
    "independencia": (-33.417, -70.665, "centro"),
    "recoleta": (-33.414, -70.640, "centro"),
    "estacion central": (-33.452, -70.685, "centro"),
    "san miguel": (-33.497, -70.652, "centro"),
    "san joaquin": (-33.492, -70.628, "centro"),
    "pedro aguirre cerda": (-33.487, -70.673, "centro"),
    # Norte
    "colina": (-33.203, -70.676, "norte"),
    "chicureo": (-33.283, -70.667, "norte"),
    "lo pinto": (-33.262, -70.723, "norte"),
    "lampa": (-33.283, -70.883, "norte"),
    "til til": (-33.083, -70.930, "norte"),
    "quilicura": (-33.367, -70.729, "norte"),
    "huechuraba": (-33.370, -70.645, "norte"),
    "conchali": (-33.383, -70.675, "norte"),
    "renca": (-33.404, -70.726, "norte"),
    # Poniente
    "pudahuel": (-33.443, -70.760, "poniente"),
    "cerro navia": (-33.423, -70.735, "poniente"),
    "lo prado": (-33.443, -70.720, "poniente"),
    "maipu": (-33.510, -70.760, "poniente"),
    "cerrillos": (-33.495, -70.715, "poniente"),
    "curacavi": (-33.410, -71.140, "poniente"),
    # Sur-poniente rural
    "padre hurtado": (-33.573, -70.810, "surponiente"),
    "penaflor": (-33.610, -70.878, "surponiente"),
    "talagante": (-33.665, -70.928, "surponiente"),
    "el monte": (-33.677, -71.010, "surponiente"),
    "isla de maipo": (-33.752, -70.897, "surponiente"),
    "melipilla": (-33.688, -71.215, "surponiente"),
    "calera de tango": (-33.632, -70.782, "surponiente"),
    # Sur
    "san bernardo": (-33.592, -70.699, "sur"),
    "buin": (-33.732, -70.741, "sur"),
    "paine": (-33.808, -70.741, "sur"),
    "pirque": (-33.640, -70.548, "sur"),
    "puente alto": (-33.611, -70.575, "sur"),
    "la florida": (-33.552, -70.583, "sur"),
    "la pintana": (-33.583, -70.630, "sur"),
    "la granja": (-33.540, -70.625, "sur"),
    "el bosque": (-33.562, -70.675, "sur"),
    "la cisterna": (-33.537, -70.663, "sur"),
    "san ramon": (-33.535, -70.645, "sur"),
}

# Nombres bonitos (con tilde/Ñ) para las comunas cuya clave va normalizada.
COMUNA_LABEL = {
    "nunoa": "Ñuñoa", "penaflor": "Peñaflor", "conchali": "Conchalí",
    "curacavi": "Curacaví", "til til": "Til Til", "penalolen": "Peñalolén",
    "maipu": "Maipú", "estacion central": "Estación Central",
    "pedro aguirre cerda": "Pedro Aguirre Cerda", "san ramon": "San Ramón",
}

# zona -> (etiqueta legible, emoji, orden de recorrido sugerido)
ZONAS_INFO = {
    "oriente":     ("Oriente", "🌄", 1),
    "centro":      ("Centro", "🏙️", 2),
    "norte":       ("Norte", "🧭", 3),
    "poniente":    ("Poniente", "🌆", 4),
    "surponiente": ("Sur-poniente", "🌾", 5),
    "sur":         ("Sur", "🚜", 6),
    "otra":        ("Otra zona", "📍", 9),
}


def _norm_txt(s: str) -> str:
    """minúsculas y sin tildes, para comparar nombres de comuna."""
    s = unicodedata.normalize("NFD", str(s or "").lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


# Comunas de más específicas/largas a menos, para preferir el sector (Chicureo)
# por sobre la comuna madre (Colina) cuando ambos aparecen en la dirección.
_COMUNAS_ORD = sorted(COMUNAS_GEO.keys(), key=len, reverse=True)
_COORD_RE = re.compile(r"@?(-?\d{1,2}\.\d{3,}),\s*(-?\d{1,3}\.\d{3,})")


def _match_comuna(texto: str) -> str:
    """Comuna conocida más específica (nombre más largo) contenida en `texto`."""
    for nombre in _COMUNAS_ORD:
        if nombre in texto:
            return nombre
    return ""


def derivar_geo(e: dict) -> dict:
    """Deduce {comuna, zona, lat, lng, aprox} de una entrega. Sin red, sin costo."""
    direccion = e.get("direccion", "") or ""
    dir_norm = _norm_txt(direccion)

    # 1) Comuna: en esta base va casi siempre justo antes de "Región Metropolitana".
    #    Miramos los últimos segmentos (de derecha a izquierda) antes de la región;
    #    así evitamos falsos positivos de nombres de calles/marcas (p.ej. "Cousiño
    #    Macul" en una dirección de Paine). Si falla, buscamos en toda la dirección.
    comuna_key = ""
    cabeza = dir_norm.split("region metropolitana")[0]
    segmentos = [s.strip() for s in cabeza.split(",") if s.strip()]
    for seg in reversed(segmentos[-3:]):
        comuna_key = _match_comuna(seg)
        if comuna_key:
            break
    if not comuna_key:
        comuna_key = _match_comuna(dir_norm)

    if comuna_key:
        clat, clng, zona = COMUNAS_GEO[comuna_key]
        comuna_label = COMUNA_LABEL.get(comuna_key, comuna_key.title())
    else:
        clat = clng = None
        zona = "otra"
        comuna_label = "Sin comuna"

    # 2) Punto exacto si lo hay: campo `coordenadas` o un @lat,lng en la dirección
    #    (links de Google/Waze). Si no, cae al centro de la comuna (aprox).
    lat = lng = None
    aprox = True
    coords = (e.get("coordenadas", "") or "").strip()
    m = _COORD_RE.search(coords) or _COORD_RE.search(direccion)
    if m:
        lat, lng, aprox = float(m.group(1)), float(m.group(2)), False
    elif clat is not None:
        lat, lng = clat, clng

    return {
        "comuna": comuna_label,
        "zona": zona,
        "lat": lat,
        "lng": lng,
        "aprox": aprox,
    }


def maps_query(e: dict) -> str:
    """Lo que se manda a Google Maps para NAVEGAR a esta entrega: coordenadas
    exactas si las hay; si no, la dirección real (sin los links pegados al final).
    Nunca el centro de la comuna: eso solo sirve para estimar cercanía en el panel."""
    coords = (e.get("coordenadas") or "").strip()
    if coords:
        return coords
    d = e.get("direccion") or ""
    for marca in ("http", "Waze", "Ubicación", "ubicación"):  # corta links pegados
        i = d.find(marca)
        if i != -1:
            d = d[:i]
    # Quita notas entre paréntesis: "(obra de construcción)", "(Condominio ...)",
    # "(frente al mall ...)". A Google le rompen la búsqueda.
    d = re.sub(r"\([^)]*\)", " ", d)
    d = d.replace("(", " ").replace(")", " ")  # paréntesis sueltos (de links cortados)
    # Si viene "Nombre del lugar — calle 123, comuna", quédate con el lado de la
    # dirección (el que trae número o comuna). Evita que el nombre de la obra/viña
    # confunda a Google (p.ej. "Viña Cousiño Macul" mandándolo a Macul).
    if "—" in d:
        izq, der = d.split("—", 1)
        if ("," in der) or re.search(r"\d", der):
            d = der
    d = re.sub(r"\s+", " ", d)
    d = re.sub(r"\s+,", ",", d)  # " ," -> ","
    d = d.strip().strip(".,;—- ").strip()
    return d


def meta_entrega(e: dict) -> dict:
    """Metadatos de UNA entrega para el JS del panel (comisión, cobro, progreso)."""
    return {
        "id": e.get("id", ""),
        "cliente": e.get("cliente", "—"),
        "fecha": e.get("fecha", ""),
        "neto": neto_de(e) or 0,
        "comision": comision_de(e),
        "comisiona": comisiona(e),
        "estado": e.get("estado", "pendiente"),
        "comision_pagada": bool(e.get("comision_pagada", False)),
        "pagada_at": e.get("pagada_at"),
        "tel": solo_digitos(e.get("telefono", "")),
        # R1: el WhatsApp de cobro va a quien compra cuando viene aparte (si no, a `tel`)
        "tel_cobro": contacto_cobro(e)[1],
        "nombre_cobro": contacto_cobro(e)[0],
        "banos": cantidad_banos(e),
        "tipo": "limpieza" if e.get("comision") is False else "bano",
        "es_servicio": e.get("comision") is False,
        "monto": (e.get("pago") or {}).get("monto") or 0,
        # (5-oct) ¿el monto trae IVA? La MISMA regla que la tarjeta y el WhatsApp
        # (cuenta_cobro): True/False si la entrega lo dice, None en una entrega vieja
        "con_iva": (cuenta_cobro(e) or {}).get("con_factura"),
    }


# (15-nov-2026) Una tarjeta «Falta cobrar» de muestra, INVISIBLE (fuera de la pantalla, inerte, sin
# botones de verdad): el navegador arma sus letras y su estilo mientras se ve el esqueleto de carga, y
# el primer «Entregado» del día ya no se traba (medido: el primer toque gastaba 40 ms de layout en un
# computador, unas 5 veces más en un celular). El JS la quita 2,5 s después de mostrar la página.
MUESTRA_PRECALENTAR = (
    '<div id="precalentar" inert aria-hidden="true" style="position:absolute;left:-9999px;top:0;'
    'width:360px;opacity:0;pointer-events:none">'
    '<div class="card-wrap cobro-pendiente"><span class="cobro-chip cobro-chip-top">💰 Falta cobrar</span>'
    '<div class="cobro-mini"><div class="cobro-mini-row"><div class="cobro-mini-info">'
    '<b>Cliente</b> · <b class="cobro-monto">$100.000</b> <span class="cobro-cond">con IVA</span>'
    '<div class="cobro-sub">📍 <b>Maipú</b> · Entregado el mar 28 oct · hace 18 días</div></div>'
    '<div class="cobro-mini-btns"><span class="btn-cobrar">Cobrar</span>'
    '<span class="btn-cobro-mas">Ver más ▾</span></div></div></div></div></div>'
)

# (15-nov-2026) Las tres lecturas de Supabase salen desde el <head>, apenas llega el HTML, sin
# esperar a que el celular lea el resto de la página: el script principal (al final) las toma de
# window.__PRE__. Lleva id= para que los arneses de tests/ (que buscan `<script>` pelado) no lo cuenten.
PRE_CARGA = """<script id="pre-carga">
(function () {
  try {
    // sin clave en el enlace no se pide nada (la página dice «Enlace incompleto»)
    var vista = String(new URLSearchParams(location.search).get('repartidor') || '').trim().toLowerCase();
    if (!vista) {
      // (24-nov-2026) el enlace corto (el que sugiere el navegador, sin la clave) abre la lista que
      // ESTE teléfono ya abrió con su clave. Un teléfono que nunca la tuvo sigue viendo el aviso.
      var guardada = null;
      try {
        guardada = localStorage.getItem('ultima_clave_repartidor');
        if (!guardada) {
          var vistas = [];
          for (var i = 0; i < localStorage.length; i++) {
            var k = localStorage.key(i) || '';
            if (k.indexOf('tarjetas_v2_desde:') === 0 && k.length > 18) { vistas.push(k.slice(18)); }
          }
          if (vistas.length === 1) { guardada = vistas[0]; }
        }
      } catch (e) { guardada = null; }
      if (guardada && /^[a-z0-9-]{3,40}$/.test(guardada)) {
        window.__REDIRIGE__ = true;
        location.replace(location.pathname + '?repartidor=' + encodeURIComponent(guardada) + location.hash);
      }
      return;
    }
    try { localStorage.setItem('ultima_clave_repartidor', vista); } catch (e) { /* modo privado */ }
    // (25-nov-2026) LA PÁGINA NUEVA. La lista del repartidor abierta en GitHub (un favorito, el link de siempre) da una
    // vuelta por destaperapido.cl/entregas: si ESTE teléfono ya abrió su link del equipo, Vercel lo manda a su página
    // nueva (cookie dr_entregas, ver equipo/src/worker.js). Si no, vuelve con desde=web y se queda acá. El tope de
    // 20 segundos evita una vuelta sin fin si algo de afuera se configura mal.
    // (11-dic-2026, Alejandro: «la página /entregas hay que eliminarla, dejar solo la de difícil acceso») destaperapido.cl/entregas
    // ya no abre la lista a cualquiera (sin el cookie del equipo va a la portada), así que esta vuelta queda apagada.
    if (false && vista === 'p-9t4kqv' && location.hostname === 'depsu.github.io' && !new URLSearchParams(location.search).get('desde')) {
      var ultima = 0;
      try { ultima = +(sessionStorage.getItem('vuelta_equipo') || 0); } catch (e) { ultima = Date.now(); }
      if (Date.now() - ultima > 20000) {
        try { sessionStorage.setItem('vuelta_equipo', String(Date.now())); } catch (e) { /* modo privado */ }
        window.__REDIRIGE__ = true;
        location.replace('https://www.destaperapido.cl/entregas' + location.hash);
        return;
      }
    }
    var c = __CFG__;
    // sin cabeceras propias (la llave va en la URL): el navegador no hace la consulta previa de CORS
    var leer = function (ruta) {
      var ctl = (typeof AbortController === 'function') ? new AbortController() : null;
      var t = ctl ? setTimeout(function () { ctl.abort(); }, 30000) : null;
      var url = c.url + ruta + (ruta.indexOf('?') === -1 ? '?' : '&') + 'apikey=' + encodeURIComponent(c.key);
      return fetch(url, ctl ? { signal: ctl.signal } : undefined)
        .then(function (r) { return r.ok ? r.json() : null; })
        .catch(function () { return null; })
        .then(function (x) { if (t) { clearTimeout(t); } return x; });
    };
    // si este teléfono ya tiene tarjetas guardadas, se piden de una vez las que cambiaron desde entonces
    // (lo normal: la entrega nueva del aviso de WhatsApp), sin esperar a saber cuáles faltan
    var desde = null;
    try { desde = localStorage.getItem('tarjetas_v2_desde:' + vista); } catch (e) { desde = null; }
    window.__PRE__ = { estado: leer(c.q.estado), lite: leer(c.q.lite), pub: leer(c.q.pub), desde: desde,
      delta: desde ? leer(c.q.delta + encodeURIComponent(desde)) : null };
  } catch (e) { /* el script principal vuelve a pedir todo */ }
})();
</script>"""


def construir_html(data: dict, nuevo: bool = False) -> str:
    js_estado = script_estado(nuevo)
    css_nuevo = NUEVO_CSS if nuevo else ""
    entregas = data.get("entregas", [])
    pre_carga = PRE_CARGA.replace("__CFG__", json.dumps(
        {"url": SUPABASE_URL, "key": SUPABASE_ANON_KEY, "q": CONSULTAS}, ensure_ascii=False).replace("</", "<\\/"))
    # (15-nov-2026) Las tarjetas ya NO se hornean en el HTML. Todas llegan de Supabase; las de
    # entregas.json (junio a agosto) se tiraban apenas cargaba la página, pesaban 264 KB y, sin red,
    # mostraban 33 entregas viejas como pendientes. El HTML queda con la página vacía y el JS la llena.
    secciones: list[str] = []

    # Secciones agregadas (limpiezas / retiros) y sus tareas para el JS.
    # (7-nov-2026) la sección «Limpiezas a realizar» se quitó de la página por pedido de Alejandro:
    # mostraba aseos de julio y agosto que nadie iba a hacer. seccion_limpiezas() queda por si vuelve.
    limpiezas_sec, tareas_lim = "", []
    # (7-nov-2026) la sección «Retiros» también se quitó por pedido de Alejandro: solo la información de
    # entrega. seccion_retiros() queda por si vuelve.
    retiros_sec, tareas_ret = "", []
    tareas = tareas_lim + tareas_ret

    # (15-nov-2026) Sin metadatos horneados: el META del JS sale de los datos vivos de Supabase.
    # `entregas` queda vacío (los arneses de tests/ lo llenan con sus casos de prueba).
    config_json = json.dumps(
        {
            "url": SUPABASE_URL,
            "key": SUPABASE_ANON_KEY,
            "q": CONSULTAS,
            "whatsapp": WHATSAPP_COMISION,
            "banco": DATOS_BANCARIOS,
            "entregas": [],
            "tareas": tareas,
            "comprobantes": data.get("comprobantes", {}),
            # Geo por entrega (+ cliente + dirección real de navegación) + etiquetas de
            # zona, para la "Recomendación de hoy". `mapsq` = a dónde navega Maps (real);
            # lat/lng = centro de comuna, solo para estimar cercanía en el panel.
            "geo": {e.get("id", ""): {**derivar_geo(e), "cliente": e.get("cliente", ""),
                                      "mapsq": maps_query(e)}
                    for e in entregas},
            "zonas": {k: {"label": v[0], "emoji": v[1], "orden": v[2]}
                      for k, v in ZONAS_INFO.items()},
            # Tabla comuna→geo para que el JS deduzca la comuna de entregas que
            # llegan VIVAS desde Supabase (ids que no existían al hornear el HTML;
            # sin esto caían a "Sin comuna" en el Reparto de hoy).
            "comunas_geo": {k: {"label": COMUNA_LABEL.get(k, k.title()),
                                "lat": v[0], "lng": v[1], "zona": v[2]}
                            for k, v in COMUNAS_GEO.items()},
        },
        ensure_ascii=False,
    ).replace("</", "<\\/")  # evita cerrar el <script> con datos
    config_script = f"<script>window.__APP__ = {config_json};</script>"

    # Botón para mostrar las entregas de días anteriores (ocultas por defecto vía JS).
    boton_anteriores = ('<div id="modo-titulo" class="modo-titulo" hidden></div>'
                        '<button id="toggle-anteriores" class="ver-anteriores" type="button" hidden></button>')
    # (11-dic-2026) BUSCADOR justo debajo de «Ver completadas». Pedido del dueño: «con nombre, por comuna,
    # por número de teléfono... rut de la empresa... o por calle». Lo llena y lo filtra el JS (aplicarBusqueda)
    # con los datos de cada entrega: acá no va ningún dato de clientes (el repo es público).
    boton_anteriores += (
        '<div id="buscador" class="buscador" role="search">'
        '<div class="busca-caja"><span class="busca-lupa" aria-hidden="true">🔍</span>'
        '<input id="busca-input" class="busca-input" type="text" inputmode="search" enterkeyhint="search" '
        'autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false" '
        'placeholder="Busca por nombre, comuna, calle, teléfono o RUT" '
        'aria-label="Buscar cliente por nombre, comuna, calle, teléfono o RUT">'
        '<span class="busca-ayuda" aria-hidden="true">Busca por nombre, comuna, calle, teléfono o RUT</span>'
        '<button type="button" id="busca-borrar" class="busca-borrar" aria-label="Borrar la búsqueda" hidden>✕</button>'
        '</div><p id="busca-res" class="busca-res" aria-live="polite" hidden></p></div>')

    # Recomendación de reparto de hoy (agrupa por zona; se rellena por JS en vivo).
    reco_block = '<div id="recomendacion-hoy" class="reco" hidden></div>'

    # (15-nov-2026) siempre el reparto de hoy y el botón de completadas: las secciones de cada día
    # las crea el JS cuando llegan las tarjetas
    vista_entregas = reco_block + boton_anteriores + "".join(secciones) + limpiezas_sec + retiros_sec
    # (19-nov-2026) al pie de Entregas: «Ver clientes perdidos (N)». Lo llena el JS (pintarPerdidos).
    vista_entregas += '<div id="perdidos-pie" class="pie-perdidos" hidden></div>'

    # Barra de pestañas + dos vistas (entregas / comisión). El JS las alterna sin
    # regenerar la página. El aviso de conexión queda arriba, visible en ambas.
    cuerpo = (
        '<div id="estado-online" class="estado-online" hidden></div>'
        '<div class="vistas">'
        '<button type="button" class="vista-btn activo" data-vista="entregas">🚚 Entregas</button>'
        '<button type="button" class="vista-btn" data-vista="comision">💰 Comisión</button>'
        '<button type="button" class="vista-btn" data-vista="mes">📊 Mes</button>'
        '</div>'
        f'<div class="vista" data-vista="entregas">{vista_entregas}</div>'
        '<div class="vista" data-vista="comision" hidden>'
        '<div id="comision-panel" class="comision-panel"></div>'
        '<div id="barra-pagar" class="barra-pagar" hidden>'
        '<button type="button" class="btn-pagar" disabled>Selecciona comisiones</button>'
        '</div>'
        '</div>'
        '<div class="vista" data-vista="mes" hidden>'
        '<div class="mes-sel"><select id="mes-select" aria-label="Mes"></select></div>'
        '<div id="mes-panel"></div>'
        '</div>'
    )

    # La lógica de "ver/ocultar anteriores" ahora vive en SCRIPT_ESTADO (ocultar
    # solo las cobradas de días pasados), porque depende del estado vivo.
    script = ""

    return f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>Entregas · Destape Rápido</title>
{pre_carga}
<style>
  :root {{ --azul:#1F5AA8; --tinta:#0F172A; --gris:#64748B; --linea:#E2E8F0; --fondo:#F1F5F9; }}
  * {{ box-sizing:border-box; -webkit-tap-highlight-color:transparent; }}
  html, body {{ max-width:100%; overflow-x:hidden; }}
  body {{
    margin:0; background:var(--fondo); color:var(--tinta);
    font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
    font-size:16px; line-height:1.45; padding-bottom:env(safe-area-inset-bottom);
  }}
  header {{
    position:sticky; top:0; z-index:10; background:var(--azul); color:#fff;
    padding:16px 18px calc(16px + env(safe-area-inset-top)); padding-top:max(16px,env(safe-area-inset-top));
    box-shadow:0 2px 8px rgba(15,23,42,.18);
  }}
  header h1 {{ margin:0; font-size:19px; letter-spacing:.3px; }}
  header .sub {{ margin-top:3px; font-size:13px; opacity:.85; }}
  main {{ max-width:560px; margin:0 auto; padding:14px 12px 40px; }}
  .fecha-titulo {{
    display:flex; align-items:center; gap:10px; font-size:14px; text-transform:uppercase;
    letter-spacing:.6px; color:var(--gris); margin:16px 0 8px; padding:8px 4px;
    position:sticky; top:var(--header-h, 64px); z-index:5; background:var(--fondo);
  }}
  .conteo {{
    background:var(--azul); color:#fff; font-size:12px; min-width:22px; height:22px;
    border-radius:11px; display:inline-flex; align-items:center; justify-content:center; padding:0 7px;
  }}
  .card {{
    background:#fff; border:1px solid var(--linea); border-radius:14px; margin-bottom:10px;
    overflow:hidden; box-shadow:0 1px 2px rgba(15,23,42,.04);
  }}
  summary {{ list-style:none; cursor:pointer; padding:14px 16px; position:relative; }}
  summary::-webkit-details-marker {{ display:none; }}
  summary::after {{
    content:"▾"; position:absolute; right:12px; top:12px; width:26px; height:26px;
    display:flex; align-items:center; justify-content:center; line-height:1;
    font-size:14px; color:#1F5AA8; background:#EFF6FF; border:1px solid #BFDBFE; border-radius:50%;
    transition:transform .2s;
  }}
  details[open] summary::after {{ transform:rotate(180deg); }}
  .resumen-top {{ display:flex; align-items:center; gap:10px; padding-right:24px; }}
  .cliente {{ font-weight:700; font-size:17px; }}
  .badge {{ font-size:11px; font-weight:700; padding:3px 9px; border-radius:20px; white-space:nowrap; }}
  .resumen-sub {{ display:flex; flex-wrap:wrap; gap:6px 12px; margin-top:5px; color:var(--gris); font-size:14px; }}
  .resumen-sub > * {{ min-width:0; }}
  .dir {{ overflow-wrap:anywhere; }}
  .hora {{ font-variant-numeric:tabular-nums; white-space:nowrap; }}
  .banos {{ white-space:nowrap; letter-spacing:1px; }}
  .monto {{ font-weight:700; color:#166534; white-space:nowrap; font-variant-numeric:tabular-nums; }}
  .cobro {{
    margin-top:12px; background:#F0FDF4; border:1px solid #BBF7D0; border-radius:12px;
    padding:12px 14px; display:flex; flex-wrap:wrap; align-items:baseline; gap:4px 10px;
  }}
  .cobro-etq {{ font-size:12px; font-weight:700; text-transform:uppercase; letter-spacing:.5px; color:#166534; width:100%; }}
  .cobro-monto {{ font-size:26px; font-weight:800; color:#166534; font-variant-numeric:tabular-nums; }}
  .cobro-nota {{ font-size:13px; color:#15803D; }}
  .detalle {{ padding:4px 16px 16px; border-top:1px solid var(--linea); margin-top:2px; }}
  .bloque {{ margin-top:12px; }}
  .etq {{ display:block; font-size:11px; text-transform:uppercase; letter-spacing:.6px; color:var(--gris); margin-bottom:3px; }}
  .bloque p {{ margin:0; }}
  .bloque ul {{ margin:4px 0 0; padding-left:18px; }}
  .bloque li {{ margin:2px 0; }}
  .lp-lista {{ list-style:none; margin:4px 0 0; padding:0; }}
  .lp-item {{
    display:flex; align-items:center; gap:8px; padding:8px 10px; margin-top:6px;
    background:#F8FAFC; border:1px solid var(--linea); border-radius:10px; font-size:14px;
  }}
  .lp-item.lp-done {{ background:#F0FDF4; border-color:#BBF7D0; }}
  .lp-check {{ font-size:18px; font-weight:700; width:18px; text-align:center; flex:none; }}
  .lp-fecha {{ font-variant-numeric:tabular-nums; white-space:nowrap; color:var(--gris); flex:none; min-width:62px; }}
  .lp-etq {{ flex:1 1 auto; min-width:0; font-weight:600; }}
  .lp-nota {{ display:block; font-weight:400; font-size:12px; color:var(--gris); }}
  .lp-badge {{ font-size:10px; font-weight:700; padding:2px 8px; border-radius:20px; white-space:nowrap; flex:none; text-transform:uppercase; letter-spacing:.4px; }}
  .lp-valor {{ font-weight:700; color:#B45309; white-space:nowrap; font-variant-numeric:tabular-nums; flex:none; }}
  .lp-total {{ margin-top:8px; text-align:right; font-size:13px; color:var(--gris); }}
  .lp-total b {{ color:#B45309; }}
  .acciones {{ display:flex; flex-wrap:wrap; gap:8px; margin-top:16px; }}
  .btn {{
    flex:1 1 calc(50% - 8px); text-align:center; text-decoration:none; color:#fff;
    font-weight:600; font-size:15px; padding:12px 10px; border-radius:10px; min-height:46px;
    display:flex; align-items:center; justify-content:center;
  }}
  .btn:active {{ filter:brightness(.92); }}
  .vacio {{ text-align:center; color:var(--gris); margin-top:40px; }}
  .ver-anteriores {{
    display:block; width:100%; margin:4px 0 6px; padding:12px; border:1px dashed var(--linea);
    background:#fff; color:var(--gris); font-size:14px; font-weight:600; border-radius:12px;
    cursor:pointer; font-family:inherit;
  }}
  .ver-anteriores:active {{ background:var(--fondo); }}
  .ver-anteriores[hidden] {{ display:none; }}
  footer {{ text-align:center; color:var(--gris); font-size:12px; padding:24px 16px 40px; }}
{ESTILOS_EXTRA}{css_nuevo}</style>
</head>
<body>
  <svg width="0" height="0" style="position:absolute;width:0;height:0;overflow:hidden" aria-hidden="true" focusable="false"><symbol id="ico-wa-sym" viewBox="0 0 175.216 175.552">{WA_INNER}</symbol></svg>
  {MUESTRA_PRECALENTAR}
  <header>
    <div class="hdr-row">
      <div class="hdr-txt">
        <h1>🚚 Entregas</h1>
        <div class="sub"><span id="pend-count"><span class="skel skel-n"></span></span> <span id="pend-pal">pendientes</span> · <span id="hdr-act">Cargando…</span></div>
        <div class="sub ganado" id="ganado-total">💰 <span class="skel skel-w"></span></div>
      </div>
      <button type="button" id="hdr-pub" class="hdr-pub" hidden aria-label="Ver el desglose de la publicidad">
        <img class="hdr-pub-img" alt="">
        <span class="hdr-pub-lbl">📣 Publicidad</span>
        <span class="hdr-pub-monto"></span>
      </button>
    </div>
  </header>
  <div id="skel" aria-hidden="true">
    <div class="skel-tabs"><div class="skel-tab"></div><div class="skel-tab"></div></div>
    <div class="skel-tit"></div>
    <div class="skel-card"></div><div class="skel-card"></div>
    <div class="skel-tit"></div>
    <div class="skel-card"></div>
  </div>
  <main>
    {cuerpo}
  </main>
  <footer>Toca una entrega para ver el detalle · Destape Rápido</footer>
  {config_script}
  {script}
  {js_estado}
</body>
</html>
"""


def main() -> None:
    args = [a for a in sys.argv[1:] if a != "--nuevo"]
    nuevo = "--nuevo" in sys.argv[1:]
    out = Path(args[0]) if args else DEFAULT_OUT
    try:
        data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        sys.exit(f"❌ No se encontró {DATA_PATH}")
    except json.JSONDecodeError as e:
        sys.exit(f"❌ entregas.json tiene un error de formato: {e}")

    out.write_text(construir_html(data, nuevo), encoding="utf-8")
    # (24-nov-2026) sin ruta: también la vista previa de la página única, al lado (listado-nuevo.html)
    if not args:
        DEFAULT_OUT.with_name("listado-nuevo.html").write_text(construir_html(data, True), encoding="utf-8")
    # (15-nov-2026) ya no se hornean tarjetas: las entregas llegan de Supabase al abrir la página
    print(f"✅ Listado generado: {out}  (las entregas llegan en vivo desde Supabase)")


if __name__ == "__main__":
    main()
