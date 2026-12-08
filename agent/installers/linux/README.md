# Agente de SOFIA DATA en Linux (ejemplo con systemd)

Esta carpeta trae una **unidad de systemd de ejemplo**, no un paquete `.deb` ni `.rpm` (ADR-0012). Sirve para que el agente arranque con el sistema y pueda ejecutar playbooks de Ansible aprobados desde la consola.

> **Estado de verificación:** el agente Linux se probó en contenedores (pruebas `go test` y suite E2E con `ansible-core` real). La instalación con systemd en una distribución real **no se ha probado todavía** (ver `KNOWN_ISSUES.md`, S7-025).

## 1. Requisitos

- Linux x86-64 o arm64 con systemd.
- Acceso de salida HTTPS a la API de SOFIA DATA. No hace falta abrir puertos de entrada ni SSH.
- Para playbooks: `ansible-core` instalado con el gestor de paquetes del sistema. El agente **nunca** instala Ansible por su cuenta; si falta, el job termina con `ansible_unavailable`.

  ```sh
  # Debian / Ubuntu
  sudo apt-get install -y ansible-core
  # RHEL / Rocky / Alma
  sudo dnf install -y ansible-core
  ```

## 2. Compilar el agente

```sh
cd agent
CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -trimpath -o endpoint-agent ./cmd/endpoint-agent
sudo install -m 0755 endpoint-agent /usr/local/bin/endpoint-agent
endpoint-agent --version   # endpoint-agent 0.8.0 (linux/amd64)
```

## 3. Configurar y enrolar

```sh
sudo install -d -m 0700 /etc/sofia-endpoint-agent
echo 'RMM_API_URL=https://rmm.example.com' | sudo tee /etc/sofia-endpoint-agent/agent.env
sudo chmod 0600 /etc/sofia-endpoint-agent/agent.env

# Token de enrolamiento generado en la consola (Dispositivos → Generar token)
sudo endpoint-agent --api-url https://rmm.example.com --enroll-token '<TOKEN>'
```

El enrolamiento guarda la identidad del equipo en `/var/lib/rmm-endpoint-agent` (solo root). No guarde el token en archivos.

## 4. Instalar el servicio

```sh
sudo install -m 0644 installers/linux/sofia-endpoint-agent.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now sofia-endpoint-agent
systemctl status sofia-endpoint-agent
journalctl -u sofia-endpoint-agent -f
```

## 5. Seguridad

- El servicio corre como **root** porque los playbooks administran el equipo. Lo que protege el equipo es la cadena del canal de jobs: biblioteca de playbooks en SOFIA DATA, aprobación de una segunda persona, firma Ed25519 y SHA-256 del playbook, y auditoría.
- El agente ejecuta `ansible-playbook -i localhost, -c local` con argumentos fijos, sin shell. Las variables viajan en un archivo JSON temporal, nunca en la línea de comandos. El directorio de trabajo y el `HOME` temporal se borran al terminar.
- Las variables `ANSIBLE_*` del entorno del servicio se descartan; el agente fija las suyas.
- Para desinstalar: `systemctl disable --now sofia-endpoint-agent`, borrar la unidad, el binario y `/var/lib/rmm-endpoint-agent`, y revocar el equipo en la consola.
