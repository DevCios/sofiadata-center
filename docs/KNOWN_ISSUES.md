# Problemas Detectados, Limitaciones y Pendientes — SOFIA DATA

- **Última actualización:** 2026-12-03
- **Etapa:** Etapa 0 (`IN_REVIEW`)

---

## 1. Problemas y Brechas Detectadas en la Inspección Inicial (Entorno y Repositorio)

| ID | Severidad | Hallazgo | Impacto | Acción Recomendada |
| :--- | :---: | :--- | :--- | :--- |
| `ENV-001` | **Resuelto** | Repositorio Git inicializado en rama `main` con `.gitignore` y `.env.example` (pendiente solo vincular remoto GitHub). | Trazabilidad local activa. | Configurar remoto GitHub y protección de rama `main`. |
| `ENV-002` | **Alta** | `Docker` y `Docker Compose` no están instalados en la máquina local. | Impide levantar PostgreSQL 16 + Redis 7.4 localmente y ejecutar pruebas de integración RLS en Etapa 1. | Instalar Docker Desktop/Engine + Compose v2 (o definir servidor de desarrollo remoto) antes de comenzar Etapa 1. |
| `ENV-003` | **Media** | Python local instalado es `3.10.0` (alcanza EOL en octubre 2026). | Riesgo de incompatibilidad con tipado moderno/dependencias y pérdida de parches de seguridad. | Actualizar entorno local a **Python 3.12+ LTS** y fijar `3.12` en Docker/CI. |
| `ENV-004` | **Baja (Etapa 1) / Alta (Etapa 2)** | Toolchain de `Go` no está instalado localmente. | Ninguno en Etapa 1; bloqueante al iniciar Etapa 2 (Endpoint Agent). | Instalar `Go 1.24+` antes del arranque de Etapa 2. |

---

## 2. Riesgos de Licencias y Cumplimiento Declarados

| ID | Severidad | Descripción | Mitigación Planificada |
| :--- | :---: | :--- | :--- |
| `LIC-001` | **Alta** | **Zabbix Agent 2 / Server** usa licencia **AGPLv3** (Zabbix 7.0+). | Aislamiento estricto ([ADR-0005](./adr/ADR-0005-endpoint-agent-supervisor-isolation.md)): jamás fusionar ni modificar su código; ejecutar e instalar como proceso/servicio oficial independiente. |
| `LIC-002` | **Media** | **Redis 7.4+** usa licencias RSALv2 / SSPLv1 (no OSI permisivas tradicionales). | Se mantiene Redis como stack oficial aprobado; si validación legal requiere licencia 100% OSI permisiva para despliegue comercial, evaluar migración transparente a **Valkey** (BSD-3-Clause) vía ADR. |
| `LIC-003` | **Media** | **Ansible** (GPLv3, Etapa 7) y **Wazuh** (GPLv2, Etapa 8) son copyleft. | Integración exclusivamente por procesos externos / APIs detrás de adaptadores desacoplados ([ADR-0006](./adr/ADR-0006-rmm-integrations-adapter-pattern.md)). |

---

## 3. Integraciones Externas Declaradas como Pendientes

Conforme a la regla de honestidad operativa de `sofia-data-engineering`, las siguientes integraciones **no existen todavía** y no se simularán en producción:

- **Zabbix Agent 2 / Monitoring Bridge:** `PENDIENTE` (Etapa 3).
- **MeshCentral / MeshAgent / Remote Access Bridge:** `PENDIENTE` (Etapa 4).
- **PowerShell 7 Execution Runner:** `PENDIENTE` (Etapa 5).
- **WinGet / Windows Update Orchestration:** `PENDIENTE` (Etapa 6).
- **Ansible & SNMP Network Monitoring:** `PENDIENTE` (Etapa 7).
- **Wazuh & Microsoft Defender (SOFIA DATA SECURITY):** `PENDIENTE` (Etapa 8; explícitamente excluido del MVP RMM).
- **Certificado de Code Signing (Windows EV/OV) para MSI y binario Go:** `PENDIENTE` de provisión comercial antes de producción/piloto en Etapa 2.
