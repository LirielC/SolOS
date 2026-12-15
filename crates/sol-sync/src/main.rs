use sol_sync::{build_github_contents_url, encode_base64};
use std::env;
use std::fs;
use std::process;

fn main() {
    let args: Vec<String> = env::args().collect();
    if args.len() != 5 || args[1] != "prepare" {
        eprintln!("Usage: sol-sync prepare <owner> <repo> <local-file>");
        process::exit(2);
    }
    let (owner, repo, file) = (&args[2], &args[3], &args[4]);
    let url = match build_github_contents_url(owner, repo, file) {
        Ok(u) => u,
        Err(e) => {
            eprintln!("Blocked: {e}");
            process::exit(1);
        }
    };
    let data = match fs::read(file) {
        Ok(d) => d,
        Err(e) => {
            eprintln!("Read error: {e}");
            process::exit(1);
        }
    };
    println!("url={url}");
    println!("bytes={}", data.len());
    println!("base64_len={}", encode_base64(&data).len());
}
