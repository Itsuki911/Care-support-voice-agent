package main

import (
	"fmt"
	"log"
	"net/http"
	"os"

	"github.com/Itsuki911/care-support-voice-agent/sandbox-engine/internal/manager"
	"github.com/Itsuki911/care-support-voice-agent/sandbox-engine/internal/provider"
	"github.com/Itsuki911/care-support-voice-agent/sandbox-engine/internal/reset"
	"github.com/Itsuki911/care-support-voice-agent/sandbox-engine/internal/server"
)

func main() {
	addr := os.Getenv("SANDBOX_LISTEN_ADDR")
	if addr == "" {
		addr = "127.0.0.1:8090"
	}
	token := os.Getenv("SANDBOX_SERVICE_TOKEN")
	sock := os.Getenv("DOCKER_SOCKET_PATH")

	dp := provider.NewUnixDockerProvider(sock)
	resetter := &reset.DefaultResetEngine{Provider: dp}
	mgr := manager.New("sandboxd", dp, resetter, manager.MaxGlobalParallel)
	srv := server.New(mgr, token)

	fmt.Fprintf(os.Stdout, "sandboxd listening on %s\n", addr)
	if err := http.ListenAndServe(addr, srv.Handler()); err != nil {
		log.Fatal(err)
	}
}
