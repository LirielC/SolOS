use solos_loader::{parse_gguf_meta, prefetch_file};
use std::env;
use std::path::Path;
use std::process;

fn main() {
    let args: Vec<String> = env::args().collect();
    if args.len() < 3 {
        eprintln!("Usage: solos-loader <inspect|prefetch> <model.gguf>");
        process::exit(2);
    }
    let path = Path::new(&args[2]);
    match args[1].as_str() {
        "inspect" => match parse_gguf_meta(path) {
            Ok(meta) => {
                println!(
                    "arch={} layers={}",
                    meta.arch.as_deref().unwrap_or("unknown"),
                    meta.layers.map(|n| n.to_string()).unwrap_or_else(|| "unknown".into())
                );
            }
            Err(e) => {
                eprintln!("Error: {e}");
                process::exit(1);
            }
        },
        "prefetch" => match prefetch_file(path) {
            Ok(bytes) => println!("prefetched_bytes={bytes}"),
            Err(e) => {
                eprintln!("Error: {e}");
                process::exit(1);
            }
        },
        other => {
            eprintln!("Unknown command: {other}");
            process::exit(2);
        }
    }
}
