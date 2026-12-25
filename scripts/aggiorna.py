#!/usr/bin/env python3
"""Gestisce gite.enc.json, l'archivio cifrato delle relazioni di scialpinismo.

La password si passa nella variabile d'ambiente SCIALP_PASSWORD (mai nel repository).

Comandi:
  python3 scripts/aggiorna.py merge NUOVE.json [--stato STATO.json]
      Aggiunge le gite di NUOVE.json (lista di oggetti con "id" e i campi della gita)
      che non sono già presenti, toglie quelle più vecchie di 8 giorni, aggiorna
      l'ora e lo stato delle fonti, e riscrive gite.enc.json cifrato.
  python3 scripts/aggiorna.py info
      Stampa quante gite ci sono per fonte e per data.
  python3 scripts/aggiorna.py ids
      Stampa gli id già presenti, uno per riga.

Formato di una gita:
  {"id": "c2c-123", "fonte": "Camptocamp"|"Gulliver"|"Gipfelbuch"|"Skitour"|"OverTheTop"|"Skitourenportal",
   "titolo": str, "url": "https://...", "data": "YYYY-MM-DD", "paese": "IT"|"FR"|"CH"|"AT",
   "zona": str, "dislivello": int, "quota": int, "condizioni": str, "autore": str}
  (i campi sconosciuti si omettono)
  Per Gipfelbuch, al posto di "condizioni" si possono passare i valori in tedesco
  copiati dalla pagina della relazione: "gb_valutazione" (es. ausgezeichnet, gut, machbar,
  schlecht), "gb_neve_alto" e "gb_neve_basso" (es. Pulver, Nass, Hart, Bruchharsch):
  lo script li traduce in italiano.
  Per Skitour, allo stesso modo, "st_skiabilite" (es. Excellente, Bonne, Moyenne, Mauvaise)
  copiato dalla pagina della sortie: lo script lo traduce.
  Per Gulliver: "gul_stelle" (lista dei voti 1-5 delle relazioni di quel giorno),
  "gul_autori" (lista degli autori) e "gul_difficolta" (es. MS, BS, BSA): lo script compone
  "★ 4/5, 5/5 · difficoltà MS" e l'autore.

  python3 scripts/aggiorna.py patch CORREZIONI.json
      Aggiorna campi (condizioni, gb_*, dislivello, quota…) di gite già presenti, per id.
"""
import base64, json, os, re, sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENC = os.path.join(ROOT, "gite.enc.json")
ITER = 250_000
FONTI = {"Camptocamp", "Gulliver", "Gipfelbuch", "Skitour", "OverTheTop", "Skitourenportal"}
PAESI = {"IT", "FR", "CH", "AT"}
CAMPI = ["fonte", "titolo", "url", "data", "paese", "zona", "reg", "dislivello", "quota", "condizioni", "autore"]


def password():
    p = os.environ.get("SCIALP_PASSWORD", "")
    if not p:
        sys.exit("Manca la variabile d'ambiente SCIALP_PASSWORD")
    return p.encode()


def key(salt):
    return PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=ITER).derive(password())


def load():
    if not os.path.exists(ENC):
        return {"aggiornato": None, "fonti": {}, "gite": []}
    env = json.load(open(ENC))
    salt, iv, ct = (base64.b64decode(env[k]) for k in ("salt", "iv", "ct"))
    try:
        plain = AESGCM(key(salt)).decrypt(iv, ct, None)
    except Exception:
        sys.exit("Password errata: impossibile decifrare gite.enc.json")
    return json.loads(plain)


def save(payload):
    salt, iv = os.urandom(16), os.urandom(12)
    ct = AESGCM(key(salt)).encrypt(iv, json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode(), None)
    b = lambda x: base64.b64encode(x).decode()
    env = {"v": 1, "kdf": "PBKDF2-SHA256", "iter": ITER, "salt": b(salt), "iv": b(iv), "ct": b(ct),
           "aggiornato": payload.get("aggiornato")}
    with open(ENC, "w") as f:
        json.dump(env, f)
        f.write("\n")


GB_VALUTAZIONE = {"ausgezeichnet": "eccellenti", "sehr gut": "eccellenti", "gut": "buone", "machbar": "discrete",
                  "mittel": "medie", "mässig": "medie", "schlecht": "scarse", "sehr schlecht": "pessime"}
GB_NEVE = {"pulver": "polvere", "nass": "bagnata", "hart": "dura", "bruchharsch": "crosta che cede",
           "harsch": "crosta", "sulz": "trasformata", "firn": "firn", "pappschnee": "pesante", "faulschnee": "marcia",
           "pressschnee": "pressata", "windgepresst": "ventata", "triebschnee": "ventata", "eis": "ghiaccio",
           "vereist": "ghiacciata", "zu wenig": "poca neve", "kein schnee": "senza neve", "aper": "senza neve",
           "nassschnee": "bagnata", "neuschnee": "fresca", "piste": "pista"}


ST_SKIABILITE = {"excellente": "eccellenti", "très bonne": "eccellenti", "bonne": "buone", "moyenne": "medie",
                 "correcte": "discrete", "médiocre": "mediocri", "mediocre": "mediocri", "mauvaise": "scarse", "très mauvaise": "pessime", "exécrable": "pessime",
                 "execrable": "pessime"}


def st_condizioni(g):
    """Traduce st_skiabilite (francese di Skitour) in italiano."""
    v = str(g.get("st_skiabilite") or "").strip()
    v = "".join(c for c in v if c.isalpha() or c in " éèêàç'-").strip().lower()
    return ST_SKIABILITE.get(v, v) if v and v != "-" else None


def gul_condizioni(g, difficolta=None):
    """Gulliver: gul_stelle (lista di voti 1-5 delle relazioni del giorno) + difficoltà."""
    stelle = []
    for s in g.get("gul_stelle") or []:
        try:
            s = int(s)
        except (TypeError, ValueError):
            continue
        if 1 <= s <= 5:
            stelle.append(f"{s}/5")
    diff = difficolta or g.get("gul_difficolta")
    parti = []
    if stelle:
        parti.append("★ " + ", ".join(stelle))
    if diff:
        parti.append(f"difficoltà {diff}")
    return " · ".join(parti) or None


def gb_condizioni(g):
    """Traduce i campi gb_valutazione / gb_neve_alto / gb_neve_basso (tedesco di Gipfelbuch) in italiano."""
    tr = lambda d, v: d.get(str(v).strip().lower(), str(v).strip()) if v and str(v).strip() not in ("-", "") else None
    val, alto, basso = tr(GB_VALUTAZIONE, g.get("gb_valutazione")), tr(GB_NEVE, g.get("gb_neve_alto")), tr(GB_NEVE, g.get("gb_neve_basso"))
    neve = None
    if alto and basso:
        neve = f"neve {alto}" if alto == basso else f"neve {alto} in alto, {basso} in basso"
    elif alto or basso:
        neve = f"neve {alto or basso}"
    return " · ".join(x for x in (val, neve) if x) or None


PV_PROVINCE = {"TO", "CN", "AO", "VB", "VC", "BI", "NO", "AL", "AT"}
PV_PAROLE = ("piemonte", "valle d'aosta", "aoste", "piémont", "mercantour", "alpes maritimes italiennes",
             "alpes cozie", "alpi cozie", "alpi graie", "gran paradiso", "alpi pennine", "monte rosa", "alpi marittime",
             "alpi lepontine occidentali")
RI_PAROLE = ("lombardia", "lombardie", "veneto", "trentino", "alto adige", "friuli", "liguria", "emilia", "toscana",
             "lazio", "abruzzo", "marche", "umbria", "molise", "campania", "basilicata", "calabria", "sicilia",
             "orobie", "retiche", "adamello", "dolomiti", "prealpi", "appennin", "lepontine orientali")


def classifica_reg(g):
    """Per le gite in Italia: 'PV' = Piemonte e Valle d'Aosta, 'RI' = resto d'Italia."""
    if g.get("reg") in ("PV", "RI"):
        return g["reg"]
    zona = str(g.get("zona") or "")
    low = zona.lower()
    if any(k in low for k in RI_PAROLE):
        return "RI"
    if any(k in low for k in PV_PAROLE):
        return "PV"
    m = re.search(r"\(([A-Z]{2})\)|^([A-Z]{2}),", zona)
    if m:
        return "PV" if (m.group(1) or m.group(2)) in PV_PROVINCE else "RI"
    return "RI"


def clean(g):
    if not isinstance(g, dict) or not g.get("id"):
        return None
    if any(k in g for k in ("gb_valutazione", "gb_neve_alto", "gb_neve_basso")) and not g.get("condizioni"):
        g = dict(g, condizioni=gb_condizioni(g))
    if "st_skiabilite" in g and not g.get("condizioni"):
        g = dict(g, condizioni=st_condizioni(g))
    if ("gul_stelle" in g or "gul_difficolta" in g) and not g.get("condizioni"):
        g = dict(g, condizioni=gul_condizioni(g))
    if g.get("gul_autori") and not g.get("autore"):
        g = dict(g, autore=", ".join(str(a) for a in g["gul_autori"]))
    if g.get("paese") == "IT" and not g.get("reg"):
        g = dict(g, reg=classifica_reg(g))
    out = {"id": str(g["id"])[:120]}
    for k in CAMPI:
        v = g.get(k)
        if v is None or v == "":
            continue
        if k in ("dislivello", "quota"):
            try:
                v = int(v)
            except (TypeError, ValueError):
                continue
        else:
            v = str(v)
        out[k] = v
    if g.get("ripido") in (True, 1, "1", "true", "si", "sì"):
        out["ripido"] = True  # gita di sci ripido (Gulliver, sezione sci-ripido)
    if out.get("fonte") not in FONTI or out.get("paese") not in PAESI:
        return None
    if not str(out.get("url", "")).startswith("https://") or len(out.get("data", "")) != 10 or not out.get("titolo"):
        return None
    return out


def merge(path, stato_path=None):
    payload = load()
    have = {g["id"]: g for g in payload.get("gite", [])}
    new = json.load(open(path))
    added = Counter()
    for g in new:
        c = clean(g)
        if c and c["id"] not in have:
            have[c["id"]] = c
            added[c["fonte"]] += 1
    for g in have.values():  # classifica anche le gite già presenti
        if g.get("paese") == "IT" and not g.get("reg"):
            g["reg"] = classifica_reg(g)
    oggi = datetime.now(ZoneInfo("Europe/Rome")).date()
    limite = (oggi - timedelta(days=8)).isoformat()
    gite = sorted((g for g in have.values() if g["data"] >= limite), key=lambda g: (g["data"], g["id"]), reverse=True)
    payload["gite"] = gite
    payload["aggiornato"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if stato_path:
        payload["fonti"] = {**(payload.get("fonti") or {}), **json.load(open(stato_path))}  # aggiorna solo le fonti indicate
    save(payload)
    print("Nuove:", dict(added) or 0, "| Totale:", len(gite), "| Tolte perché vecchie:", len(have) - len(gite))


def patch(path):
    """Aggiorna i campi di gite già presenti (stesso id). Accetta anche i campi gb_*."""
    payload = load()
    have = {g["id"]: g for g in payload.get("gite", [])}
    n = 0
    for p in json.load(open(path)):
        if not isinstance(p, dict) or p.get("id") not in have:
            continue
        g = have[p["id"]]
        if any(k in p for k in ("gb_valutazione", "gb_neve_alto", "gb_neve_basso")):
            c = gb_condizioni(p)
            if c:
                g["condizioni"] = c
        if "st_skiabilite" in p:
            c = st_condizioni(p)
            if c:
                g["condizioni"] = c
        if "gul_stelle" in p:
            vecchia = str(g.get("condizioni") or "")
            diff = vecchia.split("difficoltà ", 1)[1].strip() if "difficoltà " in vecchia else None
            c = gul_condizioni(p, diff)
            if c:
                g["condizioni"] = c
        if p.get("gul_autori"):
            g["autore"] = ", ".join(str(a) for a in p["gul_autori"])
        for k in ("dislivello", "quota"):
            try:
                if p.get(k) not in (None, ""):
                    g[k] = int(p[k])
            except (TypeError, ValueError):
                pass
        for k in ("condizioni", "zona", "autore", "titolo"):
            if p.get(k):
                g[k] = str(p[k])
        n += 1
    save(payload)
    print("Gite aggiornate:", n)


def info():
    p = load()
    print("Aggiornato:", p.get("aggiornato"), "| Fonti:", p.get("fonti"))
    print("Per fonte:", dict(Counter(g["fonte"] for g in p["gite"])))
    print("Per data:", dict(sorted(Counter(g["data"] for g in p["gite"]).items())))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["merge"] and len(a) >= 2:
        merge(a[1], a[a.index("--stato") + 1] if "--stato" in a else None)
    elif a[:1] == ["patch"] and len(a) >= 2:
        patch(a[1])
    elif a[:1] == ["info"]:
        info()
    elif a[:1] == ["ids"]:
        print("\n".join(g["id"] for g in load()["gite"]))
    else:
        sys.exit(__doc__)
