use std::collections::BTreeSet;
use std::fs;
use std::path::Path;

#[derive(Debug, Clone, Default, PartialEq)]
pub struct HardwareSnapshot {
    pub gpu_name: Option<String>,
    pub gpu_util: Option<u32>,
    pub gpu_temp: Option<u32>,
    pub gpu_watts: Option<f32>,
    pub vram_used_mib: Option<u64>,
    pub vram_total_mib: Option<u64>,
    pub vram_free_mib: Option<u64>,
    pub cpu_util: Option<u32>,
    pub cpu_mhz: Option<u32>,
    pub cpu_temp: Option<f32>,
    pub ram_used_mib: Option<u64>,
    pub ram_total_mib: Option<u64>,
    pub ram_avail_mib: Option<u64>,
    pub data_used_mib: Option<u64>,
    pub data_total_mib: Option<u64>,
    pub usb_read_mbs: Option<f32>,
    pub usb_write_mbs: Option<f32>,
}

/// Parses Linux `thread_siblings_list` strings (e.g. "0,6" or "0-1") and returns
/// one representative logical CPU ID per physical core (avoiding SMT contention).
pub fn parse_physical_cores(siblings_lists: &[&str]) -> Vec<usize> {
    let mut cores = BTreeSet::new();
    for entry in siblings_lists {
        let first = entry
            .trim()
            .split(|c| c == ',' || c == '-')
            .next()
            .and_then(|s| s.parse::<usize>().ok());
        if let Some(id) = first {
            cores.insert(id);
        }
    }
    cores.into_iter().collect()
}

/// Discovers physical CPU core IDs from Linux sysfs, falling back to available parallelism.
pub fn discover_physical_cores() -> Vec<usize> {
    let base = Path::new("/sys/devices/system/cpu");
    let mut lists = Vec::new();
    if let Ok(entries) = fs::read_dir(base) {
        for entry in entries.flatten() {
            let name = entry.file_name();
            let s = name.to_string_lossy();
            if let Some(rest) = s.strip_prefix("cpu") {
                if !rest.is_empty() && rest.chars().all(|c| c.is_ascii_digit()) {
                    let sib = entry.path().join("topology/thread_siblings_list");
                    if let Ok(text) = fs::read_to_string(sib) {
                        lists.push(text);
                    }
                }
            }
        }
    }
    let refs: Vec<&str> = lists.iter().map(|s| s.as_str()).collect();
    let parsed = parse_physical_cores(&refs);
    if !parsed.is_empty() {
        return parsed;
    }
    let fallback = std::thread::available_parallelism().map(|n| n.get()).unwrap_or(4);
    (0..(fallback / 2).max(1)).collect()
}

/// Computes CPU utilization % from two `/proc/stat` counter vectors.
pub fn cpu_load(old: &[u64], new: &[u64]) -> Option<u32> {
    if old.len() < 5 || new.len() < 5 {
        return None;
    }
    let total_old: u64 = old.iter().sum();
    let total_new: u64 = new.iter().sum();
    let total = total_new.saturating_sub(total_old);
    if total == 0 {
        return None;
    }
    let idle_old = old[3] + old[4];
    let idle_new = new[3] + new[4];
    let idle = idle_new.saturating_sub(idle_old);
    let busy = total.saturating_sub(idle) as f64 / total as f64;
    Some((busy * 100.0).round().clamp(0.0, 100.0) as u32)
}

/// Parses `/proc/meminfo` and returns `(total_mib, available_mib, used_mib)`.
pub fn parse_meminfo(content: &str) -> (Option<u64>, Option<u64>, Option<u64>) {
    let mut total = None;
    let mut avail = None;
    for line in content.lines() {
        let mut parts = line.split_whitespace();
        let Some(key) = parts.next() else { continue };
        let Some(val) = parts.next().and_then(|v| v.parse::<u64>().ok()) else { continue };
        match key {
            "MemTotal:" => total = Some(val / 1024),
            "MemAvailable:" => avail = Some(val / 1024),
            _ => {}
        }
    }
    let used = match (total, avail) {
        (Some(t), Some(a)) => Some(t.saturating_sub(a)),
        _ => None,
    };
    (total, avail, used)
}

pub fn io_rates(old: (u64, u64), new: (u64, u64), seconds: f64) -> (f32, f32) {
    if seconds <= 0.0 {
        return (0.0, 0.0);
    }
    let r = new.0.saturating_sub(old.0) as f64 * 512.0 / (1024.0 * 1024.0) / seconds;
    let w = new.1.saturating_sub(old.1) as f64 * 512.0 / (1024.0 * 1024.0) / seconds;
    ((r * 100.0).round() as f32 / 100.0, (w * 100.0).round() as f32 / 100.0)
}

pub fn bar(value: Option<u64>, maximum: Option<u64>, width: usize) -> String {
    let (Some(v), Some(m)) = (value, maximum) else {
        return "- ".repeat(width / 2);
    };
    if m == 0 {
        return "- ".repeat(width / 2);
    }
    let filled = (((v as f64 / m as f64) * width as f64).round() as usize).min(width);
    format!("{}{}", "█".repeat(filled), "─".repeat(width - filled))
}

pub fn render_sidebar(s: &HardwareSnapshot) -> Vec<String> {
    let opt = |v: Option<String>, unit: &str| match v {
        Some(x) => format!("{x}{unit}"),
        None => "N/D".to_string(),
    };
    vec![
        "HARDWARE   /   1 Hz".into(),
        s.gpu_name.clone().unwrap_or_else(|| "GPU indisponível".into()),
        format!("GPU       {}", opt(s.gpu_util.map(|v| v.to_string()), "%")),
        bar(s.gpu_util.map(|v| v as u64), Some(100), 24),
        format!(
            "{}   {}",
            opt(s.gpu_temp.map(|v| v.to_string()), " °C"),
            opt(s.gpu_watts.map(|v| format!("{v:.1}")), " W")
        ),
        format!(
            "VRAM      {} / {}",
            opt(s.vram_used_mib.map(|v| v.to_string()), ""),
            opt(s.vram_total_mib.map(|v| v.to_string()), "")
        ),
        bar(s.vram_used_mib, s.vram_total_mib, 24),
        format!("Livre     {}", opt(s.vram_free_mib.map(|v| v.to_string()), " MiB")),
        String::new(),
        format!("CPU       {}", opt(s.cpu_util.map(|v| v.to_string()), "%")),
        bar(s.cpu_util.map(|v| v as u64), Some(100), 24),
        format!(
            "{}   {}",
            opt(s.cpu_mhz.map(|v| v.to_string()), " MHz"),
            opt(s.cpu_temp.map(|v| format!("{v:.1}")), " °C")
        ),
        String::new(),
        format!(
            "RAM       {} / {}",
            opt(s.ram_used_mib.map(|v| v.to_string()), ""),
            opt(s.ram_total_mib.map(|v| v.to_string()), "")
        ),
        bar(s.ram_used_mib, s.ram_total_mib, 24),
        format!("Livre     {}", opt(s.ram_avail_mib.map(|v| v.to_string()), " MiB")),
    ]
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn deduplicates_smt_siblings_to_physical_cores() {
        // Ryzen 5 5500 style: 6 physical cores, 12 threads (0,6; 1,7; ...; 5,11)
        let lists = ["0,6", "1,7", "2,8", "3,9", "4,10", "5,11", "0,6", "1,7"];
        assert_eq!(parse_physical_cores(&lists), vec![0, 1, 2, 3, 4, 5]);
    }

    #[test]
    fn parses_cpu_meminfo_and_io_rates() {
        assert_eq!(cpu_load(&[0, 0, 0, 0, 0], &[20, 10, 20, 40, 10]), Some(50));
        assert_eq!(cpu_load(&[0, 0, 0, 0, 0], &[0, 0, 0, 0, 0]), None);

        let mem = "MemTotal:       16384000 kB\nMemAvailable:   12288000 kB\n";
        assert_eq!(parse_meminfo(mem), (Some(16000), Some(12000), Some(4000)));
        assert_eq!(io_rates((0, 2048), (4096, 4096), 1.0), (2.0, 1.0));
    }

    #[test]
    fn renders_hardware_sidebar() {
        let snap = HardwareSnapshot {
            gpu_name: Some("NVIDIA GeForce RTX 4060".into()),
            gpu_util: Some(80),
            vram_used_mib: Some(5200),
            vram_total_mib: Some(8188),
            vram_free_mib: Some(2988),
            ..Default::default()
        };
        let lines = render_sidebar(&snap);
        assert!(lines.iter().any(|l| l.contains("RTX 4060")));
        assert!(lines.iter().any(|l| l.contains("5200 / 8188")));
    }
}
