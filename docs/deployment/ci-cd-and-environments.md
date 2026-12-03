# CI/CD (GitHub Actions), Estrategia Git y Entornos — SOFIA DATA

- **Estado:** Diseño de Etapa 0 (`IN_REVIEW`)
- **Última actualización:** 2026-12-03

---

## 1. Estrategia de Ramas y Commits (Git)

- **`main`:** Rama protegida y siempre desplegable. Requiere PR revisado y **todas las etapas obligatorias de CI en verde**.
- **`develop`:** Opcional (se incorporará solo si el volumen de features en paralelo lo justifica; inicialmente trunk-based ligero sobre `main` + ramas cortas).
- **Convención de ramas:**
  - `feature/<nombre-funcionalidad>`
  - `fix/<nombre-error>`
  - `refactor/<nombre-modulo>`
  - `docs/<nombre-documentacion>`
  - `security/<nombre-mejora>`
  - `release/<semver>` / `hotfix/<nombre>`
- **Commits:** Conventional Commits (`feat:`, `fix:`, `refactor:`, `security:`, `docs:`, `test:`, `chore:`), atómicos y descriptivos.

---

## 2. Pipeline CI/CD en 12 Etapas (GitHub Actions)

Se activará progresivamente conforme existan componentes (Etapa 1: Backend + Frontend + Security; Etapa 2: Agente Go):

| # | Etapa | Backend (Python) | Frontend (Next.js/TS) | Agente (Go - Etapa 2) |
| :-: | :--- | :--- | :--- | :--- |
| 1 | **Checkout** | `actions/checkout` (pinned SHA/tag) | `actions/checkout` | `actions/checkout` |
| 2 | **Instalación reproducible** | `uv sync --frozen` | `npm ci` | `go mod download` + verify |
| 3 | **Lint** | `ruff check` + `ruff format --check` | `eslint` + `prettier --check` | `golangci-lint run` |
| 4 | **Type checking** | `mypy` (o `pyright`) estricto | `tsc --noEmit` | Compilación Go estática |
| 5 | **Unit tests** | `pytest tests/unit` | Vitest / Jest | `go test -race ./...` |
| 6 | **Integration tests** | `pytest tests/integration tests/security` (PG 16 + Redis 7.4) | Playwright E2E (contra stack real) | Integration tests agente↔API |
| 7 | **Build** | Docker multi-stage build `api` | `next build` + Docker build `web` | Cross-compile Windows (`amd64`) |
| 8 | **Security scanning (SAST & Secrets)** | `bandit` + `semgrep` + `gitleaks` | `semgrep` + `gitleaks` | `gosec`/`semgrep` + `gitleaks` |
| 9 | **Dependency scanning** | `pip-audit` + Trivy FS | `npm audit` + Trivy FS | `govulncheck` + Trivy FS |
| 10 | **Container scanning** | Trivy Image Scan (bloquea `CRITICAL`) | Trivy Image Scan | N/A (binario + MSI) |
| 11 | **Artifact generation** | Imágenes taggeadas por SHA/SemVer | Imágenes taggeadas por SHA/SemVer | Binario + MSI firmado (Code Signing) |
| 12 | **Deployment controlado** | Staging automático → Producción con aprobación manual | Staging → Producción con aprobación | Canal de releases firmados |

> **Regla de integridad del pipeline:** Nunca marcar un workflow como exitoso si alguna etapa obligatoria falla.

---

## 3. Entornos

| Entorno | Propósito | Infraestructura |
| :--- | :--- | :--- |
| **Local (Dev)** | Desarrollo diario y pruebas locales | Docker Compose (`postgres`, `redis`) + servidores dev |
| **CI (Efímero)** | Validación automática de cada PR | GitHub Actions runners + service containers |
| **Staging** | Validación pre-release, migraciones y pruebas E2E/seguridad | Ubuntu Server LTS + Docker Compose + NGINX TLS |
| **Producción / Piloto** | Operación con clientes reales (~100 dispositivos iniciales) | Ubuntu Server LTS endurecido + Docker Compose prod + backups cifrados off-site |
