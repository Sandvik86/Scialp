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
  {"id": "c2c-123", "fonte": "Camptocamp"|"Gulliver"|"Gipfelbuch"|"Skitour",
   "titolo": str, "url": "https://...", "data": "YYYY-MM-DD", "paese": "IT"|"FR"|"CH",
   "zona": str, "dislivello": int, "quota": int, "condizioni": str, "autore": str}
  (i campi sconosciuti si omettono)
"""
import base64, json, os, sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENC = os.path.join(ROOT, "gite.enc.json")
ITER = 250_000
FONTI = {"Camptocamp", "Gulliver", "Gipfelbuch", "Skitour"}
PAESI = {"IT", "FR", "CH"}
CAMPI = ["fonte", "titolo", "url", "data", "paese", "zona", "dislivello", "quota", "condizioni", "autore"]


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


def clean(g):
    if not isinstance(g, dict) or not g.get("id"):
        return None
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
    oggi = datetime.now(ZoneInfo("Europe/Rome")).date()
    limite = (oggi - timedelta(days=8)).isoformat()
    gite = sorted((g for g in have.values() if g["data"] >= limite), key=lambda g: (g["data"], g["id"]), reverse=True)
    payload["gite"] = gite
    payload["aggiornato"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if stato_path:
        payload["fonti"] = json.load(open(stato_path))
    save(payload)
    print("Nuove:", dict(added) or 0, "| Totale:", len(gite), "| Tolte perché vecchie:", len(have) - len(gite))


def info():
    p = load()
    print("Aggiornato:", p.get("aggiornato"), "| Fonti:", p.get("fonti"))
    print("Per fonte:", dict(Counter(g["fonte"] for g in p["gite"])))
    print("Per data:", dict(sorted(Counter(g["data"] for g in p["gite"]).items())))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["merge"] and len(a) >= 2:
        merge(a[1], a[a.index("--stato") + 1] if "--stato" in a else None)
    elif a[:1] == ["info"]:
        info()
    elif a[:1] == ["ids"]:
        print("\n".join(g["id"] for g in load()["gite"]))
    else:
        sys.exit(__doc__)
