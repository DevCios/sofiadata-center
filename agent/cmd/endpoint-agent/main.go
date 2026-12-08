package main

import (
	"context"
	"flag"
	"fmt"
	"log"
	"os"
	"os/signal"
	"path/filepath"
	"runtime"
	"syscall"
	"time"

	"rmm/endpoint-agent/internal/client"
	"rmm/endpoint-agent/internal/identity"
	"rmm/endpoint-agent/internal/service"
)

const agentVersion = "0.8.0"

func defaultStateDir() string {
	if runtime.GOOS == "windows" {
		programData := os.Getenv("ProgramData")
		if programData != "" {
			return filepath.Join(programData, "RmmEndpointAgent")
		}
	}
	return "/var/lib/rmm-endpoint-agent"
}

func main() {
	var (
		apiURL      = flag.String("api-url", "", "Core API base URL (e.g. https://rmm.example.com)")
		stateDir    = flag.String("state-dir", defaultStateDir(), "Directory for persisted cryptographic device identity")
		enrollToken = flag.String("enroll-token", "", "One-time or limited-use enrollment token issued by console")
		hostnameArg = flag.String("hostname", "", "Override detected hostname")
		once        = flag.Bool("once", false, "Send a single signed heartbeat and exit")
		showVersion = flag.Bool("version", false, "Print agent version and exit")
		insecure    = flag.Bool("allow-insecure-http", false, "Allow plaintext HTTP to a non-loopback API (lab use only)")
	)
	flag.Parse()

	if *showVersion {
		fmt.Printf("endpoint-agent %s (%s/%s)\n", agentVersion, runtime.GOOS, runtime.GOARCH)
		return
	}

	if *apiURL == "" {
		*apiURL = os.Getenv("RMM_API_URL")
	}
	if *apiURL == "" {
		log.Fatal("missing --api-url or RMM_API_URL")
	}

	if err := client.ValidateBaseURL(*apiURL, *insecure); err != nil {
		log.Fatal(err)
	}

	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	apiClient := client.New(*apiURL, 15*time.Second)

	// Enrollment mode
	if *enrollToken != "" {
		host := *hostnameArg
		if host == "" {
			host, _ = os.Hostname()
		}
		if host == "" {
			host = "unknown-host"
		}

		pubB64, privB64, fp, err := identity.GenerateKeypair()
		if err != nil {
			log.Fatalf("keypair generation failed: %v", err)
		}

		resp, err := apiClient.Enroll(ctx, client.EnrollRequest{
			EnrollmentToken:  *enrollToken,
			Hostname:         host,
			OSFamily:         runtime.GOOS,
			OSVersion:        runtime.GOOS + "/" + runtime.GOARCH,
			Arch:             runtime.GOARCH,
			AgentVersion:     agentVersion,
			PublicKeyEd25519: pubB64,
		})
		if err != nil {
			log.Fatalf("enrollment failed: %v", err)
		}

		st := &identity.State{
			DeviceID:         resp.DeviceID,
			TenantID:         resp.TenantID,
			PublicKeyB64:     pubB64,
			PrivateKeyB64:    privB64,
			KeyFingerprint:   fp,
			HeartbeatSeconds: resp.HeartbeatSeconds,
			EnrolledAtUTC:    time.Now().UTC().Format(time.RFC3339),
			JobSigningKeyB64: resp.JobSigningKey,
		}
		if err := identity.Save(*stateDir, st); err != nil {
			log.Fatalf("failed to persist device identity: %v", err)
		}
		log.Printf("INFO: enrolled successfully (device_id=%s tenant_id=%s)", st.DeviceID, st.TenantID)
		if !*once {
			return
		}
	}

	st, err := identity.Load(*stateDir)
	if err != nil {
		log.Fatalf("failed to load enrolled identity from %s: %v", *stateDir, err)
	}

	runner := &service.Runner{
		Client:       apiClient,
		State:        st,
		AgentVersion: agentVersion,
		Hostname:     *hostnameArg,
		StartedAt:    time.Now(),
	}

	if *once {
		if _, err := runner.SendOnce(ctx); err != nil {
			log.Fatalf("heartbeat failed: %v", err)
		}
		log.Printf("INFO: single heartbeat sent successfully (device_id=%s)", st.DeviceID)
		return
	}

	if err := runner.RunLoop(ctx); err != nil && err != context.Canceled {
		log.Fatalf("agent exited with error: %v", err)
	}
}
