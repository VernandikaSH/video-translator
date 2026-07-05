// Real-Time Video Translator - Tauri shell
//
// File ini mengatur "koreografi" antar 3 window:
//   - control        : window utama (pengaturan, tombol Start)
//   - caption        : overlay teks terjemahan di bawah layar (click-through,
//                      kecuali saat "mode atur posisi" aktif)
//   - hud            : overlay tombol Pause/Stop/Posisi kecil di pojok (bisa diklik)
//
// Posisi overlay (caption & hud) disimpan di file `overlay-positions.json`
// pada folder config aplikasi, supaya posisi yang diatur user tetap sama
// setiap kali aplikasi dibuka lagi.

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::path::PathBuf;
use std::process::{Child, Command};
use std::sync::Mutex;

use serde::{Deserialize, Serialize};
use tauri::{Emitter, Manager, PhysicalPosition, Position};

#[derive(Serialize, Deserialize)]
struct PositionXY {
    x: i32,
    y: i32,
}

#[derive(Serialize, Deserialize)]
struct OverlayPositions {
    caption: PositionXY,
    hud: PositionXY,
}

fn positions_file_path(app: &tauri::AppHandle) -> Result<std::path::PathBuf, String> {
    let dir = app.path().app_config_dir().map_err(|e| e.to_string())?;
    std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    Ok(dir.join("overlay-positions.json"))
}

/// Menampung handle proses `python main.py` yang dijalankan otomatis,
/// supaya bisa dimatikan lagi saat aplikasi ditutup.
struct EngineProcess(Mutex<Option<Child>>);

/// Mencari folder `engine/` di beberapa kemungkinan lokasi:
///   1. Sebagai folder sibling dari .exe (skenario HASIL BUILD/INSTALLER -
///      Anda perlu taruh folder `engine` di folder yang sama dengan .exe).
///   2. Relatif dari folder dev build (skenario `npm run dev` /
///      `cargo run` - supaya auto-launch ini juga jalan saat development,
///      bukan cuma di hasil build).
fn find_engine_dir() -> Option<PathBuf> {
    let exe_dir = std::env::current_exe().ok()?.parent()?.to_path_buf();

    let candidates = [
        exe_dir.join("engine"),                    // hasil build: video-translator.exe + engine/ di folder sama
        exe_dir.join("../../../../engine"),        // dev: app/src-tauri/target/debug/ -> naik 4x ke root project -> engine/
    ];

    candidates
        .into_iter()
        .find(|candidate| candidate.join("main.py").exists())
}

fn spawn_engine(app: &tauri::AppHandle) {
    let Some(engine_dir) = find_engine_dir() else {
        eprintln!(
            "[engine-launcher] Folder 'engine' (berisi main.py) tidak ditemukan. \
             Engine TIDAK dijalankan otomatis - jalankan manual `python main.py` \
             kalau perlu. Untuk hasil build, pastikan folder 'engine' ditaruh \
             di folder yang sama dengan file .exe."
        );
        return;
    };

    // Coba `python` dulu, kalau tidak ada baru coba `py` (launcher bawaan
    // Windows yang kadang tersedia meski `python` tidak ada di PATH).
    let spawn_result = Command::new("python")
        .arg("main.py")
        .current_dir(&engine_dir)
        .spawn()
        .or_else(|_| {
            Command::new("py")
                .arg("main.py")
                .current_dir(&engine_dir)
                .spawn()
        });

    match spawn_result {
        Ok(child) => {
            println!("[engine-launcher] Engine Python berhasil dijalankan otomatis dari {:?}", engine_dir);
            *app.state::<EngineProcess>().0.lock().unwrap() = Some(child);
        }
        Err(e) => {
            eprintln!(
                "[engine-launcher] Gagal menjalankan 'python main.py' di {:?}: {e}. \
                 Pastikan Python ter-install dan ada di PATH sistem.",
                engine_dir
            );
        }
    }
}

fn kill_engine(app: &tauri::AppHandle) {
    if let Some(mut child) = app.state::<EngineProcess>().0.lock().unwrap().take() {
        let _ = child.kill();
        println!("[engine-launcher] Engine Python dimatikan.");
    }
}

#[tauri::command]
fn enter_overlay_mode(app: tauri::AppHandle) -> Result<(), String> {
    let control = app.get_webview_window("control").ok_or("window control tidak ditemukan")?;
    let caption = app.get_webview_window("caption").ok_or("window caption tidak ditemukan")?;
    let hud = app.get_webview_window("hud").ok_or("window hud tidak ditemukan")?;

    control.hide().map_err(|e| e.to_string())?;

    caption.show().map_err(|e| e.to_string())?;
    caption.set_ignore_cursor_events(true).map_err(|e| e.to_string())?;

    hud.show().map_err(|e| e.to_string())?;
    // HUD sengaja TIDAK click-through, supaya tombol Pause/Stop/Posisi bisa ditekan.

    Ok(())
}

#[tauri::command]
fn exit_overlay_mode(app: tauri::AppHandle) -> Result<(), String> {
    let control = app.get_webview_window("control").ok_or("window control tidak ditemukan")?;
    let caption = app.get_webview_window("caption").ok_or("window caption tidak ditemukan")?;
    let hud = app.get_webview_window("hud").ok_or("window hud tidak ditemukan")?;

    caption.hide().map_err(|e| e.to_string())?;
    hud.hide().map_err(|e| e.to_string())?;

    control.show().map_err(|e| e.to_string())?;
    control.set_focus().map_err(|e| e.to_string())?;

    Ok(())
}

/// Dipanggil saat user klik ikon "Atur Posisi" (📌) di HUD.
/// enabled=true  -> caption jadi bisa diklik/di-drag (bukan click-through lagi)
/// enabled=false -> caption dikunci lagi jadi click-through
#[tauri::command]
fn set_reposition_mode(app: tauri::AppHandle, enabled: bool) -> Result<(), String> {
    let caption = app.get_webview_window("caption").ok_or("window caption tidak ditemukan")?;
    caption.set_ignore_cursor_events(!enabled).map_err(|e| e.to_string())?;

    // Broadcast ke semua window (caption & hud) supaya tampilan visualnya
    // ikut berubah (menampilkan border putus-putus penanda "mode edit aktif").
    app.emit("reposition-mode", enabled).map_err(|e| e.to_string())?;

    Ok(())
}

/// Dipanggil saat user MENGUNCI kembali posisi (klik 📌 untuk kedua kali).
/// Membaca posisi window caption & hud saat ini, lalu menyimpannya ke disk.
#[tauri::command]
fn save_overlay_positions(app: tauri::AppHandle) -> Result<(), String> {
    let caption = app.get_webview_window("caption").ok_or("window caption tidak ditemukan")?;
    let hud = app.get_webview_window("hud").ok_or("window hud tidak ditemukan")?;

    let caption_pos = caption.outer_position().map_err(|e| e.to_string())?;
    let hud_pos = hud.outer_position().map_err(|e| e.to_string())?;

    let data = OverlayPositions {
        caption: PositionXY { x: caption_pos.x, y: caption_pos.y },
        hud: PositionXY { x: hud_pos.x, y: hud_pos.y },
    };

    let path = positions_file_path(&app)?;
    let json = serde_json::to_string_pretty(&data).map_err(|e| e.to_string())?;
    std::fs::write(path, json).map_err(|e| e.to_string())?;

    Ok(())
}

/// Dipanggil sekali saat aplikasi baru menyala, untuk menerapkan posisi
/// tersimpan (kalau ada) sebelum window caption/hud pertama kali muncul.
fn restore_overlay_positions(app: &tauri::AppHandle) {
    let Ok(path) = positions_file_path(app) else { return };
    let Ok(contents) = std::fs::read_to_string(path) else { return };
    let Ok(positions) = serde_json::from_str::<OverlayPositions>(&contents) else { return };

    if let Some(caption) = app.get_webview_window("caption") {
        let _ = caption.set_position(Position::Physical(PhysicalPosition {
            x: positions.caption.x,
            y: positions.caption.y,
        }));
    }
    if let Some(hud) = app.get_webview_window("hud") {
        let _ = hud.set_position(Position::Physical(PhysicalPosition {
            x: positions.hud.x,
            y: positions.hud.y,
        }));
    }
}

fn main() {
    tauri::Builder::default()
        .manage(EngineProcess(Mutex::new(None)))
        .setup(|app| {
            restore_overlay_positions(&app.handle());
            spawn_engine(&app.handle());
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            enter_overlay_mode,
            exit_overlay_mode,
            set_reposition_mode,
            save_overlay_positions
        ])
        .on_window_event(|window, event| {
            // Window "caption" & "hud" cuma di-hide/show, tidak pernah
            // benar-benar ditutup - jadi kalau tidak ditangani khusus,
            // Tauri menganggap masih ada window "terbuka" (meski
            // tersembunyi) dan RunEvent::ExitRequested tidak pernah
            // terpicu saat user menutup window utama. Makanya di sini
            // kita paksa keluar total dari aplikasi saat window
            // "control" ditutup, supaya engine Python pasti ikut mati.
            if window.label() == "control" {
                if let tauri::WindowEvent::CloseRequested { .. } = event {
                    let app_handle = window.app_handle();
                    kill_engine(app_handle);
                    app_handle.exit(0);
                }
            }
        })
        .build(tauri::generate_context!())
        .expect("error saat membangun aplikasi Tauri")
        .run(|app_handle, event| {
            if let tauri::RunEvent::ExitRequested { .. } = event {
                kill_engine(app_handle);
            }
        });
}