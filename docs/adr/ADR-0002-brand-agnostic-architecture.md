# ADR-0002: Arquitectura Brand-Agnostic (Independencia de Marca)

- **Estado:** Aceptado (cierre Etapa 0 — 2026-12-03)
- **Fecha:** 2026-12-03
- **Etapa:** Etapa 0
- **Autores / Roles:** Enterprise Architect, Principal Software Architect, UX Engineering Specialist

## Contexto
El nombre comercial inicial de la plataforma es **SOFIA DATA** (y su ecosistema de productos), pero el producto debe poder cambiar de marca o adaptarse a despliegues de marca blanca (*white-label*) sin reconstruir su arquitectura ni migrar identificadores permanentes.

## Problema
Acoplar la cadena `sofia_data` en nombres de tablas SQL, esquemas, paquetes Python/Go, cabeceras HTTP, nombres de servicios Windows, rutas de registro o contratos de protocolo genera deuda estructural irreversible ante un cambio de marca o comercialización multi-marca.

## Alternativas Evaluadas
1. **Usar `sofia_data` en nombres de paquetes, BD, headers y servicios:**
   - *Pros:* Ninguno significativo a mediano plazo.
   - *Contras:* Un cambio de marca obliga a migraciones destructivas, ruptura de API/agentes ya desplegados e incompatibilidad con clientes MSP white-label.
2. **Arquitectura completamente Brand-Agnostic con capa declarativa de Branding:**
   - *Pros:* Identificadores internos estables y neutrales (`rmm_core`, `rmm-agent`, `X-Tenant-ID`, `X-Agent-ID`, tablas genéricas `tenants`, `devices`, `agents`); toda identidad comercial (nombre, logo, colores, dominio, textos, metadatos visibles del MSI) se inyecta desde configuración (`config/branding/` y `tenants.branding_overrides`).
   - *Contras:* Requiere convención estricta desde Etapa 0 y validación en code review.

## Decisión
Adoptar una **arquitectura estrictamente brand-agnostic**:
- **Prohibido** usar `sofia_data` (o variantes) en nombres de tablas, columnas, esquemas SQL, paquetes internos (`rmm_core`, `rmm-agent`), headers HTTP, topics/colas, claves de Redis o protocolos del agente.
- Exponer la identidad visual comercial mediante archivo de configuración declarativo (`config/branding/default.brand.json`), variables de entorno de branding y endpoint `GET /api/v1/branding`, con soporte para overrides por tenant en `tenants.branding_overrides`.
- Parametrizar el nombre visible, fabricante y recursos gráficos del instalador MSI (Etapa 2) en tiempo de build/empaquetado.

## Justificación
Cumple directamente el requisito estratégico de independencia de marca del Master Prompt v2.0 con coste de implementación casi nulo al aplicarse desde el día 1.

## Consecuencias
- **Positivas:** Rebranding en minutos sin tocar BD ni protocolos; habilita capacidades white-label para clientes MSP en el futuro.
- **Negativas / Trade-offs:** La documentación comercial usa "SOFIA DATA" mientras el código técnico usa identificadores neutrales (`rmm_core`, `rmm-agent`), por lo que el glosario en `docs/README.md` debe dejar clara la correspondencia.

## Riesgos y Mitigación
- **Riesgo:** Desarrolladores introducen accidentalmente strings hardcodeados "SOFIA DATA" en código o cabeceras.
- **Mitigación:** Tokens de branding centralizados en Frontend/Backend y checklist de PR verificando independencia de marca.
