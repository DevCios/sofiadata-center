// Package consent asks the person at the endpoint to allow a remote session.
package consent

import (
	"errors"
	"fmt"
	"syscall"
	"unsafe"
)

const (
	noActiveSession = 0xFFFFFFFF
	mbYesNo         = 0x00000004
	mbIconQuestion  = 0x00000020
	mbDefButton2    = 0x00000100
	idYes           = 6
)

var (
	activeConsoleSession = syscall.NewLazyDLL("kernel32.dll").NewProc("WTSGetActiveConsoleSessionId")
	wtsSendMessage       = syscall.NewLazyDLL("wtsapi32.dll").NewProc("WTSSendMessageW")
)

// Ask shows a Yes/No dialog on the active console session. No answer means no.
// An error means nobody could be asked, so the request must stay pending.
func Ask(message string, timeoutSeconds int) (bool, error) {
	session, _, _ := activeConsoleSession.Call()
	if uint32(session) == noActiveSession {
		return false, errors.New("no interactive user session")
	}
	title, err := syscall.UTF16FromString("Solicitud de soporte remoto")
	if err != nil {
		return false, err
	}
	body, err := syscall.UTF16FromString(message)
	if err != nil {
		return false, err
	}
	var response uint32
	ok, _, callErr := wtsSendMessage.Call(
		0, // current server
		session,
		uintptr(unsafe.Pointer(&title[0])), uintptr((len(title)-1)*2),
		uintptr(unsafe.Pointer(&body[0])), uintptr((len(body)-1)*2),
		uintptr(mbYesNo|mbIconQuestion|mbDefButton2),
		uintptr(timeoutSeconds),
		uintptr(unsafe.Pointer(&response)),
		1, // wait for the answer
	)
	if ok == 0 {
		return false, fmt.Errorf("WTSSendMessage: %w", callErr)
	}
	return response == idYes, nil
}
