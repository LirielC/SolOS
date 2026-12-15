use std::fs::File;
use std::io::{self, BufReader, Read, Seek, SeekFrom};
use std::path::{Path, PathBuf};

#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct GgufMeta {
    pub arch: Option<String>,
    pub layers: Option<u32>,
}

fn read_u32_le<R: Read>(r: &mut R) -> io::Result<u32> {
    let mut buf = [0u8; 4];
    r.read_exact(&mut buf)?;
    Ok(u32::from_le_bytes(buf))
}

fn read_u64_le<R: Read>(r: &mut R) -> io::Result<u64> {
    let mut buf = [0u8; 8];
    r.read_exact(&mut buf)?;
    Ok(u64::from_le_bytes(buf))
}

fn scalar_size(vtype: u32) -> Option<u64> {
    match vtype {
        0 | 1 | 7 => Some(1),
        2 | 3 => Some(2),
        4 | 5 | 6 => Some(4),
        10 | 11 | 12 => Some(8),
        _ => None,
    }
}

fn skip_or_read_val<R: Read + Seek>(r: &mut R, vtype: u32) -> io::Result<(Option<String>, Option<u64>)> {
    if let Some(sz) = scalar_size(vtype) {
        if vtype == 4 {
            return Ok((None, Some(read_u32_le(r)? as u64)));
        }
        if vtype == 10 {
            return Ok((None, Some(read_u64_le(r)?)));
        }
        r.seek(SeekFrom::Current(sz as i64))?;
        return Ok((None, None));
    }
    match vtype {
        8 => {
            let slen = read_u64_le(r)?;
            if slen > 16 * 1024 * 1024 {
                return Err(io::Error::new(io::ErrorKind::InvalidData, "GGUF string too large"));
            }
            if slen <= 256 {
                let mut buf = vec![0u8; slen as usize];
                r.read_exact(&mut buf)?;
                return Ok((Some(String::from_utf8_lossy(&buf).into_owned()), None));
            }
            r.seek(SeekFrom::Current(slen as i64))?;
            Ok((None, None))
        }
        9 => {
            let elem_type = read_u32_le(r)?;
            let count = read_u64_le(r)?;
            if let Some(sz) = scalar_size(elem_type) {
                let total = sz.checked_mul(count).ok_or_else(|| {
                    io::Error::new(io::ErrorKind::InvalidData, "GGUF array overflow")
                })?;
                r.seek(SeekFrom::Current(total as i64))?;
            } else {
                for _ in 0..count {
                    skip_or_read_val(r, elem_type)?;
                }
            }
            Ok((None, None))
        }
        _ => Err(io::Error::new(io::ErrorKind::InvalidData, "Unknown GGUF type")),
    }
}

pub fn parse_gguf_meta(path: &Path) -> io::Result<GgufMeta> {
    let mut r = BufReader::new(File::open(path)?);
    let mut magic = [0u8; 4];
    r.read_exact(&mut magic)?;
    if &magic != b"GGUF" {
        return Err(io::Error::new(io::ErrorKind::InvalidData, "Invalid GGUF header"));
    }
    let version = read_u32_le(&mut r)?;
    let _tensor_count = read_u64_le(&mut r)?;
    let kv_count = read_u64_le(&mut r)?;
    if (version != 2 && version != 3) || kv_count > 65_536 {
        return Ok(GgufMeta::default());
    }
    let mut meta = GgufMeta::default();
    for _ in 0..kv_count {
        let klen = read_u64_le(&mut r)?;
        if klen > 4096 {
            break;
        }
        let mut kbuf = vec![0u8; klen as usize];
        r.read_exact(&mut kbuf)?;
        let key = String::from_utf8_lossy(&kbuf);
        let vtype = read_u32_le(&mut r)?;
        let (sval, uval) = skip_or_read_val(&mut r, vtype)?;
        if key == "general.architecture" {
            if let Some(s) = sval.filter(|v| !v.is_empty()) {
                meta.arch = Some(s);
            }
        } else if key.ends_with(".block_count") {
            if let Some(v) = uval.filter(|&n| n > 0 && n < 10_000) {
                meta.layers = Some(v as u32 + 1);
            }
        }
        if meta.arch.is_some() && meta.layers.is_some() {
            break;
        }
    }
    Ok(meta)
}

pub fn estimate_layers(
    model_bytes: u64,
    context: u32,
    free_mib: u64,
    total_layers: Option<u32>,
    kv_quant: &str,
) -> u32 {
    if free_mib == 0 || model_bytes == 0 {
        return 0;
    }
    let model_mib = model_bytes as f64 / (1024.0 * 1024.0);
    let reserve = ((free_mib as f64 * 0.10).round() as u64).max(640);
    let kv_scale = match kv_quant {
        "f16" => 0.08,
        "q4_0" => 0.025,
        _ => 0.045,
    };
    let kv_mib = ((context as f64 * kv_scale).round() as u64).max(64);
    let usable = free_mib.saturating_sub(reserve).saturating_sub(kv_mib) as f64;
    if usable <= 0.0 {
        return 0;
    }
    if model_mib <= usable {
        return 999;
    }
    let ratio = usable / model_mib;
    let base = total_layers.unwrap_or(32) as f64;
    ((base * ratio) as u32).min(total_layers.unwrap_or(999))
}

pub fn find_draft_pair(target: &Path, candidates: &[PathBuf]) -> Option<PathBuf> {
    let target_size = target.metadata().ok()?.len();
    if target_size < 2 * 1024 * 1024 * 1024 {
        return None;
    }
    let target_arch = parse_gguf_meta(target).ok()?.arch?;
    let max_draft = ((target_size / 4) as u64).min(1536 * 1024 * 1024);
    let mut matched: Vec<(u64, PathBuf)> = candidates
        .iter()
        .filter(|p| p.as_path() != target)
        .filter_map(|p| {
            let sz = p.metadata().ok()?.len();
            if sz == 0 || sz > max_draft {
                return None;
            }
            let arch = parse_gguf_meta(p).ok()?.arch?;
            if arch == target_arch {
                Some((sz, p.clone()))
            } else {
                None
            }
        })
        .collect();
    matched.sort_by_key(|(sz, _)| *sz);
    matched.into_iter().next().map(|(_, p)| p)
}

/// Sequentially pre-warms a GGUF file into the OS page cache in 4 MiB chunks.
pub fn prefetch_file(path: &Path) -> io::Result<u64> {
    let mut f = File::open(path)?;
    let mut buf = vec![0u8; 4 * 1024 * 1024];
    let mut total = 0u64;
    loop {
        let n = f.read(&mut buf)?;
        if n == 0 {
            break;
        }
        total += n as u64;
    }
    Ok(total)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;

    fn make_gguf_bytes(arch: &str, blocks: u32) -> Vec<u8> {
        let mut out = Vec::new();
        out.extend_from_slice(b"GGUF");
        out.extend_from_slice(&3u32.to_le_bytes());
        out.extend_from_slice(&0u64.to_le_bytes());
        out.extend_from_slice(&2u64.to_le_bytes());

        let k1 = b"general.architecture";
        out.extend_from_slice(&(k1.len() as u64).to_le_bytes());
        out.extend_from_slice(k1);
        out.extend_from_slice(&8u32.to_le_bytes());
        out.extend_from_slice(&(arch.len() as u64).to_le_bytes());
        out.extend_from_slice(arch.as_bytes());

        let k2 = format!("{arch}.block_count");
        out.extend_from_slice(&(k2.len() as u64).to_le_bytes());
        out.extend_from_slice(k2.as_bytes());
        out.extend_from_slice(&4u32.to_le_bytes());
        out.extend_from_slice(&blocks.to_le_bytes());
        out
    }

    #[test]
    fn parses_arch_and_layers() {
        let path = std::env::temp_dir().join("solos_loader_test.gguf");
        let mut f = File::create(&path).unwrap();
        f.write_all(&make_gguf_bytes("qwen3", 36)).unwrap();
        drop(f);

        let meta = parse_gguf_meta(&path).unwrap();
        assert_eq!(meta.arch.as_deref(), Some("qwen3"));
        assert_eq!(meta.layers, Some(37));
        assert!(prefetch_file(&path).unwrap() > 0);
        let _ = std::fs::remove_file(&path);
    }

    #[test]
    fn estimates_vram_with_kv_quant() {
        let model_bytes = 4983 * 1024 * 1024;
        assert_eq!(estimate_layers(model_bytes, 8192, 7600, Some(37), "q8_0"), 999);
        assert_eq!(estimate_layers(model_bytes, 8192, 0, Some(37), "q8_0"), 0);
        let big = 7000 * 1024 * 1024;
        let l_f16 = estimate_layers(big, 16384, 7600, Some(48), "f16");
        let l_q8 = estimate_layers(big, 16384, 7600, Some(48), "q8_0");
        assert!(l_q8 > l_f16);
    }
}
