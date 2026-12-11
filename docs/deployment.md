# Deploying AgriVibe to a server

Enough to redeploy from scratch: one virtual server running the repository's `compose.yaml` on live data.
Only the frontend is public.

## 1. The server

AWS EC2 (any equivalent virtual server works the same way):

| Setting | Value | Why |
|---|---|---|
| Image | Ubuntu Server 24.04 LTS | |
| Type | `t3.medium` (2 vCPU, 4 GB) | Building three Python images needs more than 1 GB of memory |
| Disk | 20 GB gp3 | Images and build cache |
| Key pair | A new `.pem` key, kept off the repository | SSH login |
| Security group, inbound | TCP **7860** from `0.0.0.0/0`; TCP **22** from *your IP only* | The frontend is the only public service. Nothing else is opened: the backend (8000) and FieldSat (8001) are reachable inside the Compose network only |

## 2. Docker

```bash
ssh -i agrivibe.pem ubuntu@<public-ip>
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker ubuntu
exit                                   # log in again so the group applies
ssh -i agrivibe.pem ubuntu@<public-ip>
docker compose version
```

## 3. Code and secrets

```bash
git clone https://github.com/Fabien-data/agrivibes.git
cd agrivibes
```

Secrets live in a `.env` file on the server, never in the repository or an image. Copy it from your
machine (run this locally, from the repository folder):

```bash
scp -i agrivibe.pem .env ubuntu@<public-ip>:~/agrivibes/.env
```

then on the server: `chmod 600 .env`. It needs `OPENAI_API_KEY`, `PINECONE_API_KEY`,
`COPERNICUS_CLIENT_ID`, `COPERNICUS_CLIENT_SECRET`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`,
`MODERATION=true` and `FRONTEND_PORT=7860`.

## 4. Start

```bash
docker compose up -d --build
docker compose ps                      # all three "healthy"; fieldsat starts first, the frontend last
```

Production settings, already in the repository:

| Requirement | Where |
|---|---|
| No auto-reload | The backend image runs `uvicorn ... --workers 1`, not `fastapi dev` |
| `LANGFUSE_ENVIRONMENT=production` | `compose.yaml`, backend `environment` |
| Timeouts of at least 180 s | `AGRIVIBE_TIMEOUT=180` for the frontend's call to the backend. There is no reverse proxy or load balancer in front; if you add one, set its read timeout to 180 s or more |
| Live FieldSat data | The FieldSat image runs `fieldsat.asgi:app`, the live server, with the Copernicus keys from `.env` |
| One backend worker | Conversations and saved fields are in memory (see `docs/extension.md`) |

## 5. Documents

FieldOracle searches the Pinecone index named by `PINECONE_INDEX` (default `fieldoracle`). Upload the
three sample PDFs once per index. The backend is not published, so send them from a throwaway container
on the Compose network:

```bash
for pair in paddy_cultivation_guide.pdf:cultivation_guide \
            fertiliser_subsidy_circular_2026.pdf:policy \
            minneriya_field_records_2026.pdf:farm_record; do
  docker run --rm --network agrivibes_default -v "$PWD/backend/samples:/samples:ro" curlimages/curl \
    -sS -F "file=@/samples/${pair%%:*}" -F "category=${pair##*:}" http://backend:8000/documents
  echo
done
```

Re-uploading the same PDF does not duplicate it: chunk ids come from the file. Never upload
`backend/corpus_attack/`: it holds the poisoned PDF for the Safety Net tests.

## 6. Check

- Open `http://<public-ip>:7860` and ask "Is my Minneriya paddy field stressed?".
- In Langfuse, the trace appears under environment `production`.
- `curl -m 5 http://<public-ip>:8000/health` from your machine must **fail**: the backend is not public.
- `docker compose logs backend | grep -E "[0-9]{9}[VvXx]"` finds nothing after a message with a NIC.

## 7. Update, observe, recover

```bash
git pull && docker compose up -d --build        # deploy a new version of main
docker compose logs -f backend                  # follow the backend's log
docker compose stop fieldsat                    # failure scenario: answers say satellite/weather data is missing
docker compose start fieldsat
```

The backend loads FieldSat's tools at startup and refuses to start without it, so after a FieldSat
outage that lasted through a backend restart, run `docker compose restart backend` once FieldSat is
healthy. `restart: unless-stopped` brings every service back after a reboot.

## 8. Cost control and teardown

- **OpenAI:** a monthly budget on the project the key belongs to (Settings → Limits).
- **AWS:** a monthly cost budget with an e-mail alert (Billing → Budgets), for example USD 10.
- **After the viva:** `docker compose down`, then terminate the instance, and delete its security group,
  key pair and the budget. Rotate the API keys that were on the server.
