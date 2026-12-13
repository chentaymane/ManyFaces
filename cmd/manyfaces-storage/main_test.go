package main

import (
	"os"
	"path/filepath"
	"strconv"
	"testing"
)

func TestMeasure(t *testing.T) {
	root := t.TempDir()
	cache := filepath.Join(root, "cache-测试")
	if err := os.Mkdir(cache, 0700); err != nil {
		t.Fatal(err)
	}
	for i := range 300 {
		name := filepath.Join(cache, strconv.Itoa(i))
		if err := os.WriteFile(name, []byte("data"), 0600); err != nil {
			t.Fatal(err)
		}
	}
	regular := filepath.Join(root, "prefs")
	if err := os.WriteFile(regular, []byte("abc"), 0600); err != nil {
		t.Fatal(err)
	}
	empty := t.TempDir()
	missing := filepath.Join(root, "absent")
	got := measure([][]string{{root, missing}, {missing}, {empty, cache}, {regular}})
	want := []usage{{Bytes: 1203, Files: 301}, {}, {Bytes: 1200, Files: 300}, {Partial: true}}
	for i, result := range got {
		if result != want[i] {
			t.Errorf("group %d: got %+v, want %+v", i, result, want[i])
		}
	}
}

func TestSkipLinks(t *testing.T) {
	root := t.TempDir()
	outside := t.TempDir()
	if err := os.WriteFile(filepath.Join(outside, "other"), []byte("data"), 0600); err != nil {
		t.Fatal(err)
	}
	link := filepath.Join(root, "link")
	if err := os.Symlink(outside, link); err != nil {
		t.Skip(err)
	}
	got := measure([][]string{{root}, {link}})
	if got[0] != (usage{}) || got[1] != (usage{Partial: true}) {
		t.Fatalf("unexpected link results: %+v", got)
	}
}
