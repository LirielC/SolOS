use solos_hw::{discover_physical_cores, render_sidebar, HardwareSnapshot};
use solos_loader::{find_draft_pair, parse_gguf_meta};
use std::env;
use std::fs;
use std::io::{self, BufRead, Write};
use std::path::{Path, PathBuf};

pub const VERSION: &str = "2.0.0-alpha.1";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Theme {
    Amber,
    Mono,
}

impl Theme {
    pub fn accent(self) -> &'static str {
        match self {
            Theme::Amber => "\x1b[33m",
            Theme::Mono => "\x1b[1m",
        }
    }

    pub fn reset() -> &'static str {
        "\x1b[0m"
    }
}

pub fn scan_gguf_dir(dir: &Path) -> Vec<PathBuf> {
    let mut found = Vec::new();
    if let Ok(entries) = fs::read_dir(dir) {
        for entry in entries.flatten() {
            let p = entry.path();
            if p.is_file() {
                if let Some(ext) = p.extension().and_then(|e| e.to_str()) {
                    if ext.eq_ignore_ascii_case("gguf") {
                        found.push(p);
                    }
                }
            }
        }
    }
    found.sort();
    found
}

pub fn format_header(backend: &str, model: &str, theme: Theme) -> String {
    format!(
        "{}SolOS {}   /   OFFLINE   /   {}   {}{}",
        theme.accent(),
        VERSION,
        backend,
        model,
        Theme::reset()
    )
}

fn cmd_models(dir: &Path) {
    let models = scan_gguf_dir(dir);
    if models.is_empty() {
        println!("Nenhum modelo .gguf encontrado em {}", dir.display());
        return;
    }
    for (idx, p) in models.iter().enumerate() {
        let meta = parse_gguf_meta(p).unwrap_or_default();
        let draft = find_draft_pair(p, &models);
        let size_mib = p.metadata().map(|m| m.len() / (1024 * 1024)).unwrap_or(0);
        println!(
            "{} {} ({} MiB) · arch={} · layers={}{}",
            idx + 1,
            p.file_name().unwrap_or_default().to_string_lossy(),
            size_mib,
            meta.arch.as_deref().unwrap_or("?"),
            meta.layers.map(|n| n.to_string()).unwrap_or_else(|| "?".into()),
            draft
                .and_then(|d| d.file_name().map(|n| format!(" · draft={}", n.to_string_lossy())))
                .unwrap_or_default()
        );
    }
}

fn cmd_status(theme: Theme) {
    let cores = discover_physical_cores();
    let snap = HardwareSnapshot::default();
    println!("{}", format_header("RUST-CORE", "SolOS", theme));
    println!("Núcleos físicos detectados: {} ({:?})", cores.len(), cores);
    for line in render_sidebar(&snap) {
        println!("  {line}");
    }
}

fn main() {
    let args: Vec<String> = env::args().collect();
    let mut theme = Theme::Amber;

    if let Some(flag) = args.get(1).map(|s| s.as_str()) {
        match flag {
            "--version" | "-V" => {
                println!("SolOS {VERSION}");
                return;
            }
            "--status" => {
                cmd_status(theme);
                return;
            }
            "--models" => {
                let dir = args.get(2).map(PathBuf::from).unwrap_or_else(|| PathBuf::from("."));
                cmd_models(&dir);
                return;
            }
            _ => {}
        }
    }

    println!("{}", format_header("OFFLINE", "SolOS Native TUI", theme));
    println!("Comandos: /status · /modelos <pasta> · /tema ambar|mono · /ajuda · /sair");
    let stdin = io::stdin();
    let mut stdout = io::stdout();
    for line in stdin.lock().lines() {
        let Ok(raw) = line else { break };
        let cmd = raw.trim();
        if cmd == "/sair" {
            break;
        } else if cmd == "/status" {
            cmd_status(theme);
        } else if cmd == "/tema mono" {
            theme = Theme::Mono;
            println!("Tema monocromático ativo");
        } else if cmd == "/tema ambar" {
            theme = Theme::Amber;
            println!("Tema âmbar ativo");
        } else if let Some(rest) = cmd.strip_prefix("/modelos") {
            let dir = rest.trim();
            cmd_models(Path::new(if dir.is_empty() { "." } else { dir }));
        } else if cmd == "/ajuda" {
            println!("/status · /modelos [dir] · /tema ambar|mono · /sair");
        } else if !cmd.is_empty() {
            println!("Comando desconhecido: {cmd} (use /ajuda)");
        }
        print!("> ");
        let _ = stdout.flush();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn header_contains_version_and_offline() {
        let hdr = format_header("CUDA", "qwen3-8b-q4_k_m.gguf", Theme::Amber);
        assert!(hdr.contains(VERSION));
        assert!(hdr.contains("OFFLINE"));
        assert!(hdr.contains("CUDA"));
        assert!(hdr.contains("qwen3-8b-q4_k_m.gguf"));
    }
}
