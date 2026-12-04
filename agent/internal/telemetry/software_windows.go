//go:build windows

package telemetry

import (
	"syscall"
	"unsafe"
)

const (
	uninstallPath = `SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall`
	keyWow6464    = 0x0100
	keyWow6432    = 0x0200
)

// collectSoftware reads the machine-wide Uninstall keys of both registry views.
// Per-user installs (HKU) are not collected.
func collectSoftware() []SoftwareItem {
	items := readUninstallView(keyWow6464, "x64")
	return append(items, readUninstallView(keyWow6432, "x86")...)
}

func readUninstallView(view uint32, arch string) []SoftwareItem {
	root, err := openKey(syscall.HKEY_LOCAL_MACHINE, uninstallPath, view)
	if err != nil {
		return nil
	}
	defer syscall.RegCloseKey(root)

	var items []SoftwareItem
	for index := uint32(0); ; index++ {
		name, err := enumSubKey(root, index)
		if err != nil {
			break
		}
		sub, err := openKey(root, name, view)
		if err != nil {
			continue
		}
		item, ok := readEntry(sub, arch)
		syscall.RegCloseKey(sub)
		if ok {
			items = append(items, item)
		}
	}
	return items
}

// readEntry skips system components and updates, which are not applications.
func readEntry(key syscall.Handle, arch string) (SoftwareItem, bool) {
	if readDWORD(key, "SystemComponent") == 1 || readString(key, "ParentKeyName") != "" {
		return SoftwareItem{}, false
	}
	switch readString(key, "ReleaseType") {
	case "Update", "Hotfix", "Security Update":
		return SoftwareItem{}, false
	}
	name := readString(key, "DisplayName")
	if name == "" {
		return SoftwareItem{}, false
	}
	return SoftwareItem{
		Name:         name,
		Version:      readString(key, "DisplayVersion"),
		Publisher:    readString(key, "Publisher"),
		InstallDate:  readString(key, "InstallDate"),
		Architecture: arch,
	}, true
}

func openKey(parent syscall.Handle, path string, view uint32) (syscall.Handle, error) {
	p, err := syscall.UTF16PtrFromString(path)
	if err != nil {
		return 0, err
	}
	var h syscall.Handle
	err = syscall.RegOpenKeyEx(parent, p, 0, syscall.KEY_READ|view, &h)
	return h, err
}

func enumSubKey(key syscall.Handle, index uint32) (string, error) {
	buf := make([]uint16, 256)
	n := uint32(len(buf))
	if err := syscall.RegEnumKeyEx(key, index, &buf[0], &n, nil, nil, nil, nil); err != nil {
		return "", err
	}
	return syscall.UTF16ToString(buf[:n]), nil
}

func readString(key syscall.Handle, value string) string {
	name, err := syscall.UTF16PtrFromString(value)
	if err != nil {
		return ""
	}
	var typ, size uint32
	if syscall.RegQueryValueEx(key, name, nil, &typ, nil, &size) != nil || size == 0 || size > 64*1024 {
		return ""
	}
	if typ != syscall.REG_SZ && typ != syscall.REG_EXPAND_SZ {
		return ""
	}
	buf := make([]uint16, size/2+1)
	if syscall.RegQueryValueEx(key, name, nil, &typ, (*byte)(unsafe.Pointer(&buf[0])), &size) != nil {
		return ""
	}
	return syscall.UTF16ToString(buf)
}

func readDWORD(key syscall.Handle, value string) uint32 {
	name, err := syscall.UTF16PtrFromString(value)
	if err != nil {
		return 0
	}
	var typ, val uint32
	size := uint32(4)
	if syscall.RegQueryValueEx(key, name, nil, &typ, (*byte)(unsafe.Pointer(&val)), &size) != nil || typ != syscall.REG_DWORD {
		return 0
	}
	return val
}
