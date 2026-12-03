# SOFIA DATA — Enterprise RMM Platform

Plataforma empresarial multi-tenant de Remote Monitoring and Management (RMM) construida bajo arquitectura de **Monolito Modular** (`rmm_core`), consola web Next.js brand-agnostic y agente endpoint independiente en Go.

## Documentación Técnica

Toda la arquitectura, ADRs, modelo de datos, contratos API, seguridad, QA y estado de etapas vive en [`docs/`](./docs/README.md):

- [Estado actual del proyecto](./docs/PROJECT_STATUS.md)
- [Roadmap oficial (Etapas 0–8)](./docs/ROADMAP.md)
- [Arquitectura del sistema](./docs/architecture/system-architecture.md)
- [Modelo de datos y PostgreSQL RLS](./docs/architecture/data-model.md)
- [Contratos API v1](./docs/api/api-contracts-v1.md)
- [Seguridad y modelo STRIDE](./docs/SECURITY.md)

## Arranque Rápido (Docker Compose)

```bash
cp .env.example .env
# Configurar contraseñas y llaves criptográficas reales en .env
docker compose up -d --build
docker compose exec api alembic upgrade head
docker compose exec api python -m rmm_core.cli.seed
```

- Consola y API detrás de NGINX: `http://localhost:8080`
- Salud de la API: `http://localhost:8080/api/v1/health/ready`
