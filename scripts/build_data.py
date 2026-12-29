"""Genera los CSV/JSON limpios a partir de los datos extraídos de Urbanitae.

Entrada:  data/raw/inversiones_<titular>.tsv, data/raw/calendario_<titular>.json
Salida:   data/<titular>/inversiones.csv, data/<titular>/pagos.csv, data/<titular>/resumen.json
"""
import csv, json, sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODELO = {"LENDING": "Préstamo", "SOLD": "Plusvalía", "RENT": "Rentas"}
FASE = {"FORMALIZED": "En curso", "FUNDED": "En curso", "CLOSED": "Cerrado", "CANCELED": "Cancelado"}
# Préstamos en los que el calendario de Urbanitae solo muestra el próximo cupón y no la
# devolución del capital: vencimiento estimado a partir del plazo de la ficha del proyecto.
VENC_MANUAL = {
}
Q_MID = {"Q1": (2, 15), "Q2": (5, 15), "Q3": (8, 15), "Q4": (11, 15)}


def num(v):
    return float(v) if v not in ("", None) else None


def meses(d0, d1):
    if not d0 or not d1:
        return None
    a, b = date.fromisoformat(d0[:10]), date.fromisoformat(d1[:10])
    return round((b - a).days / 30.44)


def xirr(flows):
    """flows: [(date, amount)] — TIR anual por bisección."""
    if not flows or all(a <= 0 for _, a in flows) or all(a >= 0 for _, a in flows):
        return None
    t0 = min(d for d, _ in flows)
    f = lambda r: sum(a / (1 + r) ** ((d - t0).days / 365) for d, a in flows)
    lo, hi = -0.99, 5.0
    if f(lo) * f(hi) > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        if f(lo) * f(mid) <= 0:
            hi = mid
        else:
            lo = mid
    return round(mid * 100, 2)


def numes(s):
    s = s.strip()
    return None if s in ("-", "") else float(s.replace("€", "").replace("%", "").replace(".", "").replace(",", "."))


def aplicar_evolucion(titular, inv, cal):
    """Si existe data/raw/evolucion_<titular>.txt (tabla «Evolución de mis proyectos» de la web
    nueva de Urbanitae), sus cifras mandan para los proyectos en curso: total a recibir, pendiente,
    cierre estimado y TIR estimada/actualizada."""
    f = ROOT / "data" / "raw" / f"evolucion_{titular}.txt"
    if not f.exists():
        return
    by_name = {r["nombre"].strip(): r for r in inv}
    for line in open(f, encoding="utf-8"):
        if line.startswith("#") or not line.strip():
            continue
        c = line.rstrip("\n").split(";")
        r = by_name.get(c[0].strip())
        if not r:
            continue
        # Previsto al invertir y actual/final, para la comparativa (también en cerrados).
        r["_rent_prev"], r["_rent_act"], r["_tir_prev"], r["_tir_act"] = numes(c[1]), numes(c[2]), numes(c[3]), numes(c[4])
        if FASE.get(r["fase"]) != "En curso":
            continue
        pid = r["id"]
        r["target_irr"], r["actual_irr"] = c[3].replace("%", "").replace(",", ".").replace("-", ""), c[4].replace("%", "").replace(",", ".").replace("-", "")
        # «Ganancia estimada» de la web es la previsión inicial; el total esperado hoy sale de
        # la rentabilidad actualizada. Lo ya cobrado = previsión inicial − pendiente que muestra la web.
        inicial, pend_web, cierre = numes(c[6]), numes(c[7]), c[8].strip()
        rent_act = numes(c[2]) if numes(c[2]) is not None else numes(c[1])
        invertido = numes(c[5])
        total = round(invertido * (1 + rent_act / 100), 2) if rent_act is not None else inicial
        cobrado = (inicial or 0) - (pend_web or 0)
        pend = round(max(total - cobrado, 0), 2)
        if total is not None:
            cal["totalRefunds"][pid] = total
        cal["paymentPeriods"] = [p for p in cal["paymentPeriods"] if not (p[0] == pid and not p[5])]
        if pend and cierre not in ("-", ""):
            q, y = cierre.split()
            cal["paymentPeriods"].append([pid, None, "Q" + q[1], y, pend, False])


def build(titular):
    raw = ROOT / "data" / "raw"
    inv = list(csv.DictReader(open(raw / f"inversiones_{titular}.tsv", encoding="utf-8"), delimiter="\t"))
    cal = json.load(open(raw / f"calendario_{titular}.json", encoding="utf-8"))
    aplicar_evolucion(titular, inv, cal)
    pagos = []
    for pid, pdate, q, y, amt, done in cal["paymentPeriods"]:
        m, d = Q_MID[q]
        pagos.append({
            "id": pid, "estado": "cobrado" if done else "previsto",
            "fecha": pdate or "", "trimestre": f"{y}-{q}",
            "fecha_estimada": pdate or date(int(y), m, d).isoformat(),
            "importe_bruto": amt,
        })
    names = {r["id"]: r["nombre"] for r in inv}
    total_ref = cal["totalRefunds"]

    out = []
    for r in inv:
        pid, imp = r["id"], float(r["importe"])
        mis = [p for p in pagos if p["id"] == pid]
        cobrado = round(sum(p["importe_bruto"] for p in mis if p["estado"] == "cobrado"), 2)
        pendiente = round(sum(p["importe_bruto"] for p in mis if p["estado"] == "previsto"), 2)
        prev = [p for p in mis if p["estado"] == "previsto"]
        venc = max((p["fecha_estimada"] for p in prev), default="")
        venc_q = max((p["trimestre"] for p in prev), default="")
        manual = VENC_MANUAL.get(pid) if r["fase"] not in ("CLOSED", "CANCELED") else None
        if manual:
            venc_q = manual[0]
            y, q = venc_q.split("-")
            venc = date(int(y), *Q_MID[q]).isoformat()
        if r["fase"] in ("CLOSED", "CANCELED"):
            devuelto = num(r["devuelto"]) or cobrado
            total_esperado = devuelto
        else:
            total_esperado = total_ref.get(pid, round(cobrado + pendiente, 2))
        # Flujos para la TIR: lo ya cobrado en su fecha y lo que falta hasta el total
        # esperado por Urbanitae, al vencimiento estimado.
        flows = [(date.fromisoformat(r["fecha_inversion"]), -imp)]
        flows += [(date.fromisoformat(p["fecha_estimada"][:10]), p["importe_bruto"])
                  for p in mis if p["estado"] == "cobrado"]
        falta = round(total_esperado - cobrado, 2)
        nota = ""
        if r["fase"] not in ("CLOSED", "CANCELED"):
            if falta > 0 and venc:
                flows.append((date.fromisoformat(venc[:10]), falta))
            if manual:
                nota = manual[1]
            elif abs(falta - pendiente) > max(50, 0.02 * total_esperado):
                nota = (f"El calendario muestra {pendiente:.2f} € pendientes; para llegar al total "
                        f"esperado faltan {falta:.2f} €")
        ultimo = max((p["fecha_estimada"][:10] for p in mis), default="")
        activo = num(r["activo"])
        if activo is None:
            activo = 0.0 if r["fase"] in ("CLOSED", "CANCELED") else imp
        out.append({
            "titular": titular, "id": pid, "proyecto": r["nombre"],
            "url": f"https://urbanitae.com/es/menuPrivado/proyecto/{pid}/",
            "modelo": MODELO.get(r["modelo"], r["modelo"]), "estado": FASE.get(r["fase"], r["fase"]),
            "promotor": r["promotor"], "fecha_inversion": r["fecha_inversion"],
            "fecha_financiado": r["fecha_financiado"],
            "importe_invertido": imp, "capital_activo": activo,
            "cobrado_bruto": cobrado, "pendiente_calendario_bruto": pendiente,
            "pendiente_hasta_total_bruto": max(falta, 0) if FASE.get(r["fase"]) == "En curso" else 0,
            "total_esperado_bruto": total_esperado,
            "beneficio_esperado": round(total_esperado - imp, 2),
            "rentabilidad_total_pct": round((total_esperado / imp - 1) * 100, 2),
            "tir_calculada_pct": xirr(flows),
            # TIR a mostrar: la actualizada/real de Urbanitae si la hay; si no, la calculada.
            "tir_anual_pct": num(r["actual_irr"]) if num(r["actual_irr"]) is not None else xirr(flows),
            "tir_fuente": "Urbanitae" if num(r["actual_irr"]) is not None else "calculada",
            "tir_objetivo_pct": num(r["target_irr"]), "tir_real_pct": num(r["actual_irr"]),
            "plazo_objetivo_meses": num(r["plazo_obj_meses"]), "plazo_real_meses": num(r["plazo_real_meses"]),
            "vencimiento_trimestre": venc_q, "vencimiento_estimado": venc[:10],
            "rent_prevista_pct": r.get("_rent_prev", num(r["target_coc"])),
            "rent_actual_pct": r.get("_rent_act", num(r["actual_coc"])),
            "tir_prevista_pct": r.get("_tir_prev", num(r["target_irr"])),
            "tir_actual_pct": r.get("_tir_act", num(r["actual_irr"])),
            "meses_hasta_vencimiento": meses(r["fecha_inversion"], venc[:10] or ultimo),
            "ultimo_pago": ultimo, "participacion_pct": num(r["participacion_pct"]),
            "nota": nota,
        })

    dest = ROOT / "data" / titular
    dest.mkdir(parents=True, exist_ok=True)
    with open(dest / "inversiones.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
        w.writeheader(); w.writerows(out)
    with open(dest / "pagos.csv", "w", newline="", encoding="utf-8") as f:
        rows = [{"titular": titular, "proyecto": names.get(p["id"], p["id"]), **p} for p in pagos]
        rows.sort(key=lambda p: p["fecha_estimada"])
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader(); w.writerows(rows)
    resumen = dict(cal["resumen_cartera"])
    resumen.update({
        "titular": titular, "n_inversiones": len(out),
        "n_en_curso": sum(o["estado"] == "En curso" for o in out),
        "capital_activo": round(sum(o["capital_activo"] for o in out), 2),
        "cobrado_bruto": round(sum(p["importe_bruto"] for p in pagos if p["estado"] == "cobrado"), 2),
        "pendiente_bruto": round(sum(p["importe_bruto"] for p in pagos if p["estado"] == "previsto"), 2),
    })
    json.dump(resumen, open(dest / "resumen.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    return out, pagos, resumen


if __name__ == "__main__":
    for t in sys.argv[1:] or ["fj"]:
        o, p, r = build(t)
        print(json.dumps(r, ensure_ascii=False, indent=1))
