# Instalador MSI Windows — Endpoint Agent

Este directorio contiene la definición declarativa para **WiX Toolset v5** (`Product.wxs`) que empaqueta el binario compilado `endpoint-agent.exe` como un servicio Windows estándar (`RmmEndpointAgent`).

## Principios de Seguridad y Marca (ADR-0002 / ADR-0005)

- **Independencia de marca:** El nombre técnico del servicio (`RmmEndpointAgent`) y la ruta (`Program Files\RmmEndpointAgent`) son neutrales. El nombre comercial (`SOFIA DATA AGENT`) se inyecta en tiempo de compilación vía parámetros `-d`.
- **Desinstalación legítima:** `ServiceControl Remove="uninstall"` detiene y elimina limpiamente el servicio cuando el administrador local desinstala el MSI (sin persistencia oculta).
- **Motores externos independientes:** MeshAgent (Etapa 4) y Zabbix Agent 2 (Etapa 3) se instalarán como paquetes/servicios independientes supervisados por `endpoint-agent.exe`, nunca fusionados en el binario Go.

## Compilación (Windows / CI con Go 1.24 + WiX v5)

```powershell
# 1. Compilar binario Windows amd64
cd agent
$env:GOOS="windows"; $env:GOARCH="amd64"
go build -trimpath -ldflags "-s -w" -o dist/endpoint-agent.exe ./cmd/endpoint-agent

# 2. Construir MSI con nombre comercial configurable
wix build installers/windows-msi/Product.wxs `
  -d BrandProductName="SOFIA DATA AGENT" `
  -d BrandManufacturer="SOFIA DATA" `
  -d AgentVersion="0.2.0" `
  -d BinaryPath="dist/endpoint-agent.exe" `
  -o dist/endpoint-agent-0.2.0-amd64.msi
```

## Instalación silenciosa con enrolamiento

```powershell
msiexec /i endpoint-agent-0.2.0-amd64.msi /qn API_URL="https://rmm.example.com" ENROLL_TOKEN="enr_..."
```
