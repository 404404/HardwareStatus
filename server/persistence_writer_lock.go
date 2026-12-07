package main

import (
	"errors"
	"os"
	"path/filepath"
	"sort"
	"strings"

	"golang.org/x/sys/unix"
)

const persistenceWriterLockName = ".hardwarestatus-server-writer.lock"

// persistenceWriterLock is held by the real Server process for its complete
// lifetime. Snapshot tools take the same advisory lock non-blockingly before
// reading state, so a backup cannot race an atomic JSON replacement.
type persistenceWriterLock struct {
	files []*os.File
}

func acquirePersistenceWriterLock(opts Options) (*persistenceWriterLock, error) {
	directories := map[string]struct{}{}
	for _, path := range []string{opts.StatsPath, opts.PersistencePath, opts.TokensStatePath} {
		if path == "" || !filepath.IsAbs(path) || filepath.Clean(path) != path {
			return nil, errUnsafeRuntimePath
		}
		directories[filepath.Dir(path)] = struct{}{}
	}
	ordered := make([]string, 0, len(directories))
	for directory := range directories {
		ordered = append(ordered, directory)
	}
	sort.Strings(ordered)
	lock := &persistenceWriterLock{}
	for _, directory := range ordered {
		directoryFD, err := openOrCreateDirectoryWithoutSymlinks(directory)
		if err != nil {
			lock.Close()
			return nil, errors.New("persistence writer lock directory is unsafe")
		}
		fd, openErr := unix.Openat(directoryFD, persistenceWriterLockName,
			unix.O_CREAT|unix.O_RDWR|unix.O_CLOEXEC|unix.O_NOFOLLOW, 0o600)
		_ = unix.Close(directoryFD)
		if openErr != nil {
			lock.Close()
			return nil, errors.New("persistence writer lock is unavailable")
		}
		file := os.NewFile(uintptr(fd), persistenceWriterLockName)
		var stat unix.Stat_t
		if err := unix.Fstat(fd, &stat); err != nil || stat.Mode&unix.S_IFMT != unix.S_IFREG ||
			stat.Nlink != 1 || stat.Uid != uint32(os.Geteuid()) || stat.Mode&0o077 != 0 {
			_ = file.Close()
			lock.Close()
			return nil, errors.New("persistence writer lock metadata is unsafe")
		}
		if err := unix.Flock(fd, unix.LOCK_EX|unix.LOCK_NB); err != nil {
			_ = file.Close()
			lock.Close()
			return nil, errors.New("another HardwareStatus Server holds the persistence writer lock")
		}
		lock.files = append(lock.files, file)
	}
	return lock, nil
}

func openOrCreateDirectoryWithoutSymlinks(path string) (int, error) {
	if !filepath.IsAbs(path) || filepath.Clean(path) != path {
		return -1, errUnsafeRuntimePath
	}
	currentFD, err := unix.Open(string(filepath.Separator), unix.O_RDONLY|unix.O_DIRECTORY|unix.O_CLOEXEC, 0)
	if err != nil {
		return -1, err
	}
	for _, component := range splitPathComponents(path) {
		nextFD, openErr := unix.Openat(currentFD, component,
			unix.O_RDONLY|unix.O_DIRECTORY|unix.O_CLOEXEC|unix.O_NOFOLLOW, 0)
		if openErr == unix.ENOENT {
			if mkdirErr := unix.Mkdirat(currentFD, component, 0o750); mkdirErr != nil && mkdirErr != unix.EEXIST {
				_ = unix.Close(currentFD)
				return -1, mkdirErr
			}
			nextFD, openErr = unix.Openat(currentFD, component,
				unix.O_RDONLY|unix.O_DIRECTORY|unix.O_CLOEXEC|unix.O_NOFOLLOW, 0)
		}
		if openErr != nil {
			_ = unix.Close(currentFD)
			return -1, openErr
		}
		_ = unix.Close(currentFD)
		currentFD = nextFD
	}
	return currentFD, nil
}

func splitPathComponents(path string) []string {
	clean := filepath.Clean(path)
	if clean == string(filepath.Separator) {
		return nil
	}
	return strings.Split(strings.TrimPrefix(clean, string(filepath.Separator)), string(filepath.Separator))
}

func (lock *persistenceWriterLock) Close() {
	if lock == nil {
		return
	}
	for index := len(lock.files) - 1; index >= 0; index-- {
		file := lock.files[index]
		_ = unix.Flock(int(file.Fd()), unix.LOCK_UN)
		_ = file.Close()
	}
	lock.files = nil
}
