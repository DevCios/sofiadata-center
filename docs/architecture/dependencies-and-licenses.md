# Evaluación de Dependencias y Licencias — SOFIA DATA

- **Estado:** Revisión de Etapa 0 (`IN_REVIEW`)
- **Última actualización:** 2026-12-03
- **Objetivo:** Garantizar que el stack oficial y las integraciones RMM sean viables para un producto **SaaS comercial y mantenible**, identificando riesgos de licencias *copyleft* (AGPL/GPL) y sus mitigaciones arquitectónicas.

---

## 1. Matriz de Dependencias del Stack Principal (Core, Console, Agent, Infra)

| Componente | Licencia Oficial | Riesgo Comercial | Mitigación / Observación |
| :--- | :--- | :---: | :--- |
| **Next.js, React, Tailwind CSS, shadcn/ui, TanStack Query, React Hook Form, Zod, Recharts** | MIT | Bajo | Permisiva. Mantener avisos de licencia (`NOTICE`). |
| **Lucide Icons** | ISC | Bajo | Permisiva (equivalente a MIT). |
| **TypeScript** | Apache-2.0 | Bajo | Permisiva con cláusula explícita de patentes. |
| **Python (CPython)** | PSF License | Bajo | Permisiva. Usar Python 3.12+ LTS. |
| **FastAPI, Pydantic, SQLAlchemy, Alembic, Uvicorn, pytest** | MIT | Bajo | Permisiva. |
| **Celery** | BSD-3-Clause | Bajo | Permisiva. |
| **psycopg 3** | LGPL-3.0 | Bajo-Medio | En Python se importa dinámicamente como librería estándar sin modificar su fuente; compatible con software comercial si no se redistribuye modificada ni enlazada estáticamente sin cumplimiento LGPL. |
| **PostgreSQL** | PostgreSQL License | Bajo | Muy permisiva (similar a MIT/BSD). |
| **Redis (Server 7.4+)** | RSALv2 / SSPLv1 (y AGPLv3 en 8.x) | **Medio** | **Alerta:** Redis Ltd. cambió su licencia desde Redis 7.4 (RSALv2/SSPL). Para SaaS RMM propio que NO revende "Redis-as-a-Service", RSALv2/SSPL suele ser utilizable internamente, **pero** requiere revisión legal o evaluar **Valkey** (BSD-3-Clause, fork drop-in 100% compatible con protocolo Redis) si el departamento legal exige licencia puramente OSI permisiva. Documentado en riesgos; se mantiene Redis como stack oficial aprobado salvo decisión contraria vía ADR. |
| **NGINX** | BSD-2-Clause | Bajo | Permisiva. |
| **Go (stdlib + toolchain)** | BSD-3-Clause | Bajo | Permisiva; ideal para binarios comerciales firmados en Windows/Linux. |
| **Ubuntu Server LTS / Docker Engine** | Mixto (GPL/Apache-2.0) | Bajo | Uso como plataforma operativa de servidor; no deriva código propio. |

---

## 2. Matriz de Integraciones RMM y Seguridad (Análisis Crítico de Copyleft)

| Integración | Licencia Oficial | Riesgo Comercial | Regla Arquitectónica Obligatoria |
| :--- | :--- | :---: | :--- |
| **MeshCentral & MeshAgent** | Apache-2.0 | Bajo | Muy favorable para integración comercial. Mantener desacoplado vía adaptador (`meshcentral-bridge`) y conservar avisos de licencia Apache-2.0. |
| **Zabbix Agent 2 / Zabbix Server** | **AGPLv3** (Zabbix 7.0+) | **ALTO (si se fusiona código)** | **Mitigación crítica ([ADR-0005](../adr/ADR-0005-endpoint-agent-supervisor-isolation.md)):** Prohibido copiar, enlazar o fusionar código de Zabbix Agent 2 dentro del agente Go propietario. Zabbix Agent 2 se distribuye e instala como binario/servicio **independiente** sin modificaciones y se comunica por sus interfaces estándar. Si se llegara a modificar código fuente de Zabbix expuesto por red, aplicaría divulgación AGPLv3; por tanto, **nunca modificar Zabbix** ni acoplarlo en el mismo binario. |
| **PowerShell 7** | MIT | Bajo | Permisiva; ejecución de scripts bajo control del agente. |
| **WinGet (Windows Package Manager)** | MIT | Bajo | Permisiva; herramienta oficial de Microsoft en Windows. |
| **Ansible (Etapa 7)** | **GPLv3** | **Medio** | Ejecutar Ansible como proceso/CLI externo invocado por adaptador; nunca importar código interno de Ansible dentro del Core Python propietario. |
| **Wazuh (Etapa 8)** | **GPLv2** | **Medio** | Integración estrictamente por API/eventos externos y agente independiente en Etapa 8; nunca incrustar código GPLv2 en el Core. |
| **Microsoft Defender (Etapa 8)** | Propietaria (OS / APIs Microsoft) | Bajo (integración) | Integración vía APIs/PowerShell oficiales documentadas en sistemas con licencia del cliente. |

---

## 3. Política de Gobernanza de Dependencias (DevSecOps)

1. **Lockfiles obligatorios:** Todo ecosistema debe fijar versiones exactas (`uv.lock` / `package-lock.json` / `go.sum`).
2. **Escaneo automatizado en CI:**
   - Python: `pip-audit` + Bandit.
   - Frontend: `npm audit` + Trivy FS.
   - Go: `govulncheck` + Trivy FS.
   - Contenedores: Trivy Image Scan (falla CI ante vulnerabilidades `CRITICAL` con fix disponible).
3. **Control de licencias en CI:** Evaluar incorporación de verificación de licencias (`pip-licenses` / `license-checker` / Trivy license scan) para bloquear la introducción accidental de librerías GPL/AGPL dentro del código fuente de `apps/api`, `apps/web` o `agent/`.
4. **Cero dependencias innecesarias:** Cada nueva librería externa requiere justificación de mantenimiento activo, tamaño y superficie de ataque.
