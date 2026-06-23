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

/// 配好通用参数（不弹黑窗）后 spawn；失败不致命——前端轮询 /health 显示未连。
fn finish(mut command: Command, label: String) -> Option<Child> {
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    match command.spawn() {
        Ok(child) => {
            eprintln!("[sidecar] spawned: {label}");
            Some(child)
        }
        Err(e) => {
            eprintln!("[sidecar] spawn failed ({label}): {e}");
            None
        }
    }
}

/// 拉起 Python 引擎，按优先级：
/// 1) env `AGENTIC_SERVE_CMD`（空格分隔）—— 开发覆盖；
/// 2) 捆绑的引擎 exe（Tauri externalBin，置于主程序旁）—— 独立分发；
/// 3) 回退 `agentic-studio serve --port 8765`（目标机装了 Python 包时）。
fn spawn_sidecar() -> Option<Child> {
    if let Ok(raw) = std::env::var("AGENTIC_SERVE_CMD") {
        let parts: Vec<&str> = raw.split_whitespace().collect();
        if let Some((cmd, args)) = parts.split_first() {
            let mut command = Command::new(cmd);
            command.args(args);
            return finish(command, raw.clone());
        }
    }
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            let name = if cfg!(windows) {
                "agentic-studio-engine.exe"
            } else {
                "agentic-studio-engine"
            };
            let bundled = dir.join(name);
            if bundled.exists() {
                return finish(Command::new(&bundled), bundled.display().to_string());
            }
        }
    }
    let mut command = Command::new("agentic-studio");
    command.args(["serve", "--port", "8765"]);
    finish(command, "agentic-studio serve --port 8765".to_string())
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
