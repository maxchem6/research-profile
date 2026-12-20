# Research profile table

Searchable, sortable publication table (title, journal, year, quartile, impact factor, citations),
refreshed weekly (OpenAlex via ORCID; Google Scholar citation counts when available).

## Setup (about 5 minutes)
1. Create a new public GitHub repo and upload everything in this folder (keep the folder structure).
2. Repo Settings > Pages > Source: "Deploy from a branch", branch `main`, folder `/docs`.
3. Actions tab > "Update publications" > Run workflow (first fill; afterwards it runs every Monday).
4. Your table is at `https://<user>.github.io/<repo>/`.
5. Google Sites: Insert > Embed > By URL, paste that address, choose "Whole page" or resize the box.

Optional: repo Settings > Secrets and variables > Actions > Variables: add `CONTACT_EMAIL` (OpenAlex polite pool).


## Data notes
- Papers come from OpenAlex via your ORCID. Scholar often blocks cloud IPs, so its citation counts are used only when reachable; otherwise OpenAlex counts (slightly lower) are shown.
- Quartile = SCImago best quartile for the journal (free). Blank if the journal is not indexed.
- Impact factor: official JIF if you list the journal in `jif_manual.csv`; otherwise OpenAlex 2-year mean citedness, shown with a leading "≈".
