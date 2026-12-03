# ADR-0006: Patrón de Adaptadores Desacoplados para Integraciones RMM y Seguridad Futura

- **Estado:** Aceptado (cierre Etapa 0 — 2026-12-03)
- **Fecha:** 2026-12-03
- **Etapa:** Etapa 0
- **Autores / Roles:** Principal Software Architect, Enterprise Architect, Senior API Architect

## Contexto
SOFIA DATA integra progresivamente motores especializados: Zabbix Agent 2 (Etapa 3), MeshCentral (Etapa 4), PowerShell 7 (Etapa 5), WinGet (Etapa 6), Ansible (Etapa 7) y Wazuh / Microsoft Defender (Etapa 8).

## Problema
Evitar que el núcleo de negocio (`rmm_core`) y la consola (`apps/web`) queden acoplados a APIs propietarias, esquemas internos o versiones específicas de herramientas externas, lo cual impediría reemplazar o evolucionar integraciones sin reescribir el Core.

## Alternativas Evaluadas
1. **Llamar directamente a APIs/SDKs de MeshCentral o Zabbix desde routers y servicios del Core:**
   - *Pros:* Menos código inicial.
   - *Contras:* Fuga de modelos externos al dominio, imposibilidad de auditar uniformemente, pruebas de integración frágiles y alto coste de sustitución si una herramienta cambia de licencia o arquitectura.
2. **Arquitectura Hexagonal / Adapter Pattern en el dominio `Integrations` + puentes dedicados (`services/*-bridge`):**
   - *Pros:* El Core define puertos/interfaces estables (`RemoteAccessProvider`, `MonitoringProvider`, `SecurityTelemetryProvider`); toda llamada pasa por RBAC, aislamiento multi-tenant y `Audit` antes de invocar al adaptador; permite pruebas contractuales limpias y migración gradual.
   - *Contras:* Requiere diseñar contratos internos claros en cada etapa antes de implementar la integración.

## Decisión
Encapsular toda herramienta externa (MeshCentral, Zabbix, Ansible, Wazuh, Defender) detrás de **puertos/interfaces de dominio** en `rmm_core/modules/integrations/` e implementaciones concretas aisladas (`services/monitoring-bridge`, `services/meshcentral-bridge`, etc.). Además:
- **No** incorporar Wazuh al MVP RMM (reservado para Etapa 8).
- **No** desarrollar motor propio de escritorio remoto en el MVP (delegado a MeshCentral en Etapa 4).
- Declarar explícitamente como `PENDIENTE` toda integración no correspondiente a la etapa activa, sin simularla en producción.

## Justificación
Protege la longevidad comercial de SOFIA DATA y garantiza que la futura incorporación de SOFIA DATA SECURITY (Etapa 8) se conecte sobre contratos existentes sin reconstruir el Core.

## Consecuencias
- **Positivas:** Auditoría y permisos centralizados en el Core independientemente del proveedor externo; aislamiento de riesgos de licencias (AGPLv3/GPLv2/GPLv3).
- **Negativas / Trade-offs:** Pequeña capa adicional de traducción de DTOs entre el Core y cada herramienta externa.

## Riesgos y Mitigación
- **Riesgo:** Desincronización de inventario/estado entre el Core y MeshCentral/Zabbix (split-brain de dispositivos).
- **Mitigación:** El Core PostgreSQL es la **única fuente de verdad** de tenants y dispositivos; los adaptadores sincronizan estados usando el `device_id` canónico del Core con reconciliación idempotente.
