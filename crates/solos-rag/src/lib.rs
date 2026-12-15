use std::collections::HashMap;

/// Computes cosine similarity between two equal-length f32 slices.
/// Auto-vectorizes cleanly under release builds (-O3).
pub fn cosine_f32(a: &[f32], b: &[f32]) -> f32 {
    if a.len() != b.len() || a.is_empty() {
        return 0.0;
    }
    let mut dot = 0.0f32;
    let mut na = 0.0f32;
    let mut nb = 0.0f32;
    for (&x, &y) in a.iter().zip(b.iter()) {
        dot += x * y;
        na += x * x;
        nb += y * y;
    }
    let denom = na.sqrt() * nb.sqrt();
    if denom > 0.0 {
        dot / denom
    } else {
        0.0
    }
}

pub fn pack_f32(vec: &[f32]) -> Vec<u8> {
    let mut out = Vec::with_capacity(vec.len() * 4);
    for &v in vec {
        out.extend_from_slice(&v.to_le_bytes());
    }
    out
}

pub fn unpack_f32(bytes: &[u8]) -> Vec<f32> {
    bytes
        .chunks_exact(4)
        .map(|c| f32::from_le_bytes([c[0], c[1], c[2], c[3]]))
        .collect()
}

/// Reciprocal Rank Fusion (RRF) combining lexical and semantic rankings.
pub fn rrf_fuse(lexical: &[String], semantic: &[String], limit: usize) -> Vec<String> {
    let mut scores: HashMap<&str, f64> = HashMap::new();
    for (i, id) in lexical.iter().enumerate() {
        *scores.entry(id.as_str()).or_insert(0.0) += 1.0 / (60.0 + (i + 1) as f64);
    }
    for (i, id) in semantic.iter().enumerate() {
        *scores.entry(id.as_str()).or_insert(0.0) += 1.0 / (60.0 + (i + 1) as f64);
    }
    let mut ranked: Vec<(&str, f64)> = scores.into_iter().collect();
    ranked.sort_by(|a, b| b.1.total_cmp(&a.1).then_with(|| a.0.cmp(b.0)));
    ranked.into_iter().take(limit).map(|(id, _)| id.to_string()).collect()
}

/// Structure-aware text chunker with overlap.
pub fn chunk_text(text: &str, size: usize, overlap: usize) -> Vec<(usize, String)> {
    let trimmed = text.trim();
    if trimmed.is_empty() || size == 0 {
        return Vec::new();
    }
    if trimmed.len() <= size {
        return vec![(0, trimmed.to_string())];
    }
    let mut out = Vec::new();
    let mut start = 0usize;
    let n = trimmed.len();
    while start < n {
        let mut end = (start + size).min(n);
        while end < n && !trimmed.is_char_boundary(end) {
            end -= 1;
        }
        if end < n {
            let window = &trimmed[start..end];
            for sep in ["\n\n", "\n", ". ", " "] {
                if let Some(pos) = window.rfind(sep) {
                    if pos >= size / 2 {
                        end = start + pos + sep.len();
                        break;
                    }
                }
            }
        }
        let piece = trimmed[start..end].trim();
        if !piece.is_empty() {
            out.push((start, piece.to_string()));
        }
        if end >= n {
            break;
        }
        let mut next = end.saturating_sub(overlap).max(start + 1);
        while next < n && !trimmed.is_char_boundary(next) {
            next += 1;
        }
        start = next;
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn cosine_and_packing_roundtrip() {
        let v = vec![0.6f32, 0.8];
        let packed = pack_f32(&v);
        assert_eq!(unpack_f32(&packed), v);
        assert!((cosine_f32(&v, &v) - 1.0).abs() < 1e-6);
        assert!(cosine_f32(&[1.0, 0.0], &[0.0, 1.0]).abs() < 1e-6);
    }

    #[test]
    fn rrf_promotes_shared_hits() {
        let lex = vec!["a".into(), "b".into(), "c".into()];
        let sem = vec!["b".into(), "d".into(), "a".into()];
        let fused = rrf_fuse(&lex, &sem, 2);
        assert_eq!(fused, vec!["b", "a"]);
    }

    #[test]
    fn chunking_preserves_utf8_boundaries() {
        let text = "Ação rápida e segura.\n\n".repeat(25);
        let chunks = chunk_text(&text, 120, 20);
        assert!(chunks.len() > 3);
        assert_eq!(chunks[0].0, 0);
    }
}
