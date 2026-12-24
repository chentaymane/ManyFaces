// manyfaces-storage reads groups of profile directories on stdin and returns
// one logical size per group, in order. It never opens regular files.
package main

import (
	"encoding/json"
	"errors"
	"io"
	"os"
	"path/filepath"
	"runtime"
	"sync"
)

type usage struct {
	Bytes   int64 `json:"bytes"`
	Files   int64 `json:"files"`
	Partial bool  `json:"partial"`
}

func (u *usage) add(other usage) {
	u.Bytes += other.Bytes
	u.Files += other.Files
	u.Partial = u.Partial || other.Partial
}

type directory struct {
	path  string
	group int
}

// queue holds the directories left to read. Workers take the newest first, which
// keeps it short, and share it so that one huge profile is also read in parallel.
type queue struct {
	mu      sync.Mutex
	ready   sync.Cond
	pending []directory
	active  int // directories being read, which may still add more
	results []usage
}

func (q *queue) take() (directory, bool) {
	q.mu.Lock()
	defer q.mu.Unlock()
	for len(q.pending) == 0 && q.active > 0 {
		q.ready.Wait()
	}
	if len(q.pending) == 0 {
		return directory{}, false
	}
	last := len(q.pending) - 1
	dir := q.pending[last]
	q.pending = q.pending[:last]
	q.active++
	return dir, true
}

func (q *queue) finish(group int, found usage, children []directory) {
	q.mu.Lock()
	defer q.mu.Unlock()
	q.active--
	q.results[group].add(found)
	q.pending = append(q.pending, children...)
	if len(children) > 0 || q.active == 0 {
		q.ready.Broadcast()
	}
}

// read measures the files directly inside dir and lists its subdirectories.
func read(dir directory) (found usage, children []directory) {
	handle, err := os.Open(dir.path)
	if err != nil {
		return usage{Partial: true}, nil
	}
	defer handle.Close()
	for {
		// Bounded batches avoid sorting or materializing a whole cache directory.
		entries, err := handle.ReadDir(256)
		for _, entry := range entries {
			if entry.IsDir() {
				children = append(children, directory{filepath.Join(dir.path, entry.Name()), dir.group})
				continue
			}
			if !entry.Type().IsRegular() {
				continue
			}
			file, err := entry.Info()
			if err != nil {
				found.Partial = true
				continue
			}
			if file.Mode().IsRegular() {
				found.Files++
				found.Bytes += file.Size()
			}
		}
		if err != nil {
			found.Partial = found.Partial || err != io.EOF
			return found, children
		}
	}
}

func measure(groups [][]string) []usage {
	q := &queue{results: make([]usage, len(groups))}
	q.ready.L = &q.mu
	for group, roots := range groups {
		for _, root := range roots {
			info, err := os.Lstat(root)
			if errors.Is(err, os.ErrNotExist) {
				continue // A profile may have no files until its first launch.
			}
			if err != nil || !info.IsDir() {
				q.results[group].Partial = true
				continue
			}
			q.pending = append(q.pending, directory{root, group})
		}
	}
	var workers sync.WaitGroup
	for range min(8, max(4, runtime.NumCPU())) {
		workers.Add(1)
		go func() {
			defer workers.Done()
			for {
				dir, ok := q.take()
				if !ok {
					return
				}
				found, children := read(dir)
				q.finish(dir.group, found, children)
			}
		}()
	}
	workers.Wait()
	return q.results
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
