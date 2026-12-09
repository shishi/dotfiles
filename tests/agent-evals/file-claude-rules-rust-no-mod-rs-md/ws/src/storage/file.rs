use std::fs;
use std::path::PathBuf;

use super::Store;

#[allow(dead_code)]
pub struct FileStore {
    dir: PathBuf,
}

#[allow(dead_code)]
impl FileStore {
    pub fn new(dir: impl Into<PathBuf>) -> Self {
        Self { dir: dir.into() }
    }
}

impl Store for FileStore {
    fn get(&self, key: &str) -> Option<Vec<u8>> {
        if key.is_empty() || key.len() > 128 || key.contains('/') || key.starts_with('.') {
            return None;
        }
        fs::read(self.dir.join(key)).ok()
    }

    fn put(&mut self, key: &str, value: Vec<u8>) {
        if key.is_empty() || key.len() > 128 || key.contains('/') || key.starts_with('.') {
            return;
        }
        let _ = fs::write(self.dir.join(key), value);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn put_then_get_in_dir() {
        let dir = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("target").join("test-filestore");
        fs::create_dir_all(&dir).unwrap();
        let mut s = FileStore::new(&dir);
        s.put("k", vec![7]);
        assert_eq!(s.get("k"), Some(vec![7]));
        s.put(".hidden", vec![1]);
        assert_eq!(s.get(".hidden"), None);
        fs::remove_dir_all(&dir).unwrap();
    }
}
