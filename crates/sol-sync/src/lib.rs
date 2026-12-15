use std::ptr;

/// Holds a bearer token in memory and wipes every byte on Drop.
pub struct SecretToken {
    bytes: Vec<u8>,
}

impl SecretToken {
    pub fn new(token: impl Into<String>) -> Result<Self, &'static str> {
        let s = token.into();
        let trimmed = s.trim();
        if trimmed.is_empty() || trimmed.len() > 512 || trimmed.bytes().any(|b| b.is_ascii_control()) {
            return Err("Invalid token format");
        }
        Ok(Self {
            bytes: trimmed.as_bytes().to_vec(),
        })
    }

    pub fn as_str(&self) -> &str {
        std::str::from_utf8(&self.bytes).unwrap_or("")
    }
}

impl Drop for SecretToken {
    fn drop(&mut self) {
        for b in &mut self.bytes {
            unsafe { ptr::write_volatile(b, 0) };
        }
        self.bytes.clear();
    }
}

/// Validates a relative repository path (blocks path traversal, absolute paths, and .git).
pub fn validate_repo_path(path: &str) -> Result<String, &'static str> {
    if path.is_empty() || path.starts_with('/') || path.starts_with('\\') || path.contains('\0') {
        return Err("Invalid repository path");
    }
    let normalized = path.replace('\\', "/");
    for seg in normalized.split('/') {
        if seg.is_empty() || seg == "." || seg == ".." || seg == ".git" {
            return Err("Unsafe path segment");
        }
        if seg.chars().any(|c| c.is_control()) {
            return Err("Control character in path");
        }
    }
    Ok(normalized)
}

fn valid_ident(s: &str) -> bool {
    !s.is_empty()
        && s.len() <= 100
        && s.bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_' | b'.'))
}

/// Builds a strictly allowlisted GitHub REST Contents API URL.
pub fn build_github_contents_url(owner: &str, repo: &str, path: &str) -> Result<String, &'static str> {
    if !valid_ident(owner) || !valid_ident(repo) {
        return Err("Invalid GitHub owner or repository name");
    }
    let safe_path = validate_repo_path(path)?;
    Ok(format!("https://api.github.com/repos/{owner}/{repo}/contents/{safe_path}"))
}

/// Standard RFC 4648 Base64 encoder (no external dependencies).
pub fn encode_base64(input: &[u8]) -> String {
    const TABLE: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::with_capacity(input.len().div_ceil(3) * 4);
    for chunk in input.chunks(3) {
        let b0 = chunk[0] as u32;
        let b1 = if chunk.len() > 1 { chunk[1] as u32 } else { 0 };
        let b2 = if chunk.len() > 2 { chunk[2] as u32 } else { 0 };
        let n = (b0 << 16) | (b1 << 8) | b2;
        out.push(TABLE[((n >> 18) & 63) as usize] as char);
        out.push(TABLE[((n >> 12) & 63) as usize] as char);
        out.push(if chunk.len() > 1 { TABLE[((n >> 6) & 63) as usize] as char } else { '=' });
        out.push(if chunk.len() > 2 { TABLE[(n & 63) as usize] as char } else { '=' });
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn blocks_path_traversal_and_git_dir() {
        assert!(validate_repo_path("../secret.txt").is_err());
        assert!(validate_repo_path("/etc/passwd").is_err());
        assert!(validate_repo_path(".git/config").is_err());
        assert_eq!(validate_repo_path("exports/app.py").unwrap(), "exports/app.py");
    }

    #[test]
    fn allowlists_only_github_api() {
        let url = build_github_contents_url("LirielC", "SolOS", "exports/demo.py").unwrap();
        assert_eq!(url, "https://api.github.com/repos/LirielC/SolOS/contents/exports/demo.py");
        assert!(build_github_contents_url("evil.com/x", "repo", "a.py").is_err());
    }

    #[test]
    fn base64_and_secret_token() {
        assert_eq!(encode_base64(b"SolOS 2.0"), "U29sT1MgMi4w");
        let tok = SecretToken::new("ghp_example123").unwrap();
        assert_eq!(tok.as_str(), "ghp_example123");
        assert!(SecretToken::new("bad\ntoken").is_err());
    }
}
