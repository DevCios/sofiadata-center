# ADR-0012 — Automatización Linux con Ansible sobre el canal de jobs firmados

- **Estado:** Aceptado (aprobado por el usuario el 2026-12-06)
- **Fecha:** 2026-12-06
- **Sprint:** S7.5 ([plan de la Etapa 7](../development/stage-7-plan.md))

## Contexto

El plan de la Etapa 7 incluye automatizar equipos Linux enrolados con Ansible, "`ansible-pull` local, como job tipado y firmado, sin SSH entrante". Hoy:

- el canal de jobs firmados (ADR-0007) ya admite acciones tipadas (`software`, `patch`; ADR-0008), con aprobación de otra persona, expiración, alcance por sucursal y auditoría;
- el agente Go compila y corre en Linux, pero no tiene instalador ni unidad de systemd, y no tiene ejecutor de Ansible;
- la biblioteca de scripts ya guarda cuerpos versionados con SHA-256 y esquema de parámetros.

## Problema

1. **De dónde sale el playbook** que ejecuta el equipo, y cómo se garantiza que es el aprobado.
2. **Cómo se ejecuta** sin abrir una vía de ejecución arbitraria ni de inyección por parámetros.
3. **Qué se puede verificar** sin un Linux de pruebas real.

## Alternativas

**Origen del playbook:**

- **A. `ansible-pull` desde un repositorio Git** (lo que dice el plan). Cada equipo clona un repositorio y ejecuta un playbook.
  - A favor: es el flujo habitual de Ansible y los playbooks viven en Git con su historial.
  - En contra: cada equipo necesita salida a Internet o al servidor Git y, si el repositorio es privado, credenciales guardadas en el equipo. La integridad depende de fijar el commit (SHA-1 de Git), y lo que se aprueba en la consola no es necesariamente lo que el equipo descarga si la rama cambia. Añade un sistema externo a la cadena de confianza.
- **B. Biblioteca de playbooks en SOFIA DATA, entregados dentro del job firmado** (recomendada). El playbook se guarda versionado con SHA-256, igual que los scripts. El payload firmado lleva el contenido y su hash. El agente lo escribe en un directorio temporal y lo ejecuta en local con `ansible-playbook --connection=local`, que es lo mismo que hace `ansible-pull` tras clonar.
  - A favor: sin Git ni credenciales en los equipos, sin dependencia de red externa, y lo aprobado es exactamente lo que se ejecuta (firma Ed25519 más SHA-256). Reutiliza biblioteca, aprobación y auditoría.
  - En contra: un playbook es un único archivo (sin roles ni plantillas en archivos aparte), y no se aprovecha un repositorio Git existente del cliente.
- **C. Ambas.** Más superficie que mantener y probar en un mismo sprint.

**Ejecución:**

- **A. Un script de la biblioteca que llame a `ansible-playbook`.** Reutiliza todo, pero vuelve a pasar argumentos por un shell.
- **B. Ejecutor tipado en el agente**, con argumentos fijos y sin shell (patrón de ADR-0008).

## Decisión

- **Origen B.** Nuevo recurso "playbooks" en el módulo de automatización:
  - un único archivo YAML de hasta 256 KB, versionado con SHA-256 y con esquema de variables (como los scripts);
  - validación en el servidor: el YAML se interpreta como lista de *plays*; cada play apunta solo a `localhost`, `all` o `127.0.0.1`; se rechazan `import_playbook`, `vars_prompt` e `include`/`import_*` de archivos que no existen en el job. **No es un sandbox**: un playbook corre como root y puede hacer lo mismo que un script. La protección es la misma que en los scripts: biblioteca controlada, aprobación de otra persona, firma y auditoría.
- **Ejecución B.** Nuevo `kind` `ansible` en el canal firmado, solo para equipos Linux, con el agente **0.8.0** (la API no lo envía a agentes anteriores):
  - `ansible-playbook -i localhost, -c local playbook.yml -e @vars.json`, más `--check --diff` en modo simulación. Argumentos fijos, sin shell; las variables validadas viajan en un archivo JSON, nunca en la línea de comandos;
  - entorno controlado: salida estándar de Ansible (callback `default`, resultados en JSON), sin colores ni archivos `.retry`, con `HOME` y directorio de trabajo temporales que se borran al terminar. Las variables `ANSIBLE_*` del entorno del servicio se descartan;
  - resultado estructurado (`ok`, `changed`, `failed`, `unreachable`, `skipped` y las tareas fallidas), además de la salida acotada;
  - límite de tiempo de hasta 1 hora;
  - si `ansible-playbook` no está instalado, el job falla con `ansible_unavailable`. El agente nunca instala Ansible: lo instala el administrador con el gestor de paquetes del sistema.
- **Aprobación:** toda ejecución necesita a otra persona, también la simulación, porque algunos módulos ignoran el modo de comprobación.
- **Permisos:** se reutilizan `automation:read`, `automation:write` y `automation:approve`, como en ADR-0008.
- **Linux como servicio:** se añade una unidad de systemd de ejemplo (`installers/linux`) para que el agente corra como root al arrancar. Queda documentada, no empaquetada (sin .deb ni .rpm en este sprint).
- `ansible-pull` desde Git (alternativa A) queda como ampliación futura si un cliente lo pide, con su propio análisis de credenciales y fijado de commits.

## Justificación

La alternativa B cumple la intención del plan (Ansible en local, job tipado y firmado, sin SSH entrante) con la misma cadena de confianza que ya protege scripts, software y parches, y sin introducir Git ni credenciales en los equipos. Lo que se aprueba es exactamente lo que se ejecuta.

## Consecuencias

- Migración con la tabla de playbooks (con RLS) y `ansible` en los `kind` permitidos.
- El agente sube a 0.8.0.
- Los playbooks con roles o plantillas en archivos aparte no se admiten; hay que escribirlos en un solo archivo.
- Las ejecuciones de Ansible aparecen en el historial de automatización junto a scripts, software y parches.

## Riesgos y verificación

- **Sin un Linux de pruebas real** no se puede afirmar que funcione en una distribución concreta. Se verificará:
  - con `go test`, simulando `ansible-playbook`;
  - en el stack E2E, con el agente Linux real y `ansible-core` real en un contenedor, ejecutando un playbook de verdad de punta a punta.

  La prueba en una máquina Linux (systemd, root, distribución real) queda declarada como pendiente.
- **Versiones de Ansible:** la salida puede cambiar entre versiones. Mitigación: interpretar solo el `PLAY RECAP` y las líneas de fallo, y tolerar lo demás. Probado con ansible-core 2.19 (Debian) y en el E2E con el de Ubuntu 24.04.
- **Playbooks largos:** un `apt upgrade` puede tardar. El límite de 1 hora y la expiración del job lo acotan; el heartbeat ya es independiente.

## Nota de implementación (2026-12-06)

El borrador preveía `ANSIBLE_STDOUT_CALLBACK=json`. Al implementarlo se comprobó que ese callback es `ansible.posix.json`, de la colección `ansible.posix`, y no viene en `ansible-core`; un equipo con solo `ansible-core` no lo tiene. El agente usa la salida estándar (`default`, incluida en el núcleo) con `ANSIBLE_CALLBACK_RESULT_FORMAT=json` y lee el `PLAY RECAP` y las líneas `fatal:`/`failed:`. La decisión no cambia: mismos argumentos fijos, sin shell, mismo resultado estructurado.
