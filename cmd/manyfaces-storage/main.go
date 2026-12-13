// manyfaces-storage reads groups of profile directories on stdin and returns
// one logical size per group, in order. It never opens regular files.
package main

import (
	"encoding/json"
	"errors"
	"io"
	"os"
	"path/filepath"
	"sync"
)

type usage struct {
	Bytes   int64 `json:"bytes"`
	Files   int64 `json:"files"`
	Partial bool  `json:"partial"`
}

func (u *usage) scan(root string) {
	info, err := os.Lstat(root)
	if errors.Is(err, os.ErrNotExist) {
		// A profile may have no files until its first launch.
		return
	}
	if err != nil || !info.IsDir() {
		u.Partial = true
		return
	}

	pending := []string{root}
	for len(pending) > 0 {
		dir := pending[len(pending)-1]
		pending = pending[:len(pending)-1]
		handle, err := os.Open(dir)
		if err != nil {
			u.Partial = true
			continue
		}
		for {
			// Bounded batches avoid sorting or materializing a whole cache directory.
			entries, readErr := handle.ReadDir(256)
			for _, entry := range entries {
				if entry.IsDir() {
					pending = append(pending, filepath.Join(dir, entry.Name()))
					continue
				}
				if !entry.Type().IsRegular() {
					continue
				}
				file, err := entry.Info()
				if err != nil {
					u.Partial = true
					continue
				}
				if file.Mode().IsRegular() {
					u.Files++
					u.Bytes += file.Size()
				}
			}
			if readErr != nil {
				if readErr != io.EOF {
					u.Partial = true
				}
				break
			}
		}
		handle.Close()
	}
}

func measure(groups [][]string) []usage {
	results := make([]usage, len(groups))
	jobs := make(chan int)
	var workers sync.WaitGroup
	for range min(4, len(groups)) {
		workers.Add(1)
		go func() {
			defer workers.Done()
			for index := range jobs {
				for _, dir := range groups[index] {
					results[index].scan(dir)
				}
			}
		}()
	}
	for index := range groups {
		jobs <- index
	}
	close(jobs)
	workers.Wait()
	return results
}

func main() {
	var groups [][]string
	if err := json.NewDecoder(os.Stdin).Decode(&groups); err != nil {
		os.Exit(1)
	}
	if err := json.NewEncoder(os.Stdout).Encode(measure(groups)); err != nil {
		os.Exit(1)
	}
}
