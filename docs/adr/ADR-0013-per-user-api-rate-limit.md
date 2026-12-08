# ADR-0013 — Límite de peticiones por usuario en lugar de por IP

- **Estado:** Aceptado (el usuario eligió "limitar por usuario" el 2026-12-07; este ADR concreta cómo)
- **Fecha:** 2026-12-07
- **Origen:** `S7-031` (detectado en el E2E de S7.5)

## Contexto

nginx limitaba `/api/` a 120 peticiones por minuto **por IP** (ráfaga de 40) y `/api/v1/auth/` a 10 por minuto (ráfaga de 10). La consola lanza unas 25 consultas al cambiar de empresa. Una sesión rápida recibía `503`, y la suite E2E completa falló por eso en las 3 pasadas de S7.5. El mismo límite castiga a todos los técnicos y agentes que salen por la misma IP (NAT de oficina): 30 agentes ya superan 120 peticiones por minuto.

La API ya tenía límites por identidad en Redis (`RuntimeStateStore.check_rate_limit`): inicio de sesión por IP y correo, MFA por usuario, y agentes por equipo (120/min en el autenticador común y 60/min de heartbeat). Faltaba un límite por usuario para la consola.

## Problema

nginx no puede limitar por usuario con seguridad: solo ve la cabecera `Authorization` sin verificar, y un atacante podría cambiarla en cada petición para tener un cupo nuevo. La identidad verificada solo existe en la API.

## Alternativas

- **A. Clave de nginx con la cabecera `Authorization`.** Fácil, pero evadible con tokens inventados.
- **B. Límite por usuario en la API, tras verificar el token (recomendada),** y en nginx solo un tope amplio por IP contra inundaciones.
- **C. Validar el JWT en nginx** (`auth_request` o módulo njs). Una llamada o un módulo más por petición; más piezas que mantener.

## Decisión

Alternativa **B**:

- **API:** en `get_security_context`, después de verificar la firma del token y antes de tocar la base de datos, contador `user_api:{user_id}` en Redis con ventana de 60 s. Límite `API_USER_RATE_LIMIT_PER_MINUTE`, por defecto **600**. Responde `429 RATE_LIMIT_EXCEEDED` con `Retry-After`. Cuenta por usuario, no por sesión: abrir más pestañas no da más cupo.
- **Agentes:** sin cambios. Ya se limitan por equipo en la API.
- **nginx** (`nginx.conf` y `nginx.prod.conf`), como tope de inundación por IP:
  - `/api/`: 1200 por minuto, ráfaga de 300;
  - `/api/v1/auth/`: 30 por minuto, ráfaga de 20 (el inicio de sesión sigue limitado por IP y correo en la API, y el MFA por usuario);
  - `limit_req_status 429`, en vez de `503`.
- Si Redis falla, el contador deja pasar (comportamiento actual del limitador); nginx sigue poniendo el tope por IP.

## Justificación

Limita lo que importa (cuánto pide cada persona) con la identidad ya verificada, sin una pieza nueva. Varios técnicos o muchos agentes detrás de una misma IP dejan de interferir entre sí. nginx sigue frenando inundaciones antes de llegar a la API.

## Consecuencias

- Una oficina puede tener más usuarios y agentes detrás de una IP: hasta 1200 peticiones por minuto, lo que equivale a unos 200 agentes a unas 6 peticiones por minuto cada uno. Para sitios más grandes, se sube el tope de nginx.
- Las peticiones sin token válido no consumen el cupo de ningún usuario; solo las frena nginx por IP.
- El límite es de ventana fija: en el cambio de minuto un usuario puede llegar a unas 1200 peticiones en pocos segundos. Aceptado.

## Riesgos

- **El tope por IP es más alto,** así que una IP puede mandar más peticiones sin autenticar antes de ser frenada. Mitigación: la API las rechaza tras verificar la firma, sin consultar la base de datos.
- **600 por minuto puede quedarse corto** para integraciones por API de un mismo usuario. Mitigación: es configurable por entorno.

## Corrección relacionada: presupuesto de intentos MFA

Al aplicar esta decisión, la suite E2E siguió fallando por un `429` de la API en `/auth/mfa/verify`. El código describía el límite como presupuesto de intentos **fallidos** (5 cada 5 minutos), pero contaba todos los intentos: un usuario que iniciaba sesión 6 veces en 5 minutos sin equivocarse quedaba bloqueado. Se corrige:

- solo los códigos incorrectos consumen el presupuesto de 5 por usuario cada 5 minutos;
- se mantiene un tope atómico de 30 intentos (aciertos incluidos) por usuario cada 5 minutos, para acotar intentos enviados en paralelo antes de que se cuenten sus fallos.
