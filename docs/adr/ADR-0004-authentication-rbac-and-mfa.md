# ADR-0004: Autenticación, Gestión de Sesiones, RBAC y MFA Obligatorio

- **Estado:** Aceptado (cierre Etapa 0 — 2026-12-03)
- **Fecha:** 2026-12-03
- **Etapa:** Etapa 0
- **Autores / Roles:** IAM Specialist, Application Security Engineer, Senior API Architect

## Contexto
Una plataforma RMM otorga capacidades administrativas de alto impacto sobre equipos de múltiples empresas. Comprometer la cuenta de un operador o administrador supone riesgo de ataque masivo a la cadena de suministro (*MSP compromise*).

## Problema
Definir un esquema de autenticación, sesiones revocables, MFA y autorización RBAC que sea seguro por diseño, operable sin dependencias externas pesadas en Etapa 1 y extensible a SSO/OIDC en el futuro.

## Alternativas Evaluadas
1. **Proveedor IAM externo pesado desde Etapa 1 (Keycloak / Auth0):**
   - *Pros:* SSO/SAML listo de fábrica.
   - *Contras:* Introduce un servicio adicional crítico con alto consumo de memoria y complejidad operativa/multi-tenant antes de validar el Core MVP.
2. **Autenticación propia endurecida en el Core (Argon2id + Access JWT corto + Refresh Token opaco con rotación/familias en PostgreSQL + TOTP MFA + RBAC granular):**
   - *Pros:* Control total del ciclo de vida de sesiones, revocación inmediata, integración nativa con `user_memberships` y `audit_logs`, baja huella operativa y arquitectura limpia para añadir proveedores OIDC/SAML como adaptadores en etapas avanzadas.
   - *Contras:* Exige implementación rigurosa, pruebas de seguridad dedicadas y uso exclusivo de librerías criptográficas auditadas (`argon2-cffi`, `pyotp`, `PyJWT` / `cryptography`).

## Decisión
Implementar el dominio `Identity` dentro del Core con:
- **Password hashing:** Argon2id (`argon2-cffi`).
- **Sesiones:** Access Token JWT de vida corta (`15 min`) + Refresh Token opaco en cookie `HttpOnly; Secure; SameSite` con rotación obligatoria en cada uso y revocación completa de `token_family_id` ante detección de reutilización.
- **MFA (TOTP RFC 6238):** Obligatorio para `platform_superadmin`, `platform_operator` y `tenant_admin`, con secretos cifrados en reposo (AES-256-GCM) y códigos de recuperación hasheados.
- **RBAC:** 5 roles base (`platform_superadmin`, `platform_operator`, `tenant_admin`, `technician`, `read_only`) mapeados a permisos granulares `<domain>:<action>` verificados exclusivamente en backend.

## Justificación
Cumple estrictamente los controles de seguridad y mínimo privilegio sin añadir deuda operativa prematura en Etapa 1, dejando la interfaz de autenticación lista para integrar SSO empresarial en etapas posteriores.

## Consecuencias
- **Positivas:** Revocación inmediata de sesiones por usuario o incidente; auditoría detallada de cada login, fallo y rotación; protección efectiva contra robo de refresh tokens.
- **Negativas / Trade-offs:** Un access token ya emitido sigue válido hasta 15 minutos salvo verificación adicional de `sid` en Redis para eventos críticos (se incluirá lista de revocación de `sid` en Redis con TTL = 15 min para revocación instantánea).

## Riesgos y Mitigación
- **Riesgo:** Fuerza bruta sobre `/auth/login` o `/auth/mfa/verify`.
- **Mitigación:** Rate limiting por IP + cuenta en Redis, bloqueo temporal progresivo (`failed_login_attempts`, `locked_until`) y alertas de auditoría.
