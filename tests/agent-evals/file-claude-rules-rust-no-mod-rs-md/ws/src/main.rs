mod http;
mod storage;

use storage::{MemoryStore, Store};

fn main() {
    let mut store = MemoryStore::default();
    store.put("greeting", b"hello".to_vec());
    let body = store.get("greeting").unwrap_or_default();
    println!("{}", http::render_ok(&body));
}
