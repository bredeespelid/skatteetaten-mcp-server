# Skatteetaten MCP

En liten MCP-server for å søke og lese i Skatteetatens offentlige sider (skatteetaten.no og Skatte-ABC).
Den logger ikke inn og henter ingen personlige skatteopplysninger.

## Verktøy

| Verktøy | Gjør |
| --- | --- |
| `sok_skatteetaten` | Søker i en egen indeks over skatteetaten.no, som bygges ved oppstart (ca. 5–10 min) |
| `les_side` | Henter ren tekst fra en side, med paginering |
| `hent_sats` | Henter en satsside (f.eks. `formuesverdi-bolig`) for et år |
| `les_skatte_abc` | Henter et kapittel i Skatte-ABC (f.eks. `B-17`) |
| `viktige_sider` | Kuratert liste om utleie, bolig, formuesskatt og utflytting |

Serveren respekterer robots.txt og henter ikke `/sok`, `/globalassets` eller `/contentassets`.

## Kjøre lokalt

```bash
pip install -r requirements.txt
python server.py   # MCP-endepunkt: http://localhost:8000/mcp
```

## Render

- Build: `pip install -r requirements.txt`
- Start: `python server.py`
- MCP-URL: `https://<tjeneste>.onrender.com/mcp`

Legg URL-en til som egendefinert kobling i Claude (Innstillinger → Koblinger → Legg til egendefinert kobling).
