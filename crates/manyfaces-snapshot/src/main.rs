//! Parallel zip archiver behind ManyFaces profile snapshots.
//!
//!   manyfaces-snapshot create <data dir> <archive> [skipped dir name...]  (manifest on stdin)
//!   manyfaces-snapshot restore <archive> <empty dir>
//!
//! An archive is an ordinary zip: `profile.json` plus the profile's files under
//! `data/`. antidetect/snapshots.py reads and writes the same format without this
//! helper. Both commands print `{"files":N,"bytes":N}`, and any unreadable file is
//! an error: a backup that silently misses a cookie database is worse than none.

use std::error::Error;
use std::fs::{self, File};
use std::io::{self, BufReader, BufWriter, Cursor, Read, Write};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, AtomicUsize, Ordering};
use std::sync::mpsc::sync_channel;
use std::thread;

use zip::write::SimpleFileOptions;
use zip::{CompressionMethod, ZipArchive, ZipWriter};

type Result<T> = std::result::Result<T, Box<dyn Error + Send + Sync>>;

const MANIFEST: &str = "profile.json";
const DATA: &str = "data/";
/// Files up to this size are compressed in memory by the workers; larger ones are
/// streamed one at a time, so memory use doesn't grow with the profile.
const IN_MEMORY: u64 = 8 << 20;

#[derive(Debug, PartialEq)]
struct Totals {
    files: u64,
    bytes: u64,
}

struct Entry {
    path: PathBuf,
    name: String,
    size: u64,
}

fn workers() -> usize {
    thread::available_parallelism().map_or(1, |n| n.get()).min(8)
}

fn options(size: u64) -> SimpleFileOptions {
    SimpleFileOptions::default()
        .compression_method(CompressionMethod::Deflated)
        .compression_level(Some(3))
        .unix_permissions(0o600)
        .large_file(size >= u32::MAX as u64)
}

/// Regular files below `root`. Links are left out (browsers use them only as locks).
fn collect(root: &Path, skip: &[String]) -> Result<Vec<Entry>> {
    let mut found = Vec::new();
    let mut pending = vec![(root.to_path_buf(), DATA.to_string())];
    while let Some((dir, prefix)) = pending.pop() {
        for item in fs::read_dir(&dir).map_err(|e| format!("{}: {e}", dir.display()))? {
            let item = item?;
            let kind = item.file_type()?;
            let name = item
                .file_name()
                .into_string()
                .map_err(|n| format!("file name is not valid Unicode: {n:?}"))?;
            if kind.is_dir() {
                if !skip.contains(&name) {
                    pending.push((item.path(), format!("{prefix}{name}/")));
                }
            } else if kind.is_file() {
                found.push(Entry { path: item.path(), name: format!("{prefix}{name}"), size: item.metadata()?.len() });
            }
        }
    }
    Ok(found)
}

/// Add one file to `zip`, returning how many bytes it held.
fn add<W: Write + io::Seek>(zip: &mut ZipWriter<W>, entry: &Entry) -> Result<u64> {
    let describe = |e: io::Error| format!("{}: {e}", entry.path.display());
    zip.start_file(entry.name.as_str(), options(entry.size))?;
    let mut file = BufReader::with_capacity(1 << 17, File::open(&entry.path).map_err(describe)?);
    Ok(io::copy(&mut file, zip).map_err(describe)?)
}

fn create(root: &Path, archive: &Path, skip: &[String], manifest: &[u8]) -> Result<Totals> {
    let (small, large): (Vec<Entry>, Vec<Entry>) =
        collect(root, skip)?.into_iter().partition(|e| e.size <= IN_MEMORY);
    let mut zip = ZipWriter::new(BufWriter::with_capacity(1 << 20, File::create_new(archive)?));
    zip.start_file(MANIFEST, options(0))?;
    zip.write_all(manifest)?;

    let mut totals = Totals { files: (small.len() + large.len()) as u64, bytes: 0 };
    let next = AtomicUsize::new(0);
    thread::scope(|scope| -> Result<()> {
        // Bounded: workers wait for the disk instead of piling up compressed files.
        let (send, receive) = sync_channel::<Result<(u64, Vec<u8>)>>(workers());
        for _ in 0..workers().min(small.len()) {
            let (send, next, small) = (send.clone(), &next, &small);
            scope.spawn(move || {
                while let Some(entry) = small.get(next.fetch_add(1, Ordering::Relaxed)) {
                    let packed = (|| {
                        let mut one = ZipWriter::new(Cursor::new(Vec::new()));
                        let bytes = add(&mut one, entry)?;
                        Ok((bytes, one.finish()?.into_inner()))
                    })();
                    if send.send(packed).is_err() {
                        return; // the writer failed and stopped listening
                    }
                }
            });
        }
        drop(send);
        for packed in receive {
            let (bytes, one) = packed?;
            zip.raw_copy_file(ZipArchive::new(Cursor::new(one))?.by_index_raw(0)?)?;
            totals.bytes += bytes;
        }
        Ok(())
    })?;
    for entry in &large {
        totals.bytes += add(&mut zip, entry)?;
    }
    zip.finish()?.into_inner().map_err(|e| e.into_error())?.sync_all()?;
    Ok(totals)
}

fn restore(archive: &Path, target: &Path) -> Result<Totals> {
    let open = || -> Result<_> { Ok(ZipArchive::new(BufReader::new(File::open(archive)?))?) };
    let count = open()?.len();
    let (next, files, bytes) = (AtomicUsize::new(0), AtomicU64::new(0), AtomicU64::new(0));
    thread::scope(|scope| -> Result<()> {
        let handles: Vec<_> = (0..workers().min(count))
            .map(|_| {
                let (open, next, files, bytes) = (&open, &next, &files, &bytes);
                scope.spawn(move || -> Result<()> {
                    let mut zip = open()?; // a file handle of its own
                    loop {
                        let index = next.fetch_add(1, Ordering::Relaxed);
                        if index >= count {
                            return Ok(());
                        }
                        let mut entry = zip.by_index(index)?;
                        if entry.is_dir() || entry.name() == MANIFEST {
                            continue;
                        }
                        // enclosed_name() refuses absolute paths and "..".
                        let path = entry.enclosed_name().ok_or("unsafe path in archive")?;
                        let path = target.join(path.strip_prefix(DATA)?);
                        if let Some(parent) = path.parent() {
                            fs::create_dir_all(parent)?;
                        }
                        // create_new: two entries must never write to one file.
                        let mut out = BufWriter::new(File::create_new(&path)?);
                        // Reading to the end also verifies the entry's CRC.
                        bytes.fetch_add(io::copy(&mut entry, &mut out)?, Ordering::Relaxed);
                        out.flush()?;
                        files.fetch_add(1, Ordering::Relaxed);
                    }
                })
            })
            .collect();
        for handle in handles {
            handle.join().map_err(|_| "worker panicked")??;
        }
        Ok(())
    })?;
    Ok(Totals { files: files.into_inner(), bytes: bytes.into_inner() })
}

fn run() -> Result<Totals> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match args.iter().map(String::as_str).collect::<Vec<_>>()[..] {
        ["create", root, archive, ..] => {
            let mut manifest = Vec::new();
            io::stdin().read_to_end(&mut manifest)?;
            create(Path::new(root), Path::new(archive), &args[3..], &manifest)
        }
        ["restore", archive, target] => restore(Path::new(archive), Path::new(target)),
        _ => Err("usage: manyfaces-snapshot create <dir> <archive> [skip...] | restore <archive> <dir>".into()),
    }
}

fn main() {
    match run() {
        Ok(t) => println!("{{\"files\":{},\"bytes\":{}}}", t.files, t.bytes),
        Err(e) => {
            eprintln!("{e}");
            std::process::exit(1);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    struct Temp(PathBuf);
    impl Temp {
        fn new(name: &str) -> Self {
            let dir = std::env::temp_dir().join(format!("manyfaces-{name}-{}", std::process::id()));
            let _ = fs::remove_dir_all(&dir);
            fs::create_dir_all(&dir).unwrap();
            Temp(dir)
        }
    }
    impl Drop for Temp {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    #[test]
    fn round_trip_keeps_files_and_skips_caches() {
        let temp = Temp::new("round-trip");
        let (source, target, archive) = (temp.0.join("in"), temp.0.join("out"), temp.0.join("a.zip"));
        fs::create_dir_all(source.join("storage/测试")).unwrap();
        fs::create_dir_all(source.join("cache2/entries")).unwrap();
        fs::create_dir(&target).unwrap();
        fs::write(source.join("cache2/entries/x"), b"cached").unwrap();
        fs::write(source.join("empty"), b"").unwrap();
        for i in 0..300 {
            fs::write(source.join(format!("storage/测试/{i}")), vec![i as u8; i]).unwrap();
        }
        let large: Vec<u8> = (0..IN_MEMORY + 1).map(|i| (i % 251) as u8).collect();
        fs::write(source.join("large.sqlite"), &large).unwrap();

        let made = create(&source, &archive, &["cache2".into()], b"{}").unwrap();
        assert_eq!(made, Totals { files: 302, bytes: (0..300).sum::<u64>() + large.len() as u64 });
        assert_eq!(restore(&archive, &target).unwrap(), made);
        assert_eq!(fs::read(target.join("large.sqlite")).unwrap(), large);
        assert_eq!(fs::read(target.join("storage/测试/299")).unwrap(), vec![43u8; 299]);
        assert!(target.join("empty").is_file());
        assert!(!target.join("cache2").exists());
        assert!(create(&source, &archive, &[], b"{}").is_err(), "must not overwrite an archive");
    }

    #[test]
    fn unsafe_and_damaged_archives_are_refused() {
        let temp = Temp::new("unsafe");
        for name in ["data/../../escape", "/etc/escape", "elsewhere/file"] {
            let (archive, target) = (temp.0.join("bad.zip"), temp.0.join("out"));
            let _ = fs::remove_dir_all(&target);
            fs::create_dir(&target).unwrap();
            let mut zip = ZipWriter::new(File::create(&archive).unwrap());
            zip.start_file(name, options(0)).unwrap();
            zip.write_all(b"x").unwrap();
            zip.finish().unwrap();
            assert!(restore(&archive, &target).is_err(), "{name}");
            assert_eq!(fs::read_dir(&target).unwrap().count(), 0, "{name}");
        }
        fs::write(temp.0.join("not.zip"), b"nope").unwrap();
        assert!(restore(&temp.0.join("not.zip"), &temp.0).is_err());
    }
}
