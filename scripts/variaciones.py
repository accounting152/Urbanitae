"""Añade a data/raw/novedades.json las subidas y bajadas significativas de cada proyecto en curso.

- "ultima": rentabilidad total esperada ahora frente a la actualización anterior
  (data/raw/anterior/inversiones_<titular>_<fecha>.csv), si cambia 3 puntos o más.
- "inicio": rentabilidad y TIR actualizadas frente a lo previsto al invertir (tabla «Evolución
  de mis proyectos» de Urbanitae), si la rentabilidad se desvía 5 puntos o más o la TIR 3 o más.

Uso: python3 scripts/variaciones.py 2026-11-17
"""
import csv, json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UMBRAL_ULTIMA, UMBRAL_RENT, UMBRAL_TIR = 3, 5, 3


def num(s):
    s = (s or "").strip()
    return None if s in ("-", "") else float(s.replace("€", "").replace("%", "").replace(".", "").replace(",", "."))


def main(fecha_anterior):
    nov_path = ROOT / "data" / "raw" / "novedades.json"
    nov = json.load(open(nov_path, encoding="utf-8"))
    for t, bloque in nov["titulares"].items():
        new = list(csv.DictReader(open(ROOT / "data" / t / "inversiones.csv", encoding="utf-8")))
        old_f = ROOT / "data" / "raw" / "anterior" / f"inversiones_{t}_{fecha_anterior}.csv"
        old = {r["id"]: r for r in csv.DictReader(open(old_f, encoding="utf-8"))} if old_f.exists() else {}
        ev = {}
        ev_f = ROOT / "data" / "raw" / f"evolucion_{t}.txt"
        if ev_f.exists():
            for line in open(ev_f, encoding="utf-8"):
                if not line.startswith("#") and line.strip():
                    c = line.rstrip("\n").split(";")
                    ev[c[0].strip()] = c
        ultima, inicio = [], []
        for r in new:
            if r["estado"] != "En curso":
                continue
            ahora = float(r["rentabilidad_total_pct"])
            o = old.get(r["id"])
            if o and o["rentabilidad_total_pct"]:
                antes = float(o["rentabilidad_total_pct"])
                if abs(ahora - antes) >= UMBRAL_ULTIMA:
                    ultima.append([r["proyecto"], round(antes, 2), round(ahora, 2)])
            e = ev.get(r["proyecto"].strip())
            if e:
                re_, ra, te, ta = num(e[1]), num(e[2]), num(e[3]), num(e[4])
                if None not in (re_, ra, te, ta) and (abs(ra - re_) >= UMBRAL_RENT or abs(ta - te) >= UMBRAL_TIR):
                    inicio.append([r["proyecto"], re_, ra, te, ta])
        ultima.sort(key=lambda x: x[2] - x[1])
        inicio.sort(key=lambda x: x[2] - x[1])
        bloque["variaciones"] = {"ultima": ultima, "inicio": inicio}
        print(t, "última:", len(ultima), "vs inicio:", len(inicio))
    json.dump(nov, open(nov_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "2026-11-17")
