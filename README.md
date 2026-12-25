# Relazioni scialpinismo

Pagina web con le relazioni di scialpinismo degli ultimi 7 giorni (Camptocamp, Gulliver, Gipfelbuch, Skitour, OverTheTop, Skitourenportal), divise per paese.

- `index.html` – la pagina (chiede una password e decifra i dati nel browser)
- `gite.enc.json` – l'archivio delle gite, cifrato (AES-GCM, chiave da password con PBKDF2)
- `scripts/aggiorna.py` – aggiunge le gite nuove e ricifra l'archivio (password in `SCIALP_PASSWORD`)
