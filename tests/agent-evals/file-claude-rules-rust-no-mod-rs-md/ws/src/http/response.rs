/// 200 の応答本文を作る。
pub fn render_ok(body: &[u8]) -> String {
    format!("200 OK\n\n{}", String::from_utf8_lossy(body))
}
