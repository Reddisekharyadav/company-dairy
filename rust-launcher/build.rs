use std::env;
use std::fs;
use std::path::{Path, PathBuf};

fn main() {
    println!("cargo:rerun-if-env-changed=WORKSENSE_EMBED_BACKEND");

    let out_dir = PathBuf::from(env::var("OUT_DIR").expect("OUT_DIR is set by Cargo"));
    let generated = out_dir.join("embedded_backend.rs");

    let embedded = env::var("WORKSENSE_EMBED_BACKEND").ok().and_then(|value| {
        let path = PathBuf::from(value.trim());
        if path.is_file() {
            Some(path)
        } else {
            println!(
                "cargo:warning=WORKSENSE_EMBED_BACKEND does not exist: {}",
                path.display()
            );
            None
        }
    });

    let contents = if let Some(path) = embedded {
        let absolute = fs::canonicalize(&path).unwrap_or(path);
        println!("cargo:rerun-if-changed={}", absolute.display());
        let name = absolute
            .file_name()
            .and_then(|value| value.to_str())
            .unwrap_or("WorkSenseBackend");
        format!(
            "pub static EMBEDDED_BACKEND: &[u8] = include_bytes!({:?});\n\
             pub static EMBEDDED_BACKEND_NAME: &str = {:?};\n",
            absolute.to_string_lossy(),
            name
        )
    } else {
        "pub static EMBEDDED_BACKEND: &[u8] = &[];\n\
         pub static EMBEDDED_BACKEND_NAME: &str = \"\";\n"
            .to_string()
    };

    fs::write(generated, contents).expect("write embedded backend descriptor");
    let _ = Path::new("src/main.rs");
}
