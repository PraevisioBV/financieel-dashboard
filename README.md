# Financieel dashboard (Praevisio)

Financieel dashboard voor kleine Belgische bedrijven die boekhouden in **Exact Online**. Zelfde aanpak en
uitzicht als AmbuMetric, maar een apart product: eigen repository, eigen gebruikers, eigen databases, eigen server-diensten.

```
Exact Online ──(Invantive Bridge Online, OData4)──▶ fin/exact/sync.py (elke nacht) ──▶ SQLite per klant
      ──▶ fin/exact/kpi.py ──▶ FastAPI (fin/app.py) ──▶ web/ (dashboard + PDF-rapport)
```

Werknaam: "Financieel dashboard". Productnaam en subdomein zijn nog niet gekozen (`FIN_APP_NAME`).

## Lokaal starten

```powershell
pip install -r requirements.txt
copy .env.example .env            # zet FIN_COOKIE_SECURE=0 en een FIN_SESSION_SECRET
python -m fin.cli make-demo       # fictieve klant "Demo BV" (2 bedrijven), zonder Exact-login
python -m fin.cli add-user jij@praevisio.be --rol admin
python -m uvicorn fin.app:app --reload --port 8810
```
Open http://127.0.0.1:8810. Bij de eerste aanmelding stel je tweestapsverificatie in (verplicht voor iedereen).

Echte gegevens, lokaal: zet de Invantive-login in `.env` (staat niet in Git; wordt nooit getoond of gelogd):
```
INVANTIVE_ODATA_URL=https://bridge-online.invantive.com/praevisio-exact-online/odata4
INVANTIVE_USER=...
INVANTIVE_PASSWORD=...
```
`sync <slug>` gebruikt die login als de klant niet in het secrets-bestand staat. Op de server staat elke klant in
`/etc/fin/invantive.json`, lokaal kan dat ook in `secrets/invantive.json` (staat niet in Git):
```json
{ "praevisio": { "odata_url": "https://bridge-online.invantive.com/praevisio-exact-online/odata4",
                 "user": "...", "password": "..." } }
```
```powershell
python -m fin.cli add-klant praevisio "Praevisio BV"
python -m fin.cli sync praevisio          # ongeveer 25 seconden
```

## Commando's

| Commando | Wat |
|---|---|
| `add-klant <slug> "<naam>"` | Nieuwe klant (een eigen SQLite-bestand in `data/klanten/`) |
| `add-user <email> --klant <slug>` / `--rol admin` | Gebruiker aanmaken of wachtwoord wijzigen (`--password-stdin` kan) |
| `sync <slug>` | Synchroniseren met Exact Online via Invantive (login uit het secrets-bestand) |
| `sync-all` | Alle klanten met een login (gebruikt door de nachtelijke timer) |
| `import-db <slug> <bestand>` | Klantdatabase van de pc inlezen (na controle), gebruikt door `tools/pc_sync.py` |
| `opties <slug> [618_personeel]` | Rekeningindeling per klant; zonder opties = standaard MAR. Kan ook via Alle klanten |
| `make-demo` | Fictieve klant `demo` opnieuw opbouwen |
| `2fa-uit <email>` | Telefoon kwijt: tweestapsverificatie opnieuw laten instellen |
| `backup` | App-database (gebruikers, klanten) naar `data/backups`, 14 dagen bewaard |

## Pagina's
- **Overzicht**: tegels (omzet, bedrijfskosten, resultaat, liquide middelen, debiteuren, crediteuren) met vergelijking
  met dezelfde periode vorig jaar; omzet en kosten per maand; banksaldi; ouderdom; klanten; grootste kostenrekeningen.
- **Omzet en kosten**: resultatenrekening per maand met subtotalen (brutomarge enkel als rekeningen 60 gebruikt worden,
  EBITDA, EBIT, resultaat), totaal vs vorig jaar, laatste 12 maanden.
- **Cash**: saldo per bankrekening over 24 maanden, verandering per maand, runway (indicatief).
- **Debiteuren en crediteuren**: ouderdom, DSO, per relatie, lijst van vervallen facturen.
- **Klanten**: omzet per klant per maand, aandeel grootste klant en top 5.
- **Uitleg**: begrippen en herkomst (zelfde tekst als in het rapport).
- **Alle klanten** (Praevisio): synchronisatie per klant, gebruikers en tweestap, rekeningindeling, logboek.
- **PDF-rapport**: knop rechtsboven; voorblad, alle pagina's en begrippen in A4 liggend; het afdrukvenster bewaart het als PDF.

## Rekenregels
- Elk cijfer is voor één Exact-bedrijf (division): een Exact-account kan meerdere bedrijven bevatten (bedrijfskeuze rechtsboven).
- Indeling volgens het minimumrekeningenstelsel op het begin van het rekeningnummer (`DEFAULT_MAPPING` in `kpi.py`);
  68/78 en 69/79 tellen niet mee. Per klant kan 618 (bestuurders) onder personeelskosten.
- Standaard t.e.m. de laatste afgesloten maand; de lopende maand kan gekozen worden.
- **Saldi** (cash, grootboek 40 en 44) op het einde van de gekozen maand. Is dat de meest recente maand (de
  standaardkeuze), dan de stand van vandaag: alle boekingen tot en met vandaag, net als de openstaande posten.
  De grafieken blijven per maandeinde. Vergelijking: dezelfde dag of hetzelfde maandeinde een jaar eerder. Een boekjaar met openingsboekingen (type 10)
  start van die boekingen, zodat het klopt of Exact de openingsbalans nu één keer of elk jaar boekt.
- **Openstaande posten** (ouderdom, lijsten) bestaan enkel als stand van vandaag: Exact bewaart daar geen historiek.
  Openstaand bedrag = `OUTSTANDINGAMTDC` als gevuld (deels betaald), anders `INVOICEAMTDC`.
- **DSO** = grootboek 40 ÷ omzet laatste 12 maanden × 365 (debiteuren incl. btw, omzet excl. btw).
- **Runway** = liquide middelen ÷ gemiddeld verlies laatste 3 maanden: indicatief, resultaat is geen kasstroom.

## Beveiliging en privacy
- Een gebruiker met rol `klant` ziet enkel de eigen klant; `admin` (Praevisio) ziet alles. Elke klant heeft een eigen
  SQLite-bestand. Inloggen: wachtwoord (bcrypt) + verplichte tweestapsverificatie (TOTP), 5 pogingen per 15 min per IP.
- Invantive-logins enkel in het secrets-bestand (`/etc/fin/invantive.json` op de server, 640 root:fin), nooit in Git of logs.
  Aanbevolen: per klant een eigen Invantive-gebruiker met enkel toegang tot de database van die klant.
- Opgeslagen: boekingen per rekening, namen van klanten en leveranciers, openstaande facturen. Geen contactgegevens,
  geen omschrijvingen van banklijnen. Financiële gegevens en klantnamen zijn vertrouwelijk: verwerkersovereenkomst nodig.

## Bewaking
- `/health`: 200 als elke klant (behalve demo) de laatste 25 uur een geslaagde synchronisatie had, anders 503.
  Enkel aantallen, geen namen. Laat een uptime-monitor die URL controleren.
- In het dashboard verschijnt een melding als de laatste synchronisatie mislukte of ouder is dan 25 uur.
- **Exact-autorisatie verlopen** (`itgeneor559`, na 30 dagen zonder gebruik): Invantive Cloud → de database →
  datacontainer `eol` → Refresh Authorization, daarna aanmelden bij Exact. De nachtelijke sync voorkomt dit.

## Tests
```powershell
python tests/test_loader.py     # rekenregels en synchronisatie, op verzonnen gegevens
python tests/test_app.py        # aanmelden, tweestap, scheiding tussen klanten
```
Zet nooit echte cijfers van een klant in de tests.

## Server
`fin.praevisio.be`, voorlopig op de AmbuMetric-server (VS). `deploy/` bevat een installatiescript, systemd-diensten
(web op poort 8810, sync om 04:45, backup om 03:40) en een nginx-site, los van AmbuMetric (eigen gebruiker `fin`,
`/opt/fin`, `/var/lib/fin`, `/etc/fin`). Het script installeert enkel ontbrekende pakketten, zodat de nginx van
AmbuMetric niet herstart.

Bijwerken vanaf de pc:
```bash
git archive --format=tar.gz -o fin.tar.gz HEAD && scp fin.tar.gz vps:/root/
ssh vps 'rm -rf /root/fin-release && mkdir /root/fin-release && tar -xzf /root/fin.tar.gz -C /root/fin-release && bash /root/fin-release/deploy/install.sh fin.praevisio.be'
```
Beheer op de server: `fin <commando>` (zie Commando's) · logs: `journalctl -u fin-web`.

## Dagelijkse update via de pc (huidige werkwijze)
Invantive weigert verbindingen vanaf de VS-server (HTTP 451, `itgenwed010`: buiten het servicegebied). Daarom
synchroniseert deze pc, zoals bij AmbuMetric:

- Windows-taak **Financieel dashboard sync** (Taakplanner): bij aanmelden (+5 min) en elke 2 uur, enkel met netwerk.
- `tools/pc_sync.py` doet maximaal 1x per 12 uur echt werk: per klant Exact → lokale SQLite (ook het lokale
  dashboard) → `scp` naar de server → `fin import-db` controleert het bestand en zet het in de plaats → kopie weg.
  Ook na een mislukte sync gaat het bestand mee, zodat de server de fout toont en de vorige gegevens houdt.
- Logins blijven op de pc: `.env` (`INVANTIVE_*`, voor de klant in `INVANTIVE_KLANT`, standaard `praevisio`) en/of
  `secrets/invantive.json`. Op de server staat geen Invantive-login, en dan staat ook de server-timer uit.
- Kopieert ook de nieuwste server-backup (gebruikers, klanten) naar `data/server-backups` (laatste 7).
- Logboek: `data/logs/pc_sync.log`. Nu meteen: `python tools/pc_sync.py --force`.
- Staat de pc een weekend uit, dan meldt het dashboard na 25 uur dat de gegevens verouderd zijn.

Naar een server in de EU: login in `/etc/fin/invantive.json` daar, `install.sh` opnieuw (zet de timer aan),
Windows-taak verwijderen.

## Herkomst
`fin/totp.py`, `fin/qr.py` en `web/style.css` zijn kopieën uit AmbuMetric (commit 5a7f07c); `web/app.js`, het
aanmelden en het PDF-rapport volgen dezelfde opbouw. Wijzigingen in AmbuMetric komen hier niet vanzelf mee.
