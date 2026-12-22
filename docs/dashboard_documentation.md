# Dashboard documentation

Status: PLANNED. Only placeholder files exist in `dashboard/`. Owner: Member 3.
The dashboard reads stored data through the repositories and reporting functions.
It never calls other modules' internals and never contains credentials.

Technology: Streamlit, Plotly, Pandas (see `dashboard/requirements.txt`).
Run (once implemented): `streamlit run dashboard/app.py`.

| Page | Purpose |
|---|---|
| Home (`app.py`) | Overall status of the three institutions and the sidebar filters |
| 1 Institution Monitoring | Health of each institution and its five services |
| 2 Transaction Monitoring | Payment gateway and transaction processor metrics |
| 3 Infrastructure Monitoring | CPU, memory, network, availability and database metrics |
| 4 Alert Management | Open incidents, acknowledge and resolve |
| 5 Historical Reports | Trends and past incidents |

Components: `sidebar.py` (institution, service and time filters), `metric_cards.py`,
`charts.py` (Plotly) and `alert_table.py`.

Security notes for hosting: restrict the port to your own IP, keep
`.streamlit/secrets.toml` out of Git, and use the EC2 instance role.
