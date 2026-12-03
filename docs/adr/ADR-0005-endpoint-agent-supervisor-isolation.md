# ADR-0005: Agente Supervisor Independiente en Go sin Fusión de MeshAgent ni Zabbix Agent 2

- **Estado:** Aceptado (cierre Etapa 0 — 2026-12-03)
- **Fecha:** 2026-12-03
- **Etapa:** Etapa 0
- **Autores / Roles:** Senior Go Engineer, Windows Systems Engineer, Product Security Architect, Principal Software Architect

## Contexto
SOFIA DATA necesita un agente endpoint multiplataforma (comenzando por Windows) capaz de operar detrás de NAT, gestionar identidad criptográfica, recibir trabajos autorizados y coordinar capacidades de acceso remoto (MeshAgent) y monitoreo (Zabbix Agent 2).

## Problema
Definir los límites técnicos, de seguridad y legales entre el agente propio en Go y los agentes de terceros (MeshAgent y Zabbix Agent 2).

## Alternativas Evaluadas
1. **Reconstruir desde cero escritorio remoto y monitoreo completo dentro del agente Go:**
   - *Pros:* Un único binario propietario.
   - *Contras:* Años de desarrollo en protocolos gráficos, RDP/WebRTC, recolectores de métricas y estabilidad multi-SO; retrasa drásticamente la llegada a producción.
2. **Fusionar el código fuente de MeshAgent y Zabbix Agent 2 dentro de un solo binario:**
   - *Pros:* Un solo ejecutable.
   - *Contras:* **Inaceptable técnica y legalmente.** Zabbix Agent 2 está bajo licencia **AGPLv3** (fusionar código contaminaría con obligaciones copyleft al agente comercial); acopla ciclos de parches de seguridad de terceros y crea un binario monolítico frágil.
3. **Agente Supervisor Modular en Go + Componentes Externos Independientes (MeshAgent y Zabbix Agent 2):**
   - *Pros:* Separación limpia de responsabilidades; cumplimiento estricto de licencias (AGPLv3 / Apache-2.0) al distribuir/instalar binarios oficiales sin modificar como procesos independientes; resiliencia (si falla un subcomponente, el supervisor sigue vivo y reporta/recupera); actualizaciones firmadas e independientes.
   - *Contras:* El instalador MSI y el módulo `supervisor` deben orquestar la instalación, configuración y chequeo de salud de múltiples servicios Windows.

## Decisión
Construir el **Endpoint Agent en Go** (`agent/`) como un **agente supervisor liviano y modular** que:
1. Gestiona su propia identidad criptográfica (**Ed25519**), enrolamiento, heartbeat, canal saliente TLS/WebSocket, inventario base, ejecución controlada de jobs (PowerShell 7 / WinGet) y actualizaciones firmadas.
2. **Nunca** fusiona ni copia código fuente de MeshAgent ni Zabbix Agent 2.
3. Supervisa el estado, versión y configuración de MeshAgent (Etapa 4) y Zabbix Agent 2 (Etapa 3) como servicios independientes instalados limpiamente por el instalador MSI firmado.
4. Respeta el control del administrador local legítimo (sin persistencia oculta ni mecanismos anti-desinstalación abusivos).

## Justificación
Equilibra velocidad al mercado, robustez operativa, aislamiento de fallos y cumplimiento estricto de licencias comerciales.

## Consecuencias
- **Positivas:** Agente Go pequeño, auditable, con bajo consumo de RAM/CPU y compilación cruzada sencilla para Windows/Linux/macOS; mitigación total del riesgo AGPLv3.
- **Negativas / Trade-offs:** Mayor cuidado en el empaquetado MSI y gestión de versiones compatibles de subagentes.

## Riesgos y Mitigación
- **Riesgo:** Falsos positivos de antivirus/EDR sobre el binario Go o scripts PowerShell.
- **Mitigación:** Firma digital obligatoria (Code Signing) del binario Go y del MSI, comportamiento transparente como Windows Service estándar y ausencia total de técnicas evasivas.
