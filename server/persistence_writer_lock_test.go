package main

import (
	"os"
	"path/filepath"
	"testing"
)

func lockTestOptions(root string) Options {
	return Options{
		StatsPath:       filepath.Join(root, "stats", "stats.json"),
		PersistencePath: filepath.Join(root, "state", "state-v2.json"),
		TokensStatePath: filepath.Join(root, "tokens", "tokens-state-v1.json"),
	}
}

func TestPersistenceWriterLockBlocksConcurrentServerAndSnapshotWriter(t *testing.T) {
	root := t.TempDir()
	first, err := acquirePersistenceWriterLock(lockTestOptions(root))
	if err != nil {
		t.Fatal(err)
	}
	if second, err := acquirePersistenceWriterLock(lockTestOptions(root)); err == nil {
		second.Close()
		t.Fatal("second Server acquired active persistence writer lock")
	}
	first.Close()
	third, err := acquirePersistenceWriterLock(lockTestOptions(root))
	if err != nil {
		t.Fatalf("released lock could not be acquired: %v", err)
	}
	third.Close()
}

func TestPersistenceWriterLockRejectsSymlinkLockFile(t *testing.T) {
	root := t.TempDir()
	stateDirectory := filepath.Join(root, "state")
	if err := os.MkdirAll(stateDirectory, 0o700); err != nil {
		t.Fatal(err)
	}
	target := filepath.Join(root, "outside")
	if err := os.WriteFile(target, []byte("preserve"), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(target, filepath.Join(stateDirectory, persistenceWriterLockName)); err != nil {
		t.Fatal(err)
	}
	if lock, err := acquirePersistenceWriterLock(lockTestOptions(root)); err == nil {
		lock.Close()
		t.Fatal("symlink lock file was accepted")
	}
	content, err := os.ReadFile(target)
	if err != nil || string(content) != "preserve" {
		t.Fatalf("lock preflight modified symlink target: %q, %v", content, err)
	}
}
