//! inno-dlls <setup.exe> <carpeta>: saca las DLL de un instalador Inno Setup sin ejecutarlo.
//!
//! Usa innospect (Rust sin `unsafe`, hecho para binarios hostiles), que lee Inno Setup hasta 7.x;
//! innoextract 1.9 se queda en 6.2. Cada DLL va en su propia subcarpeta numerada con su ruta de
//! destino, para que dos archivos con el mismo destino (32 y 64 bits) no se pisen.
//!
//! Salida: 0 = se escribió al menos una DLL; 2 = no se pudo leer; 3 = no trae DLL.

use std::{env, fs, path::PathBuf, process};

const MAX_TOTAL: u64 = 400 * 1024 * 1024; // lo mismo que MAX_ASSET en binary_scan.py

fn main() {
    let args: Vec<String> = env::args().collect();
    let (Some(setup), Some(out)) = (args.get(1), args.get(2)) else {
        eprintln!("uso: inno-dlls <setup.exe> <carpeta>");
        process::exit(1);
    };
    let data = fs::read(setup).unwrap_or_else(|e| {
        eprintln!("no se pudo leer {setup}: {e}");
        process::exit(2);
    });
    let installer = innospect::InnoInstaller::from_bytes(&data).unwrap_or_else(|e| {
        eprintln!("no es un Inno Setup legible: {e}");
        process::exit(2);
    });
    let v = installer.version();
    eprintln!("Inno Setup {}.{}.{}", v.a, v.b, v.c);

    let (mut written, mut total) = (0usize, 0u64);
    for (i, f) in installer.files().iter().enumerate() {
        if f.location_index == u32::MAX || !f.destination.to_lowercase().ends_with(".dll") {
            continue;
        }
        let bytes = match installer.extract_to_vec(f) {
            Ok(b) => b,
            Err(e) => {
                eprintln!("! {}: {e}", f.destination);
                continue;
            }
        };
        total = total.saturating_add(bytes.len() as u64);
        if total > MAX_TOTAL {
            eprintln!("demasiado grande");
            process::exit(2);
        }
        let mut path = PathBuf::from(out).join(i.to_string());
        for part in f.destination.split(['\\', '/']) {
            let clean: String = part
                .chars()
                .map(|c| if c.is_ascii_alphanumeric() || "._-".contains(c) { c } else { '_' })
                .collect();
            if !clean.is_empty() && clean != "." && clean != ".." {
                path.push(clean);
            }
        }
        if let Some(dir) = path.parent() {
            if fs::create_dir_all(dir).is_err() {
                continue;
            }
        }
        if fs::write(&path, &bytes).is_ok() {
            written += 1;
        }
    }
    eprintln!("{written} DLL");
    process::exit(if written > 0 { 0 } else { 3 });
}
