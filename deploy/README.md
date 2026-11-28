# Container deployment

The compose file is a reference deployment for the public demo. It contains no
production credentials or customer data.

```bash
cp deploy/.env.example deploy/.env
# Set a long, random FORESTCARBON_AUTH_SECRET in deploy/.env.
docker compose -f deploy/docker-compose.yml up --build
```

Open `http://localhost:8000/site/` and `http://localhost:8000/app/`. Put a
production deployment behind HTTPS, keep authentication enabled, and mount any
Earth Engine credential from an external, ignored directory. Never add the
credential JSON to this repository.
