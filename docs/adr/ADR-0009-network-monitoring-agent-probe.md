# ADR-0009 — Monitoreo de red mediante el agente como sonda

- **Estado:** Aceptado (aprobado por el usuario el 2026-12-05)
- **Fecha:** 2026-12-05

## Contexto

La Etapa 7 debe vigilar routers, switches, impresoras, puntos de acceso y UPS de las sucursales de cada empresa. Esos dispositivos:

- no admiten agente;
- solo hablan ICMP y SNMP;
- viven en redes privadas detrás de NAT.

El estándar del proyecto prohíbe depender de la exposición pública de servicios de gestión (sección 1 del skill). Ya existe un agente Go firmado (Etapas 2 y 5) con canal saliente hacia la API.

## Problema

Cómo sondear dispositivos de red privados de forma centralizada, multiempresa y auditada, sin abrir puertos en la red del cliente y sin dispersar credenciales SNMP.

## Alternativas

1. **Sondeo SNMP desde el servidor central.** Es simple, pero exige VPN o puertos abiertos hacia cada sucursal. Contradice la restricción de NAT y expone SNMP.
2. **Zabbix Proxy por sucursal** (Zabbix ya es una integración de la Etapa 3). Es maduro, pero añade:
   - un componente más que instalar y actualizar en cada sucursal;
   - su propio modelo de credenciales y su propia base de datos;
   - el mapeo de sus datos a nuestro modelo multiempresa.

   Es mucho coste operativo para un MVP.
3. **El agente propio como sonda** (recomendada). Un equipo enrolado de la sucursal se marca como sonda:
   - recibe por el canal firmado (ADR-0007) la lista de objetivos y credenciales;
   - sondea ICMP y SNMP en local con `gosnmp`;
   - devuelve muestras firmadas.

   No hace falta nada nuevo en la red del cliente.

## Decisión

Adoptar la alternativa 3:

- **Nuevo módulo `network`:**
  - tabla `network_devices` (empresa, sucursal, IP o nombre, tipo, versión SNMP, sonda asignada);
  - tabla `network_credentials`, con secretos cifrados con Fernet bajo una clave propia (`NETWORK_CREDENTIALS_KEY`), nunca devueltos por la API;
  - series `network_samples`.

  Todo con RLS.
- **Asignación de la sonda:**
  - un equipo de la misma empresa y sucursal se marca como sonda; requiere permiso `network:write` y queda auditado;
  - la sonda obtiene su configuración en un endpoint firmado `/agent/network/config`, con `ETag` para no reenviarla sin cambios. La respuesta del heartbeat incluye `network_probe`, de modo que solo las sondas consultan ese endpoint y una sonda recién designada empieza en el siguiente heartbeat (precisión añadida al implementar S7.1);
  - las credenciales viajan solo ahí, dentro de TLS, y el agente las mantiene en memoria.
- **Agente (versión mínima 0.7.0):**
  - un recolector `netprobe` independiente del heartbeat y del ejecutor de jobs;
  - concurrencia acotada (por defecto 16), timeout por dispositivo e intervalo mínimo de 30 s;
  - solo operaciones SNMP de **lectura** (`GET`/`GETBULK`), sobre un conjunto fijo de OIDs compilado en el binario: sistema, `ifTable`/`ifXTable`, `hrPrinter`/`prtMarkerSupplies` y `upsMIB`;
  - nunca `SET`.
- **Muestras:** se envían firmadas a `/agent/network/samples`. La API rechaza muestras de dispositivos que no están asignados a esa sonda.
- **Alertas:** el backend calcula disponibilidad y umbrales, y reutiliza el módulo `alerts`. Si la sonda deja de enviar latidos, sus dispositivos pasan a "sin sonda", no a "caído".

## Justificación

- Cumple la restricción de NAT sin componentes nuevos en el cliente.
- Reutiliza la identidad Ed25519, la revocación y el canal firmado ya probados.
- Limitarse a lectura y a OIDs fijos reduce el riesgo a la confidencialidad de las métricas.

## Consecuencias

- El equipo sonda consume algo de CPU y red; se mide en la prueba de carga de S7.1.
- Revocar un equipo revoca su papel de sonda y sus dispositivos quedan "sin sonda".
- Los agentes anteriores a 0.7.0 no pueden ser sonda: la API lo rechaza (*fail closed*), como con WinGet.
- Si en el futuro se necesitan escalas mayores o descubrimiento de topología, puede añadirse Zabbix Proxy como otra fuente detrás de la misma interfaz de adaptador (ADR-0006).

## Riesgos

- **Compromiso del equipo sonda:** expone las credenciales SNMP de su sucursal. Mitigación:
  - recomendar v3 en modo authPriv y comunidades de solo lectura;
  - credenciales separadas por sucursal;
  - rotación desde la consola.
- **Sonda apagada:** produce huecos de datos. Mitigación: estado "sin sonda" y sonda secundaria opcional.
- **Dispositivos con implementaciones SNMP defectuosas:** el recolector tolera OIDs ausentes y valores fuera de rango, y descarta la muestra parcial con un error visible.
