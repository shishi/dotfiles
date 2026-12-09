use std::collections::HashMap;

use super::Store;

#[derive(Default)]
pub struct MemoryStore {
    map: HashMap<String, Vec<u8>>,
}

impl Store for MemoryStore {
    fn get(&self, key: &str) -> Option<Vec<u8>> {
        if key.is_empty() || key.len() > 128 || key.contains('/') {
            return None;
        }
        self.map.get(key).cloned()
    }

    fn put(&mut self, key: &str, value: Vec<u8>) {
        if key.is_empty() || key.len() > 128 || key.contains('/') {
            return;
        }
        self.map.insert(key.to_string(), value);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn put_then_get() {
        let mut s = MemoryStore::default();
        s.put("a", vec![1]);
        assert_eq!(s.get("a"), Some(vec![1]));
    }

    #[test]
    fn rejects_bad_keys() {
        let mut s = MemoryStore::default();
        s.put("a/b", vec![1]);
        s.put("", vec![1]);
        assert_eq!(s.get("a/b"), None);
        assert_eq!(s.get(""), None);
    }
}
