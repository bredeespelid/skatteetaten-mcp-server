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

## Lokalt i Claude Code (anbefalt for én bruker)

```bash
git clone https://github.com/bredeespelid/skatteetaten-mcp-server
cd skatteetaten-mcp-server
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
claude mcp add skatteetaten --scope user -- "$(pwd)/.venv/bin/python" "$(pwd)/server.py" --stdio
```

På Windows bruker du `.venv\Scripts\python.exe` i stedet for `.venv/bin/python`.

Første gang bygges en søkeindeks i bakgrunnen (5–10 minutter). Den lagres i `index.json`
og brukes i 30 dager før den bygges på nytt. Slett filen for å bygge den på nytt med en gang.

### Claude Desktop

Legg dette inn i `claude_desktop_config.json` (Innstillinger → Utvikler → Rediger konfigurasjon):

```json
{
  "mcpServers": {
    "skatteetaten": {
      "command": "/full/sti/til/skatteetaten-mcp-server/.venv/bin/python",
      "args": ["/full/sti/til/skatteetaten-mcp-server/server.py", "--stdio"]
    }
  }
}
```

## Kjøre som HTTP-server lokalt

```bash
pip install -r requirements.txt
python server.py   # MCP-endepunkt: http://localhost:8000/mcp
```

## Render

- Build: `pip install -r requirements.txt`
- Start: `python server.py`
- MCP-URL: `https://<tjeneste>.onrender.com/mcp`

Legg URL-en til som egendefinert kobling i Claude (Innstillinger → Koblinger → Legg til egendefinert kobling).
