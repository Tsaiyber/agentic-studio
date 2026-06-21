// Agentic Studio 桌面壳：Rust 负责窗口 + 拉起/监督 Python 引擎 sidecar；
// UI 经本地 REST+WS 调引擎（见 agentic_studio/server/app.py）。
use std::process::{Child, Command};
use std::sync::Mutex;

use tauri::Manager;

/// 引擎 sidecar 子进程句柄（应用退出时统一 kill，避免遗留进程）。
struct Sidecar(Mutex<Option<Child>>);

const ENGINE_URL: &str = "http://127.0.0.1:8765";

/// 前端取引擎地址（端口若改，这里与 spawn 命令一并改）。
#[tauri::command]
fn engine_url() -> String {
    ENGINE_URL.to_string()
}

/// 拉起 Python 引擎。命令可经 env `AGENTIC_SERVE_CMD`（空格分隔）覆盖；
/// 默认 `agentic-studio serve --port 8765`。spawn 失败不致命——前端轮询 /health 显示未连。
fn spawn_sidecar() -> Option<Child> {
    let raw = std::env::var("AGENTIC_SERVE_CMD")
        .unwrap_or_else(|_| "agentic-studio serve --port 8765".to_string());
    let parts: Vec<&str> = raw.split_whitespace().collect();
    let (cmd, args) = parts.split_first()?;
    let mut command = Command::new(cmd);
    command.args(args);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x0800_0000); // CREATE_NO_WINDOW：不弹控制台黑窗
    }
    match command.spawn() {
        Ok(child) => {
            eprintln!("[sidecar] spawned: {raw}");
            Some(child)
        }
        Err(e) => {
            eprintln!("[sidecar] spawn failed ({raw}): {e} —— 请确保 `agentic-studio serve` 可用或设 AGENTIC_SERVE_CMD");
            None
        }
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_opener::init())
        .manage(Sidecar(Mutex::new(None)))
        .setup(|app| {
            let state = app.state::<Sidecar>();
            *state.0.lock().unwrap() = spawn_sidecar();
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![engine_url])
        .build(tauri::generate_context!())
        .expect("error while building tauri application")
        .run(|app_handle, event| {
            if let tauri::RunEvent::Exit = event {
                if let Some(sc) = app_handle.try_state::<Sidecar>() {
                    if let Some(mut child) = sc.0.lock().unwrap().take() {
                        let _ = child.kill();
                    }
                }
            }
        });
}
