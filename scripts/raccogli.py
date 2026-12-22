#!/usr/bin/env python3
"""Raccoglie le gite degli ultimi 7 giorni da Camptocamp, Gipfelbuch e Skitour
leggendo direttamente i siti (Gulliver no: rifiuta le richieste automatiche).

Uso:
  python3 scripts/raccogli.py --ids /tmp/ids.txt --out /tmp/auto.json --stato /tmp/stato_auto.json

--ids   file con gli id già in archivio (da `aggiorna.py ids`): per quelli non
        si scaricano le pagine di dettaglio.
Scrive in --out la lista delle gite nuove nel formato di aggiorna.py merge
(campi gb_* e st_* in lingua originale: la traduzione la fa aggiorna.py) e in
--stato lo stato di ogni fonte ("ok, N" oppure il motivo dell'errore).
"""
import argparse
import html
import json
import re
import sys
import time
import urllib.request
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

UA = "Mozilla/5.0 (compatible; RelazioniScialp/1.0; uso privato non commerciale)"
OGGI = datetime.now(ZoneInfo("Europe/Rome")).date()
DA = OGGI - timedelta(days=6)
PAUSA = 1.5  # secondi tra due pagine dello stesso sito


def get(url, tentativi=2):
    for t in range(tentativi):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "it,fr,de;q=0.8"})
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.read().decode("utf-8", errors="replace")
        except Exception as e:  # noqa: BLE001
            err = e
            if getattr(e, "code", None) == 429 or t + 1 < tentativi:
                time.sleep(5 * (t + 1))
    raise err


def testo(s):
    return html.unescape(re.sub(r"<[^>]+>", " ", s or "")).replace("\xa0", " ").strip()


def spazi(s):
    return re.sub(r"\s+", " ", s or "").strip()


def nel_periodo(d):
    return DA <= d <= OGGI


# ---------------------------------------------------------------- Camptocamp
PAESI_C2C = {"italia": "IT", "italy": "IT", "italie": "IT", "francia": "FR", "france": "FR",
             "svizzera": "CH", "suisse": "CH", "switzerland": "CH", "schweiz": "CH",
             "austria": "AT", "autriche": "AT", "österreich": "AT", "oesterreich": "AT"}


def c2c_titolo(doc):
    locs = doc.get("locales") or []
    loc = next((l for l in locs if l.get("lang") == "it"), locs[0] if locs else {})
    t = loc.get("title") or ""
    pre = loc.get("title_prefix")
    return f"{pre} : {t}" if pre and not t.startswith(pre) else t


def camptocamp(ids):
    out, totale, offset = [], None, 0
    while True:
        url = (f"https://api.camptocamp.org/outings?act=skitouring&date={DA},{OGGI}"
               f"&limit=100&offset={offset}&pl=it")
        d = json.loads(get(url))
        totale = d.get("total", 0)
        docs = d.get("documents") or []
        for doc in docs:
            paese, zona = None, None
            for a in doc.get("areas") or []:
                nome = ((a.get("locales") or [{}])[0].get("title") or "")
                if a.get("area_type") == "country":
                    paese = PAESI_C2C.get(nome.lower(), paese)
                elif a.get("area_type") == "range" and not zona:
                    zona = nome
            if not paese:
                continue
            g = {"id": f"c2c-{doc['document_id']}", "fonte": "Camptocamp", "titolo": c2c_titolo(doc),
                 "url": f"https://www.camptocamp.org/outings/{doc['document_id']}",
                 "data": doc.get("date_start"), "paese": paese, "zona": zona,
                 "dislivello": doc.get("height_diff_up"), "quota": doc.get("elevation_max"),
                 "condizioni": {"excellent": "eccellenti", "good": "buone", "average": "medie",
                                "poor": "scarse", "awful": "pessime"}.get(doc.get("condition_rating")),
                 "autore": (doc.get("author") or {}).get("name")}
            out.append({k: v for k, v in g.items() if v not in (None, "")})
        offset += 100
        if not docs or offset >= totale:
            break
        time.sleep(PAUSA)
    return out, len(out)


# ---------------------------------------------------------------- Gipfelbuch
def gipfelbuch(ids):
    s = get("https://www.gipfelbuch.ch/verhaeltnisse/uebersicht")
    out, trovate = [], 0
    for art in re.findall(r'<article class="item list-item[^"]*" id="conditions(\d+)">(.*?)</article>', s, re.S):
        num, blk = art
        m = re.search(r'<a href="(/verhaeltnisse/[^"]+)"', blk)
        if not m or "skitour" not in m.group(1):
            continue
        dm = re.search(r'(\d{2})\.(\d{2})\.(\d{4})</span>', blk)
        rm = re.search(r'<span class="right">([^<]+)</span>', blk)
        tm = re.search(r"<h2>(.*?)</h2>", blk, re.S)
        if not (dm and rm and tm):
            continue
        d = date(int(dm.group(3)), int(dm.group(2)), int(dm.group(1)))
        reg = testo(rm.group(1))
        pm = re.match(r"(CH|I|F|A)\s*-\s*(.+)", reg)
        if not pm or not nel_periodo(d):
            continue
        trovate += 1
        gid = f"gb-{num}"
        if gid in ids:
            continue
        titolo = spazi(testo(tm.group(1)))
        qm = re.search(r"\((\d{3,4})\s*m\)", titolo)
        am = re.search(r'data-tooltip="Autor: ([^"]+)"', blk)
        g = {"id": gid, "fonte": "Gipfelbuch", "titolo": titolo, "url": "https://www.gipfelbuch.ch" + m.group(1),
             "data": d.isoformat(), "paese": {"CH": "CH", "I": "IT", "F": "FR", "A": "AT"}[pm.group(1)],
             "zona": spazi(pm.group(2)), "quota": int(qm.group(1)) if qm else None,
             "autore": html.unescape(am.group(1)) if am else None}
        try:
            time.sleep(PAUSA)
            p = get(g["url"])
            vm = re.search(r'#smiley\d*"></use></svg></i><span>([^<]+)</span>', p)
            nm = re.search(r'#schnee"></use></svg></i><span>(.*?)</span>', p, re.S)
            hm = re.search(r'#hoehenmeter"></use></svg><br>\s*(\d+)\s*hm', p)
            if vm:
                g["gb_valutazione"] = spazi(testo(vm.group(1)))
            if nm:
                neve = testo(nm.group(1).replace("<br>", "\n"))
                o = re.search(r"Oben:\s*([^\n]+)", neve)
                u = re.search(r"Unten:\s*([^\n]+)", neve)
                if o:
                    g["gb_neve_alto"] = spazi(o.group(1))
                if u:
                    g["gb_neve_basso"] = spazi(u.group(1))
            if hm:
                g["dislivello"] = int(hm.group(1))
        except Exception as e:  # noqa: BLE001
            print(f"Gipfelbuch {gid}: dettaglio non letto ({e})", file=sys.stderr)
        out.append({k: v for k, v in g.items() if v not in (None, "")})
    return out, trovate


# ---------------------------------------------------------------- Skitour
CH_MASSIFS = ("vaud", "valais", "fribourg", "bern", "berne", "suisse", "tessin", "grisons", "uri", "glaris", "gothard")
IT_MASSIFS = ("aoste", "italie", "piémont", "piemont", "lombardie")


def skitour(ids):
    s = get("https://skitour.fr/")
    tab = s[s.find("<table"):s.find("</table>")]
    out, trovate, corrente = [], 0, None
    for riga in re.findall(r"<tr>(.*?)</tr>", tab, re.S):
        celle = re.findall(r"<td[^>]*>(.*?)</td>", riga, re.S)
        if len(celle) < 3:
            continue
        dm = re.match(r"\s*(\d{2})\.(\d{2})", celle[0])
        if dm:
            g_, m_ = int(dm.group(1)), int(dm.group(2))
            anno = OGGI.year - 1 if m_ > OGGI.month else OGGI.year
            corrente = date(anno, m_, g_)
        sm = re.search(r'href="/sorties/(\d+)">(.*?)</a>', celle[1], re.S)
        if not sm or not corrente or not nel_periodo(corrente):
            continue
        trovate += 1
        gid = f"st-{sm.group(1)}"
        if gid in ids:
            continue
        mm = re.search(r'\(<a[^>]*href="/sorties/[^"]+">(.*?)</a>\)', celle[1], re.S)
        massiccio = spazi(testo(mm.group(1))) if mm else None
        low = (massiccio or "").lower()
        paese = "CH" if any(k in low for k in CH_MASSIFS) else "IT" if any(k in low for k in IT_MASSIFS) else "FR"
        g = {"id": gid, "fonte": "Skitour", "titolo": spazi(testo(sm.group(2))),
             "url": f"https://skitour.fr/sorties/{sm.group(1)}", "data": corrente.isoformat(),
             "paese": paese, "zona": massiccio, "autore": spazi(testo(celle[2]))}
        try:
            time.sleep(PAUSA)
            p = get(g["url"])
            km = re.search(r"Skiabilit[ée]\s*:\s*</strong>(.*?)</p>", p, re.S)
            dn = re.search(r"Dénivelé\s*:\s*</strong>\s*(\d+)", p)
            if km:
                parola = re.sub(r"[^\w\s'-]", "", testo(km.group(1)), flags=re.U).strip()
                if parola:
                    g["st_skiabilite"] = parola
            if dn:
                g["dislivello"] = int(dn.group(1))
        except Exception as e:  # noqa: BLE001
            print(f"Skitour {gid}: dettaglio non letto ({e})", file=sys.stderr)
        out.append({k: v for k, v in g.items() if v not in (None, "")})
    return out, trovate


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--stato", required=True)
    a = ap.parse_args()
    ids = set(open(a.ids).read().split())
    tutte, stato = [], {}
    for nome, f in (("Camptocamp", camptocamp), ("Gipfelbuch", gipfelbuch), ("Skitour", skitour)):
        try:
            nuove, n = f(ids)
            nuove = [g for g in nuove if g["id"] not in ids]
            tutte += nuove
            stato[nome] = f"ok, {n}"
            print(f"{nome}: {n} nel periodo, {len(nuove)} nuove")
        except Exception as e:  # noqa: BLE001
            stato[nome] = f"errore: {str(e)[:120]}"
            print(f"{nome}: ERRORE {e}", file=sys.stderr)
    json.dump(tutte, open(a.out, "w"), ensure_ascii=False, indent=0)
    json.dump(stato, open(a.stato, "w"), ensure_ascii=False)


if __name__ == "__main__":
    main()
