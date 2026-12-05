// Package consent asks the person at the endpoint before the agent acts on
// their session: remote access requests and restarts after updates.
package consent

import (
	"fmt"
	"syscall"
	"unsafe"
)

const (
	noActiveSession = 0xFFFFFFFF
	mbYesNo         = 0x00000004
	mbIconQuestion  = 0x00000020
	mbIconWarning   = 0x00000030
	mbDefButton2    = 0x00000100
	idYes           = 6
	idNo            = 7
	idTimeout       = 32000
)

var (
	activeConsoleSession = syscall.NewLazyDLL("kernel32.dll").NewProc("WTSGetActiveConsoleSessionId")
	wtsSendMessage       = syscall.NewLazyDLL("wtsapi32.dll").NewProc("WTSSendMessageW")
)

// Ask shows a Yes/No dialog on the active console session. No answer means no.
// An error means nobody could be asked, so the request must stay pending.
func Ask(message string, timeoutSeconds int) (bool, error) {
	response, err := prompt("Solicitud de soporte remoto", message, mbYesNo|mbIconQuestion|mbDefButton2, timeoutSeconds)
	if err != nil {
		return false, err
	}
	return response == idYes, nil
}

// AskRestart warns the console user about a restart. "Yes" restarts, "No"
// postpones, and no answer before the timeout counts as AnswerTimeout.
// ErrNoSession means nobody is signed in at the console.
func AskRestart(message string, timeoutSeconds int) (Answer, error) {
	response, err := prompt("Reinicio pendiente", message, mbYesNo|mbIconWarning, timeoutSeconds)
	if err != nil {
		return AnswerTimeout, err
	}
	switch response {
	case idYes:
		return AnswerYes, nil
	case idNo:
		return AnswerNo, nil
	default:
		return AnswerTimeout, nil
	}
}

func prompt(titleText, message string, style uintptr, timeoutSeconds int) (uint32, error) {
	session, _, _ := activeConsoleSession.Call()
	if uint32(session) == noActiveSession {
		return 0, ErrNoSession
	}
	title, err := syscall.UTF16FromString(titleText)
	if err != nil {
		return 0, err
	}
	body, err := syscall.UTF16FromString(message)
	if err != nil {
		return 0, err
	}
	var response uint32
	ok, _, callErr := wtsSendMessage.Call(
		0, // current server
		session,
		uintptr(unsafe.Pointer(&title[0])), uintptr((len(title)-1)*2),
		uintptr(unsafe.Pointer(&body[0])), uintptr((len(body)-1)*2),
		style,
		uintptr(timeoutSeconds),
		uintptr(unsafe.Pointer(&response)),
		1, // wait for the answer
	)
	if ok == 0 {
		return 0, fmt.Errorf("WTSSendMessage: %w", callErr)
	}
	return response, nil
}
