# ADR-0007 — MFA obligatorio, doble persona, consentimiento en el endpoint y jobs firmados

- **Estado:** Propuesto (pendiente de aprobación)
- **Fecha:** 2026-12-04

## Contexto
La revisión de la Etapa 5 encontró cuatro controles declarados que el backend no hacía cumplir.

## Problema
MFA obligatorio no exigido; ejecución sin aprobación según un riesgo autodeclarado y autoaprobación;
consentimiento remoto otorgable desde la consola; scripts sin autenticidad y canal sin TLS obligatorio.

## Alternativas
- Aprobar cada script en lugar de cada job: requiere migración y un flujo nuevo.
- Consentimiento por un segundo usuario de consola: no representa al usuario del equipo.
- Confiar solo en TLS sin firma: no protege ante proxies que terminan TLS.

## Decisión
1. El API responde `MFA_SETUP_REQUIRED` hasta completar el enrolamiento TOTP.
2. Todo job creado sin `automation:approve` requiere aprobación; nadie aprueba su propio job.
3. Solo el agente del equipo (petición firmada) puede otorgar el consentimiento; la consola solo deniega.
4. El Core firma cada despacho (Ed25519: equipo, ejecución, contenido, expiración); el agente fija la
   clave pública al enrolarse. El agente exige HTTPS salvo loopback o `--allow-insecure-http`.

## Justificación
Son controles en el servidor y en el agente, sin migraciones ni dependencias nuevas.

## Consecuencias
- Un único aprobador no puede ejecutar sus propios jobs críticos o masivos.
- Los agentes ya enrolados deben reenrolarse; sin `JOB_SIGNING_PRIVATE_KEY` no se despachan jobs.
- El consentimiento atendido solo funciona en Windows con una sesión de consola activa.
- Producción requiere certificados en `TLS_CERT_DIR`.

## Riesgos
- La clave de firma vive en el API: no protege si el servidor está comprometido.
- No hay rotación de la clave de firma.
- El diálogo de consentimiento no ha sido probado en un Windows con servicio instalado.
